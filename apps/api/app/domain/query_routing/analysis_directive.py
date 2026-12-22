"""Versioned framework-neutral Routing -> Analysis directive contracts.

The Routing layer declares *what* may be analysed.  These contracts contain no
tool, SQL, retrieval, provider, scheduler, model or graph-runtime object.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

ANALYSIS_DIRECTIVE_SCHEMA_VERSION = "analysis-directive.v1"
ANALYSIS_DIRECTIVE_REF_SCHEMA_VERSION = "analysis-directive-ref.v1"
ANALYSIS_DIRECTIVE_DECISION_SCHEMA_VERSION = "analysis-directive-decision.v1"
ANALYSIS_DIRECTIVE_DECISION_REF_SCHEMA_VERSION = "analysis-directive-decision-ref.v1"

AnalysisKind = Literal[
    "grounded_answer",
    "comparison",
    "document_analysis",
    "descriptive_analysis",
    "report",
]
AnalysisOutputShape = Literal["answer", "table", "chart", "report"]
AnalysisDirectiveDerivation = Literal[
    "routing_deterministic",
    "routing_governed_template",
    "legacy_fallback",
]
AnalysisDimensionSelector = Literal[
    "explicit",
    "shared_available",
    "registered_default",
]
AnalysisCompletenessPolicy = Literal["strict", "allow_limited"]
AnalysisDirectiveDecisionOutcome = Literal[
    "ready",
    "not_required",
    "clarify",
    "rejected",
]


def required_analysis_dimensions(directive):
    if not directive.dimension_requirements:
        return directive.dimension_ids
    return tuple(
        dict.fromkeys(
            dimension
            for requirement in directive.dimension_requirements
            if requirement.required and requirement.selector == "explicit"
            for dimension in requirement.dimension_ids
        )
    )


class AnalysisDirectiveRef(ContractModel):
    schema_version: Literal[ANALYSIS_DIRECTIVE_REF_SCHEMA_VERSION] = (
        ANALYSIS_DIRECTIVE_REF_SCHEMA_VERSION
    )
    directive_id: ContractId
    directive_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class AnalysisDirectiveDecisionRef(ContractModel):
    """Immutable authority reference carried beyond the Routing boundary."""

    schema_version: Literal[ANALYSIS_DIRECTIVE_DECISION_REF_SCHEMA_VERSION] = (
        ANALYSIS_DIRECTIVE_DECISION_REF_SCHEMA_VERSION
    )
    decision_id: ContractId
    decision_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    route_plan_id: ContractId
    route_plan_revision: int = Field(ge=1)
    directive_ref: AnalysisDirectiveRef


class AnalysisDimensionRequirement(ContractModel):
    requirement_id: ContractId
    selector: AnalysisDimensionSelector
    dimension_ids: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=64)
    template_ref: ContractId | None = None
    required: bool = True

    @model_validator(mode="after")
    def _selector_is_closed(self) -> "AnalysisDimensionRequirement":
        if len(self.dimension_ids) != len(set(self.dimension_ids)):
            raise ValueError("Analysis dimension IDs must be unique")
        if self.selector == "explicit":
            if not self.dimension_ids or self.template_ref is not None:
                raise ValueError("explicit dimensions require IDs and forbid a template")
        elif self.selector == "registered_default":
            if self.template_ref is None or self.dimension_ids:
                raise ValueError(
                    "registered default dimensions require a template and forbid inline IDs"
                )
        elif self.dimension_ids or self.template_ref is not None:
            raise ValueError("shared-available dimensions carry no IDs or template")
        return self


class AnalysisComparisonSpec(ContractModel):
    subject_refs: tuple[ContractId, ...] = Field(min_length=2, max_length=64)
    dimension_requirement_refs: tuple[ContractId, ...] = Field(
        min_length=1,
        max_length=16,
    )
    alignment_policy: Literal["subject_by_dimension"] = "subject_by_dimension"
    missing_value_policy: Literal["explicit_missing_cell", "reject_incomplete"] = (
        "explicit_missing_cell"
    )
    required_matrix_shape: Literal["complete_subject_dimension_grid"] = (
        "complete_subject_dimension_grid"
    )

    @model_validator(mode="after")
    def _comparison_refs_are_unique(self) -> "AnalysisComparisonSpec":
        if len(self.subject_refs) != len(set(self.subject_refs)):
            raise ValueError("comparison subjects must be unique")
        if len(self.dimension_requirement_refs) != len(set(self.dimension_requirement_refs)):
            raise ValueError("comparison dimension requirements must be unique")
        return self


class AnalysisDirective(ContractModel):
    """The complete request-local semantic artifact produced by Routing."""

    schema_version: Literal[ANALYSIS_DIRECTIVE_SCHEMA_VERSION] = ANALYSIS_DIRECTIVE_SCHEMA_VERSION
    directive_id: ContractId
    analysis_kind: AnalysisKind
    resolved_query: str = Field(min_length=1, max_length=16_000)
    goal_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)
    subject_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)
    dimension_ids: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=64)
    dimension_requirements: tuple[AnalysisDimensionRequirement, ...] = Field(
        default_factory=tuple,
        max_length=16,
    )
    comparison_spec: AnalysisComparisonSpec | None = None
    time_scope: NonEmptyStr | None = None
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
    def _directive_is_closed(self) -> "AnalysisDirective":
        groups = (
            self.goal_refs,
            self.subject_refs,
            self.dimension_ids,
            self.requested_output_shapes,
            self.reason_codes,
        )
        if any(len(values) != len(set(values)) for values in groups):
            raise ValueError("Analysis directive references must be unique")
        requirement_ids = [item.requirement_id for item in self.dimension_requirements]
        if len(requirement_ids) != len(set(requirement_ids)):
            raise ValueError("Analysis dimension requirement IDs must be unique")
        if self.analysis_kind == "comparison":
            if len(self.subject_refs) < 2:
                raise ValueError("comparison Analysis requires at least two subjects")
            if self.comparison_spec is None:
                if not self.dimension_ids:
                    raise ValueError("legacy comparison Analysis requires at least one dimension")
            else:
                if self.comparison_spec.subject_refs != self.subject_refs:
                    raise ValueError("comparison spec subjects must match the directive")
                if set(self.comparison_spec.dimension_requirement_refs) != set(requirement_ids):
                    raise ValueError("comparison spec must reference every dimension requirement")
                explicit_ids = tuple(
                    dimension_id
                    for requirement in self.dimension_requirements
                    if requirement.selector == "explicit"
                    for dimension_id in requirement.dimension_ids
                )
                if self.dimension_ids != tuple(dict.fromkeys(explicit_ids)):
                    raise ValueError("directive dimension IDs must equal explicit requirements")
        elif self.comparison_spec is not None:
            raise ValueError("only comparison Analysis may carry a comparison spec")
        return self

    @property
    def directive_hash(self) -> str:
        return canonical_sha256(self)

    def to_ref(self) -> AnalysisDirectiveRef:
        return AnalysisDirectiveRef(
            directive_id=self.directive_id,
            directive_hash=self.directive_hash,
        )


class AnalysisDirectiveDecision(ContractModel):
    """Safe Routing outcome; full Directive remains a request-local artifact."""

    schema_version: Literal[ANALYSIS_DIRECTIVE_DECISION_SCHEMA_VERSION] = (
        ANALYSIS_DIRECTIVE_DECISION_SCHEMA_VERSION
    )
    decision_id: ContractId
    route_plan_id: ContractId
    route_plan_revision: int = Field(ge=1)
    outcome: AnalysisDirectiveDecisionOutcome
    directive_ref: AnalysisDirectiveRef | None = None
    missing_requirements: tuple[NonEmptyStr, ...] = Field(
        default_factory=tuple,
        max_length=32,
    )
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def _decision_is_closed(self) -> "AnalysisDirectiveDecision":
        if len(self.missing_requirements) != len(set(self.missing_requirements)):
            raise ValueError("Analysis missing requirements must be unique")
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("Analysis directive reason codes must be unique")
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

    def to_ref(self) -> AnalysisDirectiveDecisionRef:
        return AnalysisDirectiveDecisionRef(
            decision_id=self.decision_id,
            decision_hash=self.decision_hash,
            route_plan_id=self.route_plan_id,
            route_plan_revision=self.route_plan_revision,
            directive_ref=self.directive_ref,
        )
