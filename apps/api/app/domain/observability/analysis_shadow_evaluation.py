"""Admin-safe deterministic evaluation and human review contracts for AN-06."""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Protocol

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.analysis import AnalysisKind
from app.domain.observability.analysis_shadow import AnalysisShadowComparisonRecord
from app.domain.observability.analysis_shadow import AnalysisShadowVerdict
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

ANALYSIS_SHADOW_EVALUATION_SCHEMA_VERSION = "analysis-shadow-evaluation.v1"
ANALYSIS_SHADOW_EVALUATION_PAGE_SCHEMA_VERSION = "analysis-shadow-evaluation-page.v1"
ANALYSIS_SHADOW_EVALUATION_SUMMARY_SCHEMA_VERSION = (
    "analysis-shadow-evaluation-summary.v1"
)
ANALYSIS_SHADOW_REVIEW_SCHEMA_VERSION = "analysis-shadow-review.v1"

AnalysisEvaluationLayer = Literal[
    "routing",
    "execution",
    "evidence",
    "analysis",
    "delivery",
    "ingestion",
]
AutomaticAssessmentLayer = Literal["routing", "evidence", "analysis", "delivery"]
LayerAssessmentStatus = Literal["pass", "limited", "fail", "not_evaluated"]
AutomaticEvaluationOutcome = Literal["ready_for_review", "limited", "blocked"]
HumanReviewJudgement = Literal["better", "equivalent", "worse", "not_judged"]
HumanReviewStatus = Literal["pending", "reviewed"]


class AnalysisShadowReviewVersionConflict(RuntimeError):
    """Optimistic review revision did not match the stored record."""


class AnalysisCoverageFraction(ContractModel):
    numerator: int = Field(ge=0)
    denominator: int = Field(ge=0)
    status: Literal["complete", "partial", "missing", "not_applicable"]

    @model_validator(mode="after")
    def _fraction_is_consistent(self) -> "AnalysisCoverageFraction":
        if self.numerator > self.denominator:
            raise ValueError("coverage numerator cannot exceed denominator")
        expected = _coverage_status(self.numerator, self.denominator)
        if self.status != expected:
            raise ValueError("coverage status does not match numerator/denominator")
        return self


class AnalysisLayerAssessment(ContractModel):
    layer: AutomaticAssessmentLayer
    status: LayerAssessmentStatus
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=32)

    @field_validator("reason_codes")
    @classmethod
    def _reasons_are_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("layer assessment reason codes must be unique")
        return value


class AnalysisShadowEvaluationMetrics(ContractModel):
    requested_subject_coverage: AnalysisCoverageFraction
    explicit_dimension_coverage: AnalysisCoverageFraction
    shared_dimension_count: int = Field(ge=0)
    evidence_item_count: int = Field(ge=0)
    covered_requirement_count: int = Field(ge=0)
    limited_requirement_count: int = Field(ge=0)
    missing_requirement_count: int = Field(ge=0)
    conflict_count: int = Field(ge=0)
    verified_claim_count: int = Field(ge=0)
    rejected_claim_count: int = Field(ge=0)
    verified_claims_without_evidence_count: int = Field(ge=0)
    comparison_matrix_count: int = Field(ge=0)
    supported_cell_count: int = Field(ge=0)
    missing_cell_count: int = Field(ge=0)
    conflicted_cell_count: int = Field(ge=0)
    limitation_count: int = Field(ge=0)
    total_analysis_duration_ms: int = Field(ge=0)


class AnalysisShadowEvaluation(ContractModel):
    schema_version: Literal[ANALYSIS_SHADOW_EVALUATION_SCHEMA_VERSION] = (
        ANALYSIS_SHADOW_EVALUATION_SCHEMA_VERSION
    )
    evaluation_id: ContractId
    comparison_id: ContractId
    request_id: ContractId
    analysis_kind: AnalysisKind | None = None
    capability_id: ContractId
    shadow_verdict: AnalysisShadowVerdict
    created_at: datetime
    automatic_outcome: AutomaticEvaluationOutcome
    automatic_fault_layers: tuple[AutomaticAssessmentLayer, ...] = Field(
        default_factory=tuple,
        max_length=4,
    )
    assessments: tuple[AnalysisLayerAssessment, ...] = Field(min_length=4, max_length=4)
    metrics: AnalysisShadowEvaluationMetrics
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=64)
    comparison_record_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _evaluation_is_closed(self) -> "AnalysisShadowEvaluation":
        layers = tuple(item.layer for item in self.assessments)
        if layers != ("routing", "evidence", "analysis", "delivery"):
            raise ValueError("evaluation assessments must use deterministic layer order")
        failed = tuple(item.layer for item in self.assessments if item.status == "fail")
        if self.automatic_fault_layers != failed:
            raise ValueError("automatic fault layers must equal failed assessments")
        expected_outcome: AutomaticEvaluationOutcome
        if failed:
            expected_outcome = "blocked"
        elif any(item.status == "limited" for item in self.assessments):
            expected_outcome = "limited"
        else:
            expected_outcome = "ready_for_review"
        if self.automatic_outcome != expected_outcome:
            raise ValueError("automatic outcome does not match layer assessments")
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("evaluation reason codes must be unique")
        return self

    @field_validator("created_at")
    @classmethod
    def _created_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Analysis evaluation timestamp must be timezone-aware")
        return value

    @property
    def evaluation_hash(self) -> str:
        return canonical_sha256(self)


class AnalysisShadowReview(ContractModel):
    schema_version: Literal[ANALYSIS_SHADOW_REVIEW_SCHEMA_VERSION] = (
        ANALYSIS_SHADOW_REVIEW_SCHEMA_VERSION
    )
    review_id: ContractId
    comparison_id: ContractId
    revision: int = Field(ge=1)
    judgement: HumanReviewJudgement
    fault_layers: tuple[AnalysisEvaluationLayer, ...] = Field(
        default_factory=tuple,
        max_length=6,
    )
    note: str = Field(default="", max_length=1000)
    reviewer_actor_id: ContractId
    created_at: datetime
    updated_at: datetime
    expires_at: datetime

    @field_validator("created_at", "updated_at", "expires_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Analysis Shadow review timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _review_is_closed(self) -> "AnalysisShadowReview":
        if len(self.fault_layers) != len(set(self.fault_layers)):
            raise ValueError("review fault layers must be unique")
        if self.judgement == "worse" and not self.fault_layers:
            raise ValueError("a worse review requires at least one fault layer")
        if self.updated_at < self.created_at or self.expires_at <= self.updated_at:
            raise ValueError("review timestamps are not monotonic")
        return self

    @property
    def record_hash(self) -> str:
        return canonical_sha256(self)


class AnalysisShadowReviewInput(ContractModel):
    judgement: HumanReviewJudgement
    fault_layers: tuple[AnalysisEvaluationLayer, ...] = Field(
        default_factory=tuple,
        max_length=6,
    )
    note: str = Field(default="", max_length=1000)
    expected_revision: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _input_is_closed(self) -> "AnalysisShadowReviewInput":
        if len(self.fault_layers) != len(set(self.fault_layers)):
            raise ValueError("review fault layers must be unique")
        if self.judgement == "worse" and not self.fault_layers:
            raise ValueError("a worse review requires at least one fault layer")
        return self


class AnalysisShadowEvaluationView(ContractModel):
    evaluation: AnalysisShadowEvaluation
    review_status: HumanReviewStatus
    review: AnalysisShadowReview | None = None

    @model_validator(mode="after")
    def _review_status_matches(self) -> "AnalysisShadowEvaluationView":
        expected = "reviewed" if self.review is not None else "pending"
        if self.review_status != expected:
            raise ValueError("review status does not match review presence")
        return self


class AnalysisShadowEvaluationPage(ContractModel):
    schema_version: Literal[ANALYSIS_SHADOW_EVALUATION_PAGE_SCHEMA_VERSION] = (
        ANALYSIS_SHADOW_EVALUATION_PAGE_SCHEMA_VERSION
    )
    items: tuple[AnalysisShadowEvaluationView, ...]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=200)
    total: int = Field(ge=0)
    pages: int = Field(ge=0)


class AnalysisLayerCount(ContractModel):
    layer: AnalysisEvaluationLayer
    automatic_count: int = Field(ge=0)
    human_count: int = Field(ge=0)


class AnalysisShadowEvaluationSummary(ContractModel):
    schema_version: Literal[ANALYSIS_SHADOW_EVALUATION_SUMMARY_SCHEMA_VERSION] = (
        ANALYSIS_SHADOW_EVALUATION_SUMMARY_SCHEMA_VERSION
    )
    total: int = Field(ge=0)
    pending_review: int = Field(ge=0)
    reviewed: int = Field(ge=0)
    better: int = Field(ge=0)
    equivalent: int = Field(ge=0)
    worse: int = Field(ge=0)
    not_judged: int = Field(ge=0)
    automatic_ready: int = Field(ge=0)
    automatic_limited: int = Field(ge=0)
    automatic_blocked: int = Field(ge=0)
    layer_counts: tuple[AnalysisLayerCount, ...] = Field(min_length=6, max_length=6)
    updated_at: datetime | None = None


class AnalysisShadowReviewStore(Protocol):
    def get(self, comparison_id: str) -> AnalysisShadowReview | None: ...

    def save(
        self,
        review: AnalysisShadowReview,
        *,
        expected_revision: int | None,
    ) -> AnalysisShadowReview: ...

    def list_records(self) -> list[AnalysisShadowReview]: ...


def coverage_fraction(numerator: int, denominator: int) -> AnalysisCoverageFraction:
    return AnalysisCoverageFraction(
        numerator=numerator,
        denominator=denominator,
        status=_coverage_status(numerator, denominator),
    )


def _coverage_status(
    numerator: int,
    denominator: int,
) -> Literal["complete", "partial", "missing", "not_applicable"]:
    if denominator == 0:
        return "not_applicable"
    if numerator == 0:
        return "missing"
    if numerator == denominator:
        return "complete"
    return "partial"


def matrix_cell_counts(
    record: AnalysisShadowComparisonRecord,
) -> tuple[int, int, int]:
    snapshot = record.shadow.snapshot
    if snapshot is None:
        return 0, 0, 0
    supported = missing = conflicted = 0
    for matrix in snapshot.comparison_matrices:
        for cell in matrix.cells:
            if cell.status == "supported":
                supported += 1
            elif cell.status == "missing":
                missing += 1
            else:
                conflicted += 1
    return supported, missing, conflicted
