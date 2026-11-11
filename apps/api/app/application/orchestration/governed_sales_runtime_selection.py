"""Request-local selection of the exact governed P0 sales runtime closure.

This application boundary does not discover an active/latest artifact, execute
SQL, or start another orchestration chain.  It validates server-selected exact
artifact references against the already-authorized Routing result and produces
the immutable lineage consumed by the existing five-layer node adapters.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from app.application.query_routing.analysis_directive_service import (
    validate_analysis_directive_v2_sidecar,
)
from app.application.orchestration.governed_sales_runtime_artifacts import (
    GovernedP0SalesRuntimeArtifactBundleV1,
)
from app.application.query_routing.route_plan_service import RoutePlanningResult
from app.domain.agent_run.versioned_refs import (
    RuntimeLineageRefV1,
    VersionedArtifactRefV1,
)
from app.domain.analytics.data_profile import SINGLE_SOURCE_DATA_PROFILE_SCHEMA_VERSION
from app.domain.analytics.data_quality import (
    DATA_QUALITY_GATE_SCHEMA_VERSION,
    SalesLogisticsDataQualityGateRefV1,
)
from app.domain.analytics.source_binding import (
    P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2,
    SOURCE_BINDING_V2_SCHEMA_VERSION,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QueryEnvelope
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant

_P0_GOAL_TYPE = "business.descriptive_analysis"
_P0_BINDING_ID = P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2.binding_id
_P0_BINDING_VERSION = P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2.binding_version


class GovernedSalesRuntimeArtifactProviderPort(Protocol):
    """Existing exact-artifact provider seam used by this selector."""

    def resolve(
        self,
        *,
        profile_id: str,
        profile_version: str,
        profile_ref: VersionedArtifactRefV1,
        source_binding_ref: VersionedArtifactRefV1,
        data_quality_gate_ref: SalesLogisticsDataQualityGateRefV1,
        scope_grant: AuthorizedScopeGrant,
    ) -> GovernedP0SalesRuntimeArtifactBundleV1: ...


class GovernedSalesRuntimeSelectionError(RuntimeError):
    """Payload-free stable failure for the pre-Execution selection boundary."""

    _SAFE_CODES = frozenset(
        {
            "GOVERNED_SALES_SELECTION_ARTIFACT_CLOSURE_INVALID",
            "GOVERNED_SALES_SELECTION_GRANT_EXPIRED",
            "GOVERNED_SALES_SELECTION_GRANT_INVALID",
            "GOVERNED_SALES_SELECTION_INVALID",
            "GOVERNED_SALES_SELECTION_REQUEST_MISMATCH",
            "GOVERNED_SALES_SELECTION_ROUTE_NOT_ELIGIBLE",
            "GOVERNED_SALES_SELECTION_SNAPSHOT_MISMATCH",
        }
    )

    def __init__(self, code: str) -> None:
        self.code = code if code in self._SAFE_CODES else "GOVERNED_SALES_SELECTION_INVALID"
        super().__init__(self.code)


@dataclass(frozen=True, slots=True)
class GovernedP0SalesRuntimeSelectionV1:
    """Server-selected exact artifact identities; never an active pointer."""

    profile_ref: VersionedArtifactRefV1
    profile_version: str
    source_binding_ref: VersionedArtifactRefV1
    source_binding_version: str
    data_quality_gate_ref: SalesLogisticsDataQualityGateRefV1
    policy_snapshot_version: str

    def __post_init__(self) -> None:
        try:
            profile_ref = VersionedArtifactRefV1.model_validate(
                self.profile_ref.model_dump(mode="json", round_trip=True)
            )
            binding_ref = VersionedArtifactRefV1.model_validate(
                self.source_binding_ref.model_dump(mode="json", round_trip=True)
            )
            gate_ref = SalesLogisticsDataQualityGateRefV1.model_validate(
                self.data_quality_gate_ref.model_dump(mode="json", round_trip=True)
            )
        except Exception as exc:
            raise GovernedSalesRuntimeSelectionError("GOVERNED_SALES_SELECTION_INVALID") from exc
        object.__setattr__(self, "profile_ref", profile_ref)
        object.__setattr__(self, "source_binding_ref", binding_ref)
        object.__setattr__(self, "data_quality_gate_ref", gate_ref)
        object.__setattr__(self, "profile_version", self.profile_version.strip())
        object.__setattr__(self, "source_binding_version", self.source_binding_version.strip())
        object.__setattr__(self, "policy_snapshot_version", self.policy_snapshot_version.strip())
        if (
            profile_ref.artifact_schema_version != SINGLE_SOURCE_DATA_PROFILE_SCHEMA_VERSION
            or not self.profile_version
            or binding_ref.artifact_schema_version != SOURCE_BINDING_V2_SCHEMA_VERSION
            or binding_ref.artifact_id != _P0_BINDING_ID
            or self.source_binding_version != _P0_BINDING_VERSION
            or gate_ref.artifact_schema_version != DATA_QUALITY_GATE_SCHEMA_VERSION
            or not self.policy_snapshot_version
        ):
            raise GovernedSalesRuntimeSelectionError("GOVERNED_SALES_SELECTION_INVALID")

    @property
    def selection_hash(self) -> str:
        return canonical_sha256(
            {
                "profile_ref": self.profile_ref.model_dump(mode="json", round_trip=True),
                "profile_version": self.profile_version,
                "source_binding_ref": self.source_binding_ref.model_dump(
                    mode="json", round_trip=True
                ),
                "source_binding_version": self.source_binding_version,
                "data_quality_gate_ref": self.data_quality_gate_ref.model_dump(
                    mode="json", round_trip=True
                ),
                "policy_snapshot_version": self.policy_snapshot_version,
            }
        )


@dataclass(frozen=True, slots=True)
class GovernedP0SalesRuntimeResolutionV1:
    """Exact request-local closure ready for ``GovernedSalesSeedIngress``."""

    selection: GovernedP0SalesRuntimeSelectionV1
    selection_hash: str
    artifacts: GovernedP0SalesRuntimeArtifactBundleV1
    runtime_lineage_ref: RuntimeLineageRefV1

    def __post_init__(self) -> None:
        if self.selection_hash != self.selection.selection_hash:
            raise GovernedSalesRuntimeSelectionError("GOVERNED_SALES_SELECTION_INVALID")
        if (
            self.artifacts.data_profile.to_ref() != self.selection.profile_ref
            or self.artifacts.data_profile.profile_version != self.selection.profile_version
            or self.artifacts.source_binding.to_ref() != self.selection.source_binding_ref
            or self.artifacts.data_quality_gate.to_ref() != self.selection.data_quality_gate_ref
            or self.runtime_lineage_ref.runtime_data_profile_refs != (self.selection.profile_ref,)
            or self.runtime_lineage_ref.source_binding_versions
            != (self.selection.source_binding_version,)
            or self.runtime_lineage_ref.policy_snapshot_version
            != self.selection.policy_snapshot_version
        ):
            raise GovernedSalesRuntimeSelectionError(
                "GOVERNED_SALES_SELECTION_ARTIFACT_CLOSURE_INVALID"
            )


class GovernedP0SalesRuntimeSelectionResolver:
    """Close one ready Routing result over one explicitly injected selection."""

    def __init__(self, *, provider: GovernedSalesRuntimeArtifactProviderPort) -> None:
        self._provider = provider

    def resolve(
        self,
        *,
        selection: GovernedP0SalesRuntimeSelectionV1,
        envelope: QueryEnvelope,
        route_planning: RoutePlanningResult,
        now: datetime,
    ) -> GovernedP0SalesRuntimeResolutionV1:
        if now.tzinfo is None or now.utcoffset() is None:
            raise GovernedSalesRuntimeSelectionError("GOVERNED_SALES_SELECTION_INVALID")
        grant = _require_ready_route(envelope, route_planning)
        _require_request_closure(envelope, route_planning, grant)
        _require_active_grant(grant, now)
        _require_snapshot_closure(selection, envelope, grant)
        try:
            artifacts = self._provider.resolve(
                profile_id=selection.profile_ref.artifact_id,
                profile_version=selection.profile_version,
                profile_ref=selection.profile_ref,
                source_binding_ref=selection.source_binding_ref,
                data_quality_gate_ref=selection.data_quality_gate_ref,
                scope_grant=grant,
            )
        except Exception as exc:
            raise GovernedSalesRuntimeSelectionError(
                "GOVERNED_SALES_SELECTION_ARTIFACT_CLOSURE_INVALID"
            ) from exc
        if (
            artifacts.scope_grant != grant
            or artifacts.data_profile.to_ref() != selection.profile_ref
            or artifacts.source_binding.to_ref() != selection.source_binding_ref
            or artifacts.data_quality_gate.to_ref() != selection.data_quality_gate_ref
        ):
            raise GovernedSalesRuntimeSelectionError(
                "GOVERNED_SALES_SELECTION_ARTIFACT_CLOSURE_INVALID"
            )
        lineage = RuntimeLineageRefV1.build(
            release_id=envelope.runtime_snapshot.release_id,
            runtime_data_profile_refs=(selection.profile_ref,),
            capability_registry_version=grant.capability_registry_version,
            source_binding_versions=(selection.source_binding_version,),
            policy_snapshot_version=selection.policy_snapshot_version,
        )
        return GovernedP0SalesRuntimeResolutionV1(
            selection=selection,
            selection_hash=selection.selection_hash,
            artifacts=artifacts,
            runtime_lineage_ref=lineage,
        )


def _require_ready_route(
    envelope: QueryEnvelope,
    route_planning: RoutePlanningResult,
) -> AuthorizedScopeGrant:
    plan = route_planning.plan
    grant = route_planning.grant
    decision = route_planning.analysis_directive_decision_v2
    directive = route_planning.analysis_directive_v2
    if (
        route_planning.status != "planned"
        or plan is None
        or grant is None
        or plan.disposition != "proceed"
        or tuple(goal.goal_type for goal in plan.goals) != (_P0_GOAL_TYPE,)
        or decision is None
        or decision.outcome != "ready"
        or directive is None
        or directive.analysis_kind != "descriptive_analysis"
    ):
        raise GovernedSalesRuntimeSelectionError("GOVERNED_SALES_SELECTION_ROUTE_NOT_ELIGIBLE")
    try:
        validate_analysis_directive_v2_sidecar(plan, decision, directive)
    except Exception as exc:
        raise GovernedSalesRuntimeSelectionError(
            "GOVERNED_SALES_SELECTION_ROUTE_NOT_ELIGIBLE"
        ) from exc
    if envelope.workspace_preference != "business":
        raise GovernedSalesRuntimeSelectionError("GOVERNED_SALES_SELECTION_ROUTE_NOT_ELIGIBLE")
    return grant


def _require_request_closure(
    envelope: QueryEnvelope,
    route_planning: RoutePlanningResult,
    grant: AuthorizedScopeGrant,
) -> None:
    plan = route_planning.plan
    assert plan is not None
    request = envelope.request_context
    if (
        request.request_id != grant.request_id
        or request.trace_id != grant.trace_id
        or envelope.actor_context.actor_id != grant.actor_id
        or envelope.workspace_preference != grant.workspace
        or plan.request_ref.request_id != request.request_id
        or plan.request_ref.trace_id != request.trace_id
        or plan.request_ref.query_envelope_hash != canonical_sha256(envelope)
        or plan.scope.authorized_scope_grant_ref != grant.to_ref()
    ):
        raise GovernedSalesRuntimeSelectionError("GOVERNED_SALES_SELECTION_REQUEST_MISMATCH")


def _require_active_grant(grant: AuthorizedScopeGrant, now: datetime) -> None:
    if grant.scope_outcome == "denied":
        raise GovernedSalesRuntimeSelectionError("GOVERNED_SALES_SELECTION_GRANT_INVALID")
    if not grant.issued_at <= now < grant.expires_at:
        raise GovernedSalesRuntimeSelectionError("GOVERNED_SALES_SELECTION_GRANT_EXPIRED")


def _require_snapshot_closure(
    selection: GovernedP0SalesRuntimeSelectionV1,
    envelope: QueryEnvelope,
    grant: AuthorizedScopeGrant,
) -> None:
    snapshot = envelope.runtime_snapshot
    if (
        snapshot.data_profile_version != selection.profile_version
        or snapshot.source_binding_version != selection.source_binding_version
        or snapshot.capability_registry_version != grant.capability_registry_version
        or grant.data_profile_version != selection.profile_version
        or grant.source_binding_version != selection.source_binding_version
    ):
        raise GovernedSalesRuntimeSelectionError("GOVERNED_SALES_SELECTION_SNAPSHOT_MISMATCH")


__all__ = [
    "GovernedP0SalesRuntimeResolutionV1",
    "GovernedP0SalesRuntimeSelectionResolver",
    "GovernedP0SalesRuntimeSelectionV1",
    "GovernedSalesRuntimeArtifactProviderPort",
    "GovernedSalesRuntimeSelectionError",
]
