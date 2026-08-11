"""Versioned payload-free contract for administrator operations diagnostics."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    Field,
    StrictFloat,
    StrictInt,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.domain.query_routing.query_envelope import ContractModel

OPERATION_SNAPSHOT_SCHEMA_VERSION = "operation-snapshot.v1"

OperationLayer = Literal[
    "query_routing",
    "execution",
    "evidence",
    "analysis",
    "delivery",
]
OPERATION_STAGE_LAYERS: tuple[OperationLayer, ...] = (
    "query_routing",
    "execution",
    "evidence",
    "analysis",
    "delivery",
)

OverallStatus = Literal[
    "complete",
    "partial",
    "legacy_only",
    "failed",
    "refused",
    "clarification_required",
]
StageStatus = Literal[
    "succeeded",
    "limited",
    "failed",
    "rejected",
    "clarification_required",
    "shadow_only",
    "not_recorded",
    "not_applicable",
]
StageAuthority = Literal["primary", "shadow", "legacy", "none"]
SourceKind = Literal[
    "query_log",
    "audit",
    "runtime_span",
    "evidence_store",
    "execution_evidence_comparison",
    "analysis_shadow",
    "delivery_shadow",
]
ArtifactType = Literal[
    "query_envelope",
    "route_plan",
    "execution_plan",
    "execution_batch",
    "evidence_bundle",
    "analysis_output",
    "delivery_plan",
    "answer_view",
]
MetricName = Literal[
    "routing.goal_count",
    "routing.missing_requirement_count",
    "execution.node_count",
    "execution.failed_node_count",
    "execution.round_count",
    "execution.tool_call_count",
    "evidence.item_count",
    "evidence.requirement_count",
    "evidence.covered_requirement_count",
    "evidence.conflict_count",
    "evidence.limitation_count",
    "analysis.candidate_claim_count",
    "analysis.verified_claim_count",
    "analysis.rejected_claim_count",
    "analysis.limitation_count",
    "delivery.section_count",
    "delivery.block_count",
    "delivery.citation_count",
]
MetricUnit = Literal["count", "ms", "fraction", "tokens", "bytes"]
AvailabilityStatus = Literal[
    "available",
    "not_recorded",
    "disabled",
    "expired",
    "unavailable",
    "rejected",
]

SafeIdentifier = Annotated[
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
        pattern=r"^[A-Z][A-Z0-9_.|-]{0,127}$",
    ),
]
SafeMetricValue = Annotated[
    StrictInt | StrictFloat,
    Field(ge=0, le=1_000_000_000_000),
]


def _require_unique(values: tuple[object, ...], label: str) -> None:
    if len(values) != len(set(values)):
        raise ValueError(f"{label} must be unique")


class RuntimeVersionProjectionV1(ContractModel):
    """Allowlisted runtime identifiers; absent data remains absent."""

    release_id: SafeIdentifier | None = None
    configuration_version: SafeIdentifier | None = None
    capability_registry_version: SafeIdentifier | None = None
    data_profile_version: SafeIdentifier | None = None
    source_binding_version: SafeIdentifier | None = None
    policy_snapshot_version: SafeIdentifier | None = None
    index_versions: tuple[SafeIdentifier, ...] = Field(default_factory=tuple, max_length=64)

    @model_validator(mode="after")
    def _index_versions_are_unique(self) -> "RuntimeVersionProjectionV1":
        _require_unique(self.index_versions, "runtime index versions")
        return self


class SafeArtifactRefV1(ContractModel):
    """A stable artifact identity without the artifact payload or storage location."""

    artifact_type: ArtifactType
    artifact_id: SafeIdentifier
    artifact_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    revision: StrictInt | None = Field(default=None, ge=1, le=2_147_483_647)


class SafeMetricV1(ContractModel):
    """A bounded scalar from the explicit operations metric allowlist."""

    name: MetricName
    value: SafeMetricValue
    unit: MetricUnit

    @model_validator(mode="after")
    def _fraction_is_bounded(self) -> "SafeMetricV1":
        if self.unit == "fraction" and self.value > 1:
            raise ValueError("fraction metric value cannot exceed 1")
        return self


class OperationStageV1(ContractModel):
    layer: OperationLayer
    status: StageStatus
    authority: StageAuthority
    source_kinds: tuple[SourceKind, ...] = Field(default_factory=tuple, max_length=7)
    duration_ms: StrictInt | None = Field(
        default=None,
        ge=0,
        le=86_400_000,
    )
    artifact_refs: tuple[SafeArtifactRefV1, ...] = Field(
        default_factory=tuple,
        max_length=64,
    )
    metrics: tuple[SafeMetricV1, ...] = Field(default_factory=tuple, max_length=64)
    reason_codes: tuple[SafeReasonCode, ...] = Field(default_factory=tuple, max_length=64)

    @model_validator(mode="after")
    def _stage_is_closed(self) -> "OperationStageV1":
        _require_unique(self.source_kinds, "stage source kinds")
        _require_unique(self.reason_codes, "stage reason codes")
        _require_unique(
            tuple(
                (item.artifact_type, item.artifact_id, item.revision) for item in self.artifact_refs
            ),
            "stage artifact refs",
        )
        _require_unique(tuple(item.name for item in self.metrics), "stage metric names")

        if self.authority == "none" and self.artifact_refs:
            raise ValueError("authority=none cannot carry artifact refs")
        if self.status == "shadow_only" and self.authority != "shadow":
            raise ValueError("shadow_only status requires authority=shadow")
        if self.status in {"not_recorded", "not_applicable"} and (
            self.duration_ms is not None or self.metrics
        ):
            raise ValueError("not_recorded/not_applicable cannot report duration or metrics")
        return self


class AvailabilityV1(ContractModel):
    source_kind: SourceKind
    status: AvailabilityStatus
    reason_codes: tuple[SafeReasonCode, ...] = Field(default_factory=tuple, max_length=64)

    @model_validator(mode="after")
    def _reason_codes_are_unique(self) -> "AvailabilityV1":
        _require_unique(self.reason_codes, "availability reason codes")
        return self


class AuditSummaryV1(ContractModel):
    record_count: StrictInt = Field(ge=0, le=1_000_000_000)
    allowed_count: StrictInt = Field(ge=0, le=1_000_000_000)
    denied_count: StrictInt = Field(ge=0, le=1_000_000_000)
    failed_count: StrictInt = Field(ge=0, le=1_000_000_000)
    reason_codes: tuple[SafeReasonCode, ...] = Field(default_factory=tuple, max_length=64)

    @model_validator(mode="after")
    def _counts_are_closed(self) -> "AuditSummaryV1":
        _require_unique(self.reason_codes, "audit summary reason codes")
        classified_count = self.allowed_count + self.denied_count + self.failed_count
        if classified_count > self.record_count:
            raise ValueError("classified audit counts cannot exceed record_count")
        return self


class OperationSnapshotV1(ContractModel):
    """Safe, immutable five-layer view over already-recorded runtime facts."""

    schema_version: Literal[OPERATION_SNAPSHOT_SCHEMA_VERSION] = OPERATION_SNAPSHOT_SCHEMA_VERSION
    request_id: SafeIdentifier
    trace_id: SafeIdentifier
    generated_at: datetime
    overall_status: OverallStatus
    runtime: RuntimeVersionProjectionV1
    stages: tuple[OperationStageV1, ...] = Field(min_length=5, max_length=5)
    availability: tuple[AvailabilityV1, ...] = Field(default_factory=tuple, max_length=7)
    audit_summary: AuditSummaryV1

    @field_validator("generated_at")
    @classmethod
    def _generated_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("generated_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _snapshot_is_closed(self) -> "OperationSnapshotV1":
        if self.request_id != self.trace_id:
            raise ValueError("request_id must equal trace_id")
        if tuple(stage.layer for stage in self.stages) != OPERATION_STAGE_LAYERS:
            raise ValueError("stages must use the fixed five-layer order")
        _require_unique(
            tuple(item.source_kind for item in self.availability),
            "availability source kinds",
        )
        if self.overall_status == "complete" and any(
            stage.authority != "primary" or stage.status != "succeeded" for stage in self.stages
        ):
            raise ValueError("complete requires five succeeded primary stages")
        return self
