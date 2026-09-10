"""Framework-neutral Analysis -> Delivery boundary contracts."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from math import isfinite
from typing import Literal, TypeAlias

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.execution_result import (
    ArtifactRef,
    PlanRef,
    RequestRef,
    RuntimeRef,
    ScopeGrantRef,
    ScalarValue,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

ANALYSIS_OUTPUT_ENVELOPE_V1 = "analysis-output-envelope.v1"
VERIFIED_DATA_VIEW_V1 = "verified-data-view.v1"
ANALYSIS_LIMITATION_V1 = "analysis-limitation.v1"
ANALYSIS_OUTPUT_PROJECTION_V1 = "analysis-output-projection.v1"

AnalysisOutputOutcome: TypeAlias = Literal[
    "deliverable",
    "deliverable_with_limitations",
    "not_ready",
    "refused",
]
DataViewKind: TypeAlias = Literal[
    "record_set",
    "metric_set",
    "time_series",
    "comparison_matrix",
]
DataCellStatus: TypeAlias = Literal["supported", "missing", "conflicted", "masked"]
DataValueType: TypeAlias = Literal[
    "string",
    "integer",
    "decimal",
    "percentage",
    "currency",
    "date",
    "datetime",
    "boolean",
    "status",
]


class VerifiedDataColumnV1(ContractModel):
    column_id: ContractId
    semantic_field_id: NonEmptyStr
    label_key: NonEmptyStr
    value_type: DataValueType
    unit: NonEmptyStr | None = None
    sensitivity: Literal["public", "internal", "masked"]


class VerifiedDataCellV1(ContractModel):
    column_id: ContractId
    value: ScalarValue = None
    status: DataCellStatus
    evidence_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=256)
    calculation_id: ContractId | None = None
    reason_code: NonEmptyStr | None = None

    @model_validator(mode="after")
    def _status_matches_support(self) -> "VerifiedDataCellV1":
        _assert_unique(self.evidence_ids, "data cell Evidence IDs")
        if isinstance(self.value, float) and not isfinite(self.value):
            raise ValueError("data cell float must be finite")
        if self.status == "supported":
            if self.value is None or not self.evidence_ids:
                raise ValueError("supported data cell requires value and Evidence")
            if self.reason_code is not None:
                raise ValueError("supported data cell cannot carry a reason code")
        elif self.status == "missing":
            if self.value is not None or self.evidence_ids:
                raise ValueError("missing data cell cannot carry value or Evidence")
            if self.reason_code is None:
                raise ValueError("missing data cell requires a reason code")
        elif self.status == "conflicted":
            if self.value is not None or len(self.evidence_ids) < 2:
                raise ValueError("conflicted data cell requires two Evidence refs and no value")
            if self.reason_code is None:
                raise ValueError("conflicted data cell requires a reason code")
        elif self.reason_code is None:
            raise ValueError("masked data cell requires a reason code")
        return self


class VerifiedDataRowV1(ContractModel):
    row_id: ContractId
    subject_ref: ContractId | None = None
    cells: tuple[VerifiedDataCellV1, ...] = Field(min_length=1, max_length=256)

    @model_validator(mode="after")
    def _columns_are_unique(self) -> "VerifiedDataRowV1":
        _assert_unique((item.column_id for item in self.cells), "data row column IDs")
        return self


class _VerifiedDataViewPayloadV1(ContractModel):
    data_view_id: ContractId
    kind: DataViewKind
    title_key: NonEmptyStr
    subject_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=256)
    columns: tuple[VerifiedDataColumnV1, ...] = Field(min_length=1, max_length=256)
    rows: tuple[VerifiedDataRowV1, ...] = Field(default_factory=tuple, max_length=20_000)
    source_matrix_ref: ContractId | None = None
    source_calculation_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=256)

    @model_validator(mode="after")
    def _view_is_rectangular_and_unique(self) -> "_VerifiedDataViewPayloadV1":
        _assert_unique(self.subject_refs, "data view subject refs")
        _assert_unique((item.column_id for item in self.columns), "data view column IDs")
        _assert_unique((item.row_id for item in self.rows), "data view row IDs")
        _assert_unique(self.source_calculation_ids, "data view calculation IDs")
        expected = {item.column_id for item in self.columns}
        for row in self.rows:
            if {item.column_id for item in row.cells} != expected:
                raise ValueError("data view row must contain exactly one cell for every column")
        if self.kind == "comparison_matrix" and self.source_matrix_ref is None:
            raise ValueError("comparison matrix data view requires source_matrix_ref")
        if self.kind != "comparison_matrix" and self.source_matrix_ref is not None:
            raise ValueError("only comparison matrix data view may carry source_matrix_ref")
        return self


class VerifiedDataViewV1(_VerifiedDataViewPayloadV1):
    schema_version: Literal[VERIFIED_DATA_VIEW_V1] = VERIFIED_DATA_VIEW_V1
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create(cls, **values) -> "VerifiedDataViewV1":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _VerifiedDataViewPayloadV1(**values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _hash_matches_payload(self) -> "VerifiedDataViewV1":
        payload = _VerifiedDataViewPayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("verified data view content hash mismatch")
        return self


class AnalysisLimitationV1(ContractModel):
    schema_version: Literal[ANALYSIS_LIMITATION_V1] = ANALYSIS_LIMITATION_V1
    limitation_id: ContractId
    code: NonEmptyStr
    message: NonEmptyStr
    severity: Literal["info", "warning", "blocking"]
    related_claim_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=256)
    related_data_view_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=256)
    evidence_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=256)

    @model_validator(mode="after")
    def _references_are_unique(self) -> "AnalysisLimitationV1":
        _assert_unique(self.related_claim_ids, "limitation Claim IDs")
        _assert_unique(self.related_data_view_ids, "limitation data view IDs")
        _assert_unique(self.evidence_ids, "limitation Evidence IDs")
        return self


def merge_analysis_limitations(
    limitations: Iterable[AnalysisLimitationV1],
) -> tuple[AnalysisLimitationV1, ...]:
    """Merge one limitation code across independently analyzed report metrics."""

    by_code: dict[str, list[AnalysisLimitationV1]] = {}
    for item in limitations:
        resolved = AnalysisLimitationV1.model_validate(
            item.model_dump(mode="python", round_trip=True)
        )
        by_code.setdefault(resolved.code, []).append(resolved)

    merged: list[AnalysisLimitationV1] = []
    for code in sorted(by_code):
        items = by_code[code]
        first = items[0]
        if any(
            item.message != first.message or item.severity != first.severity for item in items[1:]
        ):
            raise ValueError("conflicting Analysis limitation semantics")
        if len(items) == 1:
            merged.append(first)
            continue
        related_claim_ids = tuple(
            sorted({value for item in items for value in item.related_claim_ids})
        )
        related_data_view_ids = tuple(
            sorted({value for item in items for value in item.related_data_view_ids})
        )
        evidence_ids = tuple(sorted({value for item in items for value in item.evidence_ids}))
        identity = {
            "code": code,
            "message": first.message,
            "severity": first.severity,
            "related_claim_ids": related_claim_ids,
            "related_data_view_ids": related_data_view_ids,
            "evidence_ids": evidence_ids,
        }
        merged.append(
            AnalysisLimitationV1(
                limitation_id=("analysis-limitation-merged-" + canonical_sha256(identity)[:24]),
                code=code,
                message=first.message,
                severity=first.severity,
                related_claim_ids=related_claim_ids,
                related_data_view_ids=related_data_view_ids,
                evidence_ids=evidence_ids,
            )
        )
    return tuple(merged)


class _AnalysisOutputPayloadV1(ContractModel):
    analysis_output_id: ContractId
    request_ref: RequestRef
    plan_ref: PlanRef
    scope_grant_ref: ScopeGrantRef
    runtime_ref: RuntimeRef
    verified_snapshot_ref: ArtifactRef | None = None
    verified_snapshot_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    outcome: AnalysisOutputOutcome
    verified_data_views: tuple[VerifiedDataViewV1, ...] = Field(
        default_factory=tuple,
        max_length=64,
    )
    limitations: tuple[AnalysisLimitationV1, ...] = Field(default_factory=tuple, max_length=64)
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=64)
    data_as_of: datetime | None = None
    produced_at: datetime

    @field_validator("data_as_of", "produced_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("Analysis output timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _outcome_is_closed(self) -> "_AnalysisOutputPayloadV1":
        _assert_unique(
            (item.data_view_id for item in self.verified_data_views),
            "Analysis output data view IDs",
        )
        _assert_unique(
            (item.limitation_id for item in self.limitations),
            "Analysis output limitation IDs",
        )
        _assert_unique(self.reason_codes, "Analysis output reason codes")
        deliverable = self.outcome in {"deliverable", "deliverable_with_limitations"}
        if deliverable != (self.verified_snapshot_ref is not None):
            raise ValueError("deliverable Analysis output requires exactly one snapshot ref")
        if deliverable != (self.verified_snapshot_hash is not None):
            raise ValueError("deliverable Analysis output requires exactly one snapshot hash")
        if (
            self.verified_snapshot_ref is not None
            and self.verified_snapshot_hash != self.verified_snapshot_ref.artifact_hash
        ):
            raise ValueError("verified snapshot ref/hash mismatch")
        if not deliverable and self.verified_data_views:
            raise ValueError("non-deliverable Analysis output cannot carry data views")
        if self.outcome == "deliverable" and self.limitations:
            raise ValueError("deliverable outcome cannot carry limitations")
        if self.outcome == "deliverable_with_limitations" and not self.limitations:
            raise ValueError("limited deliverable requires at least one limitation")
        if not (
            self.scope_grant_ref.issued_at <= self.produced_at < self.scope_grant_ref.expires_at
        ):
            raise ValueError("Analysis output requires an active ScopeGrant")
        return self


class AnalysisOutputEnvelopeV1(_AnalysisOutputPayloadV1):
    schema_version: Literal[ANALYSIS_OUTPUT_ENVELOPE_V1] = ANALYSIS_OUTPUT_ENVELOPE_V1
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create(cls, **values) -> "AnalysisOutputEnvelopeV1":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _AnalysisOutputPayloadV1(**values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _hash_matches_payload(self) -> "AnalysisOutputEnvelopeV1":
        payload = _AnalysisOutputPayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Analysis output content hash mismatch")
        return self

    def to_ref(self) -> ArtifactRef:
        return ArtifactRef(
            artifact_id=self.analysis_output_id,
            revision=1,
            artifact_hash=self.content_hash,
        )


class AnalysisOutputProjectionV1(ContractModel):
    schema_version: Literal[ANALYSIS_OUTPUT_PROJECTION_V1] = ANALYSIS_OUTPUT_PROJECTION_V1
    idempotency_key: NonEmptyStr
    analysis_output_ref: ArtifactRef | None = None
    outcome: AnalysisOutputOutcome
    verified_claim_count: int = Field(ge=0)
    data_view_count: int = Field(ge=0)
    limitation_count: int = Field(ge=0)
    next_action: Literal[
        "continue_to_delivery",
        "continue_to_delivery_limited",
        "request_bounded_replan",
        "refuse",
    ]
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def _projection_matches_outcome(self) -> "AnalysisOutputProjectionV1":
        expected = {
            "deliverable": "continue_to_delivery",
            "deliverable_with_limitations": "continue_to_delivery_limited",
            "not_ready": "request_bounded_replan",
            "refused": "refuse",
        }[self.outcome]
        if self.next_action != expected:
            raise ValueError("Analysis output projection next_action mismatch")
        if (self.analysis_output_ref is not None) != self.outcome.startswith("deliverable"):
            raise ValueError("only deliverable projection may carry Analysis output ref")
        _assert_unique(self.reason_codes, "Analysis output projection reason codes")
        return self

    @property
    def projection_hash(self) -> str:
        return canonical_sha256(self)


def _assert_unique(values: Iterable[str], label: str) -> None:
    materialized = tuple(values)
    if len(materialized) != len(set(materialized)):
        raise ValueError(f"{label} must be unique")
