"""Versioned Routing-adjacent analysis directive contracts for governed analytics.

V2 keeps Routing declarative: it selects versioned semantic definitions and
never carries physical tables, columns, SQL, tools, providers or executors.
The directive remains an adjacent artifact and does not widen RoutePlan v1.
"""

from __future__ import annotations

from typing import Literal
from datetime import date

from pydantic import Field, model_serializer, model_validator

from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.analytics.semantic_refs import (
    DimensionRefV2,
    FilterPolicyRefV2,
    MetricRefV2,
    StatusPolicyRefV1,
    TimeRoleRefV2,
)
from app.domain.query_routing.analysis_directive import (
    AnalysisCompletenessPolicy,
    AnalysisDirectiveDecisionOutcome,
    AnalysisDirectiveDerivation,
    AnalysisKind,
    AnalysisOutputShape,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION = "analysis-directive.v2"
ANALYSIS_DIRECTIVE_DECISION_V2_SCHEMA_VERSION = "analysis-directive-decision.v2"
ANALYSIS_DIRECTIVE_STATE_PROJECTION_V2_SCHEMA_VERSION = "analysis-directive-state-projection.v2"

AnalysisComparisonBasisV2 = Literal["period", "segment", "baseline"]

__all__ = [
    "ANALYSIS_DIRECTIVE_DECISION_V2_SCHEMA_VERSION",
    "ANALYSIS_DIRECTIVE_STATE_PROJECTION_V2_SCHEMA_VERSION",
    "ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION",
    "AnalysisComparisonBasisV2",
    "AnalysisDirectiveDecisionRefV2",
    "AnalysisDirectiveDecisionV2",
    "AnalysisDirectiveRefV2",
    "AnalysisDirectiveStateProjectionV2",
    "AnalysisDirectiveV2",
    "DimensionRefV2",
    "FilterPolicyRefV2",
    "MetricRefV2",
    "StatusPolicyRefV1",
    "TimeRoleRefV2",
]


class AnalysisDirectiveRefV2(VersionedArtifactRefV1):
    """Stable typed ref that can only identify an AnalysisDirectiveV2."""

    artifact_schema_version: Literal[ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION] = (
        ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION
    )


class AnalysisDirectiveDecisionRefV2(VersionedArtifactRefV1):
    """Stable typed ref that can only identify a V2 Routing decision."""

    artifact_schema_version: Literal[ANALYSIS_DIRECTIVE_DECISION_V2_SCHEMA_VERSION] = (
        ANALYSIS_DIRECTIVE_DECISION_V2_SCHEMA_VERSION
    )


class AnalysisDirectiveV2(ContractModel):
    """Request-local semantic selection emitted adjacent to RoutePlan v1."""

    schema_version: Literal[ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION] = (
        ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION
    )
    directive_id: ContractId
    revision: int = Field(default=1, ge=1)
    analysis_kind: AnalysisKind
    resolved_query: str = Field(min_length=1, max_length=16_000)
    goal_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)
    subject_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)
    metric_refs: tuple[MetricRefV2, ...] = Field(min_length=1, max_length=64)
    dimension_refs: tuple[DimensionRefV2, ...] = Field(default_factory=tuple, max_length=64)
    time_scope: NonEmptyStr | None = None
    time_role_ref: TimeRoleRefV2
    filter_policy_refs: tuple[StatusPolicyRefV1, ...] = Field(
        default_factory=tuple,
        max_length=32,
    )
    comparison_basis: AnalysisComparisonBasisV2 | None = None
    period_comparison: Literal["calendar_halves"] | None = None
    semantic_registry_version: NonEmptyStr
    requested_output_shapes: tuple[AnalysisOutputShape, ...] = Field(
        default=("answer",),
        min_length=1,
        max_length=4,
    )
    completeness_policy: AnalysisCompletenessPolicy = "allow_limited"
    analysis_budget_ref: ContractId | None = None
    derivation: AnalysisDirectiveDerivation = "routing_deterministic"
    reason_codes: tuple[NonEmptyStr, ...] = Field(
        default=("ANALYSIS_DIRECTIVE_ROUTING_READY",),
        min_length=1,
        max_length=32,
    )

    @model_validator(mode="after")
    def _semantic_closure_is_complete(self) -> "AnalysisDirectiveV2":
        _assert_unique(self.goal_refs, "goal refs")
        _assert_unique(self.subject_refs, "subject refs")
        _assert_unique(self.requested_output_shapes, "requested output shapes")
        _assert_unique(self.reason_codes, "reason codes")
        _assert_unique(
            (ref.metric_id for ref in self.metric_refs),
            "metric refs",
        )
        _assert_unique(
            (ref.dimension_id for ref in self.dimension_refs),
            "dimension refs",
        )
        _assert_unique(
            (ref.status_policy_id for ref in self.filter_policy_refs),
            "filter policy refs",
        )
        if self.analysis_kind == "comparison":
            if len(self.subject_refs) < 2:
                raise ValueError("comparison Analysis requires at least two subjects")
            if not self.dimension_refs:
                raise ValueError("comparison Analysis requires at least one dimension ref")
        elif self.comparison_basis is not None:
            raise ValueError("only comparison Analysis may carry a comparison basis")
        if self.period_comparison is not None:
            try:
                start, end = (
                    date.fromisoformat(value) for value in (self.time_scope or "").split("/")
                )
            except ValueError as exc:
                raise ValueError("calendar halves require an explicit calendar-year scope") from exc
            if (
                self.analysis_kind != "descriptive_analysis"
                or len(self.metric_refs) != 1
                or start != date(start.year, 1, 1)
                or end != date(start.year, 12, 31)
            ):
                raise ValueError(
                    "calendar halves require one metric and a complete calendar-year scope"
                )
        return self

    @model_serializer(mode="wrap")
    def _preserve_legacy_directive(self, handler):
        payload = handler(self)
        if self.period_comparison is None:
            payload.pop("period_comparison", None)
        return payload

    @property
    def directive_hash(self) -> str:
        return canonical_sha256(self)

    def to_ref(self) -> AnalysisDirectiveRefV2:
        return AnalysisDirectiveRefV2(
            artifact_id=self.directive_id,
            revision=self.revision,
            artifact_hash=self.directive_hash,
        )


class AnalysisDirectiveDecisionV2(ContractModel):
    """Safe, hash-addressable Routing outcome for an AnalysisDirectiveV2."""

    schema_version: Literal[ANALYSIS_DIRECTIVE_DECISION_V2_SCHEMA_VERSION] = (
        ANALYSIS_DIRECTIVE_DECISION_V2_SCHEMA_VERSION
    )
    decision_id: ContractId
    revision: int = Field(default=1, ge=1)
    route_plan_id: ContractId
    route_plan_revision: int = Field(ge=1)
    outcome: AnalysisDirectiveDecisionOutcome
    directive_ref: AnalysisDirectiveRefV2 | None = None
    missing_requirements: tuple[NonEmptyStr, ...] = Field(
        default_factory=tuple,
        max_length=32,
    )
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def _decision_is_closed(self) -> "AnalysisDirectiveDecisionV2":
        _assert_unique(self.missing_requirements, "missing requirements")
        _assert_unique(self.reason_codes, "reason codes")
        if (self.outcome == "ready") != (self.directive_ref is not None):
            raise ValueError("only a ready Analysis decision carries a directive ref")
        if self.outcome == "clarify" and not self.missing_requirements:
            raise ValueError("clarify Analysis decision requires missing requirements")
        if self.outcome != "clarify" and self.missing_requirements:
            raise ValueError("only clarify Analysis decision carries missing requirements")
        return self

    @property
    def decision_hash(self) -> str:
        return canonical_sha256(self)

    def to_ref(self) -> AnalysisDirectiveDecisionRefV2:
        return AnalysisDirectiveDecisionRefV2(
            artifact_id=self.decision_id,
            revision=self.revision,
            artifact_hash=self.decision_hash,
        )


class AnalysisDirectiveStateProjectionV2(ContractModel):
    """Payload-free checkpoint projection derived from a V2 decision."""

    schema_version: Literal[ANALYSIS_DIRECTIVE_STATE_PROJECTION_V2_SCHEMA_VERSION] = (
        ANALYSIS_DIRECTIVE_STATE_PROJECTION_V2_SCHEMA_VERSION
    )
    decision_ref: AnalysisDirectiveDecisionRefV2
    outcome: AnalysisDirectiveDecisionOutcome
    directive_ref: AnalysisDirectiveRefV2 | None = None
    analysis_kind: AnalysisKind | None = None
    subject_count: int = Field(ge=0)
    metric_count: int = Field(ge=0)
    dimension_count: int = Field(ge=0)
    filter_policy_count: int = Field(ge=0)
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=32)

    @classmethod
    def from_decision(
        cls,
        decision: AnalysisDirectiveDecisionV2,
        directive: AnalysisDirectiveV2 | None,
    ) -> "AnalysisDirectiveStateProjectionV2":
        if decision.outcome == "ready":
            if directive is None or decision.directive_ref != directive.to_ref():
                raise ValueError("ready Analysis directive state requires the matching artifact")
        elif directive is not None:
            raise ValueError("terminal Analysis directive state cannot carry an artifact")
        return cls(
            decision_ref=decision.to_ref(),
            outcome=decision.outcome,
            directive_ref=directive.to_ref() if directive is not None else None,
            analysis_kind=directive.analysis_kind if directive is not None else None,
            subject_count=len(directive.subject_refs) if directive is not None else 0,
            metric_count=len(directive.metric_refs) if directive is not None else 0,
            dimension_count=len(directive.dimension_refs) if directive is not None else 0,
            filter_policy_count=(len(directive.filter_policy_refs) if directive is not None else 0),
            reason_codes=decision.reason_codes,
        )

    @model_validator(mode="after")
    def _projection_is_closed(self) -> "AnalysisDirectiveStateProjectionV2":
        _assert_unique(self.reason_codes, "reason codes")
        has_directive = self.directive_ref is not None
        if (self.outcome == "ready") != has_directive:
            raise ValueError("only a ready state projection carries a directive ref")
        if has_directive != (self.analysis_kind is not None):
            raise ValueError("directive ref and Analysis kind must be present together")
        counts = (
            self.subject_count,
            self.metric_count,
            self.dimension_count,
            self.filter_policy_count,
        )
        if not has_directive and any(counts):
            raise ValueError("terminal state projection cannot carry directive counts")
        if has_directive and self.metric_count < 1:
            raise ValueError("ready state projection requires at least one metric")
        return self

    @property
    def projection_hash(self) -> str:
        return canonical_sha256(self)


def _assert_unique(values: object, label: str) -> None:
    resolved = tuple(values)  # type: ignore[arg-type]
    if len(resolved) != len(set(resolved)):
        raise ValueError(f"Analysis directive {label} must be unique")
