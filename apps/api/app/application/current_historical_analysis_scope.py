"""Production current-scope intersection for historical Analysis artifacts."""

from __future__ import annotations

from app.application.effective_capability_service import (
    AuthorizationContext,
    EffectiveCapabilityService,
)
from app.application.historical_analysis_access import (
    HistoricalAnalysisAccessDenied,
    HistoricalAnalysisAccessService,
)
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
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
    ) -> None:
        self._identities = identities
        self._capabilities = capabilities
        self._registries = registry_provider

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
]
