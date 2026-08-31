"""Versioned read model for administrator execution and answer review."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, field_validator, model_validator

from app.domain.observability.operation_snapshot import (
    OPERATION_STAGE_LAYERS,
    OperationLayer,
    SafeIdentifier,
    SafeReasonCode,
    StageAuthority,
    StageStatus,
)
from app.domain.query_routing.query_envelope import ContractModel

OPERATION_REVIEW_SCHEMA_VERSION = "operation-review.v1"

ReviewText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1_000)]
ComparisonVerdict = Literal["aligned", "partial", "legacy_only", "failed"]
ComparisonAssessment = Literal["match", "warning", "missing", "failure"]
QualityVerdict = Literal["pass", "review", "blocked", "not_assessable"]
QualityCheckStatus = Literal["pass", "warning", "fail", "not_recorded"]
BadCaseStatus = Literal["pending", "promoted", "rejected"]


class OperationQuerySummaryV1(ContractModel):
    route: ReviewText
    query_type: ReviewText
    standalone_query: ReviewText = ""
    answer_preview: ReviewText = ""
    latency_ms: int = Field(ge=0, le=86_400_000)
    disposition: Literal["proceed", "clarify", "reject"]
    terminal_stage: Literal[
        "routing", "authorization", "execution", "evidence", "analysis", "delivery"
    ]
    refused: bool
    execution_invoked: bool
    retrieval_invoked: bool
    reason_codes: tuple[SafeReasonCode, ...] = Field(default_factory=tuple, max_length=64)


class OperationComparisonRowV1(ContractModel):
    layer: OperationLayer
    expected: Literal["primary_succeeded"] = "primary_succeeded"
    actual_status: StageStatus
    actual_authority: StageAuthority
    assessment: ComparisonAssessment
    duration_ms: int | None = Field(default=None, ge=0, le=86_400_000)
    metric_count: int = Field(ge=0, le=64)
    artifact_count: int = Field(ge=0, le=64)
    reason_codes: tuple[SafeReasonCode, ...] = Field(default_factory=tuple, max_length=64)


class ExecutionComparisonV1(ContractModel):
    verdict: ComparisonVerdict
    rows: tuple[OperationComparisonRowV1, ...] = Field(min_length=5, max_length=5)
    reason_codes: tuple[SafeReasonCode, ...] = Field(default_factory=tuple, max_length=64)

    @model_validator(mode="after")
    def _fixed_layer_order(self) -> "ExecutionComparisonV1":
        if tuple(row.layer for row in self.rows) != OPERATION_STAGE_LAYERS:
            raise ValueError("comparison rows must use the fixed five-layer order")
        return self


class QualityCheckV1(ContractModel):
    check_id: Literal[
        "answer_available",
        "evidence_available",
        "citations_available",
        "conflict_free",
        "audit_clean",
        "five_layer_complete",
    ]
    label: ReviewText
    status: QualityCheckStatus
    detail: ReviewText


class EvidencePreviewV1(ContractModel):
    citation_id: SafeIdentifier
    source_type: SafeIdentifier
    file_id: SafeIdentifier | None = None
    file_name: ReviewText = ""
    page: int | None = Field(default=None, ge=1, le=10_000_000)
    score: float | None = Field(default=None, ge=0, le=1_000_000_000)
    preview_text: ReviewText = ""


class LinkedBadCaseV1(ContractModel):
    case_id: SafeIdentifier
    status: BadCaseStatus
    label: ReviewText = ""


class AnswerQualityReviewV1(ContractModel):
    verdict: QualityVerdict
    checks: tuple[QualityCheckV1, ...] = Field(min_length=6, max_length=6)
    evidence_count: int = Field(ge=0, le=1_000_000_000)
    citation_count: int = Field(ge=0, le=1_000_000_000)
    evidence: tuple[EvidencePreviewV1, ...] = Field(default_factory=tuple, max_length=20)
    linked_bad_case: LinkedBadCaseV1 | None = None
    reason_codes: tuple[SafeReasonCode, ...] = Field(default_factory=tuple, max_length=64)


class OperationReviewV1(ContractModel):
    schema_version: Literal[OPERATION_REVIEW_SCHEMA_VERSION] = OPERATION_REVIEW_SCHEMA_VERSION
    request_id: SafeIdentifier
    generated_at: datetime
    query: OperationQuerySummaryV1
    comparison: ExecutionComparisonV1
    quality: AnswerQualityReviewV1

    @field_validator("generated_at")
    @classmethod
    def _generated_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("generated_at must be timezone-aware")
        return value
