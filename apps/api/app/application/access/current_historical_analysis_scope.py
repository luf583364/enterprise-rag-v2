"""Production current-scope intersection for historical Analysis artifacts."""

from __future__ import annotations

from collections.abc import Callable

from app.application.access.effective_capability_service import (
    AuthorizationContext,
    EffectiveCapabilityService,
)
from app.application.access.historical_analysis_access import (
    HistoricalAnalysisAccessDenied,
    HistoricalAnalysisAccessService,
)
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.agent_run.governed_analytics_query_spec import GovernedAnalyticsQuerySpecV2
from app.domain.db.catalog import (
    LF_SALES_SOURCE_ID,
    P0_SALES_DEFAULT_METRIC_IDS,
    LF_LOGISTICS_SOURCE_ID,
    LF_LOGISTICS_METRIC_IDS,
)
from app.domain.identity.models import UserStatus
from app.domain.query_routing.query_envelope import AnalysisOutputArtifactRefV2, QueryEnvelopeV2
from app.domain.query_routing.route_plan import REPORT_REQUEST_GOAL_TYPE
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.query_routing.scope_registry_provider import (
    ScopeRegistryContext,
    ScopeRegistryProvider,
)
from app.domain.reporting.historical_analysis import HistoricalAnalysisArtifactV1
from app.domain.reporting.snapshot_v4 import ReportSnapshotV4
from app.infrastructure.persistence.identity_store import IdentityStore


class CurrentHistoricalAnalysisScopeRevalidator:
    """Allow only the exact frozen scope that remains authorized right now."""

    def __init__(
        self,
        *,
        identities: IdentityStore,
        capabilities: EffectiveCapabilityService,
        registry_provider: ScopeRegistryProvider,
        query_access_guard: Callable[
            [AuthorizationContext, HistoricalAnalysisArtifactV1, str], None
        ]
        | None = None,
    ) -> None:
        self._identities = identities
        self._capabilities = capabilities
        self._registries = registry_provider
        self._query_access_guard = query_access_guard

    def attach_query_access_guard(self, guard) -> None:
        self._query_access_guard = guard

    def is_currently_authorized(
        self,
        *,
        actor: AuthorizationContext,
        artifact: HistoricalAnalysisArtifactV1,
        action: str,
    ) -> bool:
        if actor.actor_id != artifact.owner_actor_id:
            return False
        user = self._identities.get_user(actor.actor_id)
        current = self._capabilities.resolve_actor(actor.actor_id)
        required = _required_capability(action)
        if (
            user is None
            or not user.is_active
            or user.status is not UserStatus.ACTIVE
            or current.user_status is not UserStatus.ACTIVE
            or not current.has_capability(required)
            or current.authorization_revision != actor.authorization_revision
        ):
            return False
        context = ScopeRegistryContext(
            actor_id=current.actor_id,
            role=current.role_keys[0] if current.role_keys else "unauthorized",
            workspace_preference="business",
            authorization_revision=current.authorization_revision,
            identity_version="identity.v1",
            primary_department_id=user.primary_department_id,
        )
        if self._query_access_guard is not None:
            self._query_access_guard(current, artifact, action)
        return self._intersects_current(
            artifact,
            context=context,
            role_keys=current.role_keys,
        )

    def is_currently_authorized_for_route(
        self,
        *,
        envelope: QueryEnvelopeV2,
        base_grant: AuthorizedScopeGrant,
        artifact: HistoricalAnalysisArtifactV1,
    ) -> bool:
        actor = envelope.actor_context
        user = self._identities.get_user(actor.actor_id)
        current = self._capabilities.resolve_actor(actor.actor_id)
        if (
            user is None
            or not user.is_active
            or user.status is not UserStatus.ACTIVE
            or current.user_status is not UserStatus.ACTIVE
            or not current.has_capability("report.generate")
            or actor.actor_id != artifact.owner_actor_id
            or base_grant.actor_id != actor.actor_id
            or base_grant.authorization_revision != actor.authorization_revision
            or current.authorization_revision != actor.authorization_revision
            or base_grant.scope_outcome not in {"full", "partial"}
            or REPORT_REQUEST_GOAL_TYPE not in base_grant.authorized_goal_types
        ):
            return False
        context = ScopeRegistryContext(
            actor_id=current.actor_id,
            role=current.role_keys[0] if current.role_keys else "unauthorized",
            workspace_preference="business",
            authorization_revision=current.authorization_revision,
            auth_session_id=actor.auth_session_id,
            identity_version=actor.identity_version,
            primary_department_id=user.primary_department_id,
        )
        if self._query_access_guard is not None:
            self._query_access_guard(current, artifact, "report.create")
        return self._intersects_current(
            artifact,
            context=context,
            role_keys=current.role_keys,
        )

    def _intersects_current(
        self,
        artifact: HistoricalAnalysisArtifactV1,
        *,
        context: ScopeRegistryContext,
        role_keys: tuple[str, ...],
    ) -> bool:
        frozen = artifact.frozen_scope
        if (
            frozen.primary_department_id is not None
            and frozen.primary_department_id != context.primary_department_id
        ):
            return False
        registry = self._registries.snapshot(context)
        current_sources = {item.source_id for item in registry.enabled_sources("analytics")}
        if not set(frozen.source_ids) <= current_sources:
            return False
        for entity_id in frozen.entity_ids:
            if not any(
                registry.entity_is_bound_to_source(entity_id, source_id)
                for source_id in frozen.source_ids
            ):
                return False
        policies = tuple(
            policy
            for role_key in role_keys
            if (policy := registry.role_policy(role_key)) is not None
        )
        current_row_refs = set().union(*(item.row_policy_refs for item in policies))
        current_field_refs = set().union(*(item.field_policy_refs for item in policies))
        frozen_row_ids = {item.artifact_id for item in frozen.row_policy_refs}
        frozen_field_ids = {item.artifact_id for item in frozen.field_policy_refs}
        return frozen_row_ids <= current_row_refs and frozen_field_ids <= current_field_refs


def historical_sales_query_rule_ids(
    artifact: HistoricalAnalysisArtifactV1,
    *,
    include_logistics: bool = False,
) -> tuple[str, ...]:
    snapshot = artifact.analysis_output.verified_snapshot
    specs = snapshot.analysis_input.evidence.query_specs if snapshot is not None else ()
    sources = {LF_SALES_SOURCE_ID: P0_SALES_DEFAULT_METRIC_IDS}
    if include_logistics:
        sources[LF_LOGISTICS_SOURCE_ID] = LF_LOGISTICS_METRIC_IDS
    rules = set()
    for source_id, allowed in sources.items():
        source_specs = tuple(
            spec
            for spec in specs
            if isinstance(spec, GovernedAnalyticsQuerySpecV2) and spec.source_id == source_id
        )
        if not source_specs and source_id not in artifact.frozen_scope.source_ids:
            continue
        metric_ids = {metric for spec in source_specs for metric in spec.metric_ids}
        if not metric_ids or not metric_ids.issubset(allowed):
            raise ValueError("HISTORICAL_SALES_RULE_SCOPE_UNAVAILABLE")
        rules.update(metric_ids)
    return tuple(sorted(rules))


class HistoricalAnalysisReportArtifactScopeRevalidator:
    """Resolve on-demand V4 reports back to sealed historical Analysis closures."""

    def __init__(self, access: HistoricalAnalysisAccessService) -> None:
        self._access = access

    def is_currently_authorized(
        self,
        *,
        actor: AuthorizationContext,
        snapshot: ReportSnapshotV4,
        action: str,
    ) -> bool:
        if not snapshot.analysis_output_refs:
            return False
        if actor.actor_id != snapshot.creator_provenance.actor_ref:
            return False
        artifacts: list[HistoricalAnalysisArtifactV1] = []
        for ref in snapshot.analysis_output_refs:
            try:
                payload = ref.model_dump(mode="json")
                payload.pop("schema_version", None)
                selected = AnalysisOutputArtifactRefV2.model_validate(payload)
                artifacts.append(
                    self._access.require_exact(
                        actor=actor,
                        analysis_output_ref=selected,
                        action=action,
                    )
                )
            except (HistoricalAnalysisAccessDenied, ValueError):
                return False
        for index, artifact in enumerate(artifacts):
            output = artifact.analysis_output
            verified = output.verified_snapshot
            if not (
                verified is not None
                and _same_ref(snapshot.analysis_output_refs[index], output.to_ref())
                and _same_ref(snapshot.verified_analysis_snapshot_refs[index], verified.to_ref())
                and _same_ref(
                    snapshot.citation_catalog_refs[index], artifact.citation_catalog.to_ref()
                )
                and _same_ref(snapshot.delivery_plan_refs[index], artifact.delivery_plan.to_ref())
                and snapshot.runtime_ref == output.runtime_ref
                and snapshot.data_profile_refs == artifact.frozen_scope.data_profile_refs
                and snapshot.source_binding_versions
                == artifact.frozen_scope.source_binding_versions
            ):
                return False
        return True


def _required_capability(action: str) -> str:
    if action == "report.create":
        return "report.generate"
    if "export" in action:
        return "report.export"
    return "report.read"


def _same_ref(left: VersionedArtifactRefV1, right: VersionedArtifactRefV1) -> bool:
    return left.model_dump(mode="json") == right.model_dump(mode="json")


__all__ = [
    "CurrentHistoricalAnalysisScopeRevalidator",
    "HistoricalAnalysisReportArtifactScopeRevalidator",
    "historical_sales_query_rule_ids",
]
