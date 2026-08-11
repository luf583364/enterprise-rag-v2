"""Versioned contracts for governed BadCase review and safe artifact association."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, field_validator, model_validator

from app.domain.query_routing.query_envelope import ContractModel

BADCASE_REVIEW_LINK_SCHEMA_VERSION = "badcase-review-link.v1"
BADCASE_REVIEW_CASE_SCHEMA_VERSION = "badcase-review-case.v1"
BADCASE_REVIEW_METADATA_KEY = "governed_review_link"

BadCaseStatus = Literal["pending", "promoted", "rejected"]
BadCaseReviewAuthority = Literal["none", "legacy", "governed"]
BadCaseTargetModule = Literal[
    "routing",
    "authorization",
    "context_resolution",
    "retrieval",
    "evidence_mapping",
    "execution",
    "analysis",
    "slot_extraction",
    "ingestion_ocr",
    "performance",
    "db",
    "other",
]
BadCaseAssociationKind = Literal[
    "operation_snapshot",
    "execution_evidence_comparison",
    "analysis_shadow_evaluation",
]
BadCaseAssociationStatus = Literal[
    "available",
    "not_recorded",
    "disabled",
    "expired",
    "unavailable",
    "mismatch",
]

BADCASE_ASSOCIATION_KINDS: tuple[BadCaseAssociationKind, ...] = (
    "operation_snapshot",
    "execution_evidence_comparison",
    "analysis_shadow_evaluation",
)

SafeAssociationId = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=256,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:@+-]{0,255}$",
    ),
]
SafeReasonCode = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=128,
        pattern=r"^[A-Z][A-Z0-9_]{0,127}$",
    ),
]
ReviewLabel = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=120),
]
ReviewExpectedAnswer = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=4000),
]
ReviewNote = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=1000),
]
BadCaseQuery = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=16000),
]


class BadCaseReviewArtifactRefV1(ContractModel):
    artifact_id: SafeAssociationId
    artifact_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class BadCaseReviewAssociationV1(ContractModel):
    kind: BadCaseAssociationKind
    status: BadCaseAssociationStatus
    artifacts: tuple[BadCaseReviewArtifactRefV1, ...] = Field(
        default_factory=tuple,
        max_length=32,
    )
    reason_codes: tuple[SafeReasonCode, ...] = Field(min_length=1, max_length=32)

    @field_validator("artifacts")
    @classmethod
    def _artifact_ids_are_unique(
        cls,
        value: tuple[BadCaseReviewArtifactRefV1, ...],
    ) -> tuple[BadCaseReviewArtifactRefV1, ...]:
        identifiers = tuple(item.artifact_id for item in value)
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("association artifact IDs must be unique")
        return value

    @field_validator("reason_codes")
    @classmethod
    def _reason_codes_are_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("association reason codes must be unique")
        return value

    @model_validator(mode="after")
    def _availability_is_closed(self) -> "BadCaseReviewAssociationV1":
        if self.status == "available" and not self.artifacts:
            raise ValueError("available association requires artifacts")
        if self.status != "available" and self.artifacts:
            raise ValueError("unavailable association cannot expose artifacts")
        return self


class BadCaseReviewInputV1(ContractModel):
    label: ReviewLabel
    target_module: BadCaseTargetModule
    expected_answer: ReviewExpectedAnswer = ""
    note: ReviewNote = ""
    expected_revision: int | None = Field(default=None, ge=1)


class BadCaseDispositionInputV1(ContractModel):
    expected_review_revision: int = Field(ge=1)


class BadCaseReviewLinkV1(ContractModel):
    schema_version: Literal[BADCASE_REVIEW_LINK_SCHEMA_VERSION] = BADCASE_REVIEW_LINK_SCHEMA_VERSION
    case_id: SafeAssociationId
    request_id: SafeAssociationId
    revision: int = Field(ge=1)
    label: ReviewLabel
    target_module: BadCaseTargetModule
    expected_answer: ReviewExpectedAnswer = ""
    note: ReviewNote = ""
    reviewer_actor_id: SafeAssociationId
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("BadCase review timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _timestamps_are_monotonic(self) -> "BadCaseReviewLinkV1":
        if self.updated_at < self.created_at:
            raise ValueError("BadCase review timestamps are not monotonic")
        return self


class BadCaseReviewCaseV1(ContractModel):
    schema_version: Literal[BADCASE_REVIEW_CASE_SCHEMA_VERSION] = BADCASE_REVIEW_CASE_SCHEMA_VERSION
    case_id: SafeAssociationId
    case_status: BadCaseStatus
    query: BadCaseQuery
    source_request_id: SafeAssociationId | None = None
    review_authority: BadCaseReviewAuthority
    label: str = Field(default="", max_length=120)
    target_module: BadCaseTargetModule | None = None
    expected_answer: ReviewExpectedAnswer = ""
    note: ReviewNote = ""
    review_link: BadCaseReviewLinkV1 | None = None
    associations: tuple[
        BadCaseReviewAssociationV1,
        BadCaseReviewAssociationV1,
        BadCaseReviewAssociationV1,
    ]
    created_at: datetime
    promoted_at: datetime | None = None

    @field_validator("label", mode="before")
    @classmethod
    def _strip_label(cls, value: object) -> str:
        return str(value or "").strip()

    @field_validator("created_at", "promoted_at")
    @classmethod
    def _case_timestamps_are_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("BadCase timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _case_projection_is_closed(self) -> "BadCaseReviewCaseV1":
        association_kinds = tuple(item.kind for item in self.associations)
        if association_kinds != BADCASE_ASSOCIATION_KINDS:
            raise ValueError("BadCase review case must use fixed association order")

        if self.review_authority == "governed":
            if self.review_link is None:
                raise ValueError("governed authority requires review_link")
            if self.review_link.case_id != self.case_id:
                raise ValueError("review_link case_id must match case_id")
            if self.review_link.request_id != self.source_request_id:
                raise ValueError("review_link request_id must match source_request_id")
            projected = (
                self.label,
                self.target_module,
                self.expected_answer,
                self.note,
            )
            governed = (
                self.review_link.label,
                self.review_link.target_module,
                self.review_link.expected_answer,
                self.review_link.note,
            )
            if projected != governed:
                raise ValueError("review fields must match review_link")
        elif self.review_link is not None:
            raise ValueError("only governed authority may carry review_link")

        operation = self.associations[0]
        if operation.status == "available":
            if self.source_request_id is None:
                raise ValueError("available operation snapshot requires source_request_id")
            if len(operation.artifacts) != 1:
                raise ValueError("available operation snapshot requires one request artifact")
            if operation.artifacts[0].artifact_id != self.source_request_id:
                raise ValueError("operation snapshot artifact must match source_request_id")

        if self.case_status == "promoted":
            if self.promoted_at is None:
                raise ValueError("promoted case requires promoted_at")
        elif self.promoted_at is not None:
            raise ValueError("only promoted case may carry promoted_at")
        if self.promoted_at is not None and self.promoted_at < self.created_at:
            raise ValueError("BadCase timestamps are not monotonic")
        return self
