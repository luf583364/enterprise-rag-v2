"""Versioned admin-safe records for the passive Analysis Shadow."""

from __future__ import annotations

import math
from datetime import datetime
from typing import Literal, Protocol

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.analysis import AnalysisKind
from app.domain.agent_run.claims import VerifiedAnalysisSnapshotV2
from app.domain.agent_run.execution_result import RequestRef
from app.domain.query_routing.analysis_directive import AnalysisOutputShape
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

ANALYSIS_SHADOW_RECORD_SCHEMA_VERSION = "analysis-shadow-comparison.v1"
ANALYSIS_SHADOW_PAGE_SCHEMA_VERSION = "analysis-shadow-comparison-page.v1"
ANALYSIS_SHADOW_SUMMARY_SCHEMA_VERSION = "analysis-shadow-comparison-summary.v1"

AnalysisShadowVerdict = Literal[
    "shadow_verified",
    "shadow_verified_with_limitations",
    "routing_gap",
    "evidence_gap",
    "analysis_gap",
    "budget_exceeded",
    "not_comparable",
    "shadow_error",
]
AnalysisShadowStageName = Literal[
    "directive",
    "handoff",
    "candidate",
    "verification",
    "snapshot",
]
AnalysisShadowStageStatus = Literal[
    "completed",
    "limited",
    "blocked",
    "unsupported",
    "failed",
]


class AnalysisShadowStageProjection(ContractModel):
    stage: AnalysisShadowStageName
    status: AnalysisShadowStageStatus
    duration_ms: int = Field(default=0, ge=0)
    artifact_ref: ContractId | None = None
    artifact_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    item_count: int = Field(default=0, ge=0)
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def _artifact_ref_is_complete(self) -> "AnalysisShadowStageProjection":
        if (self.artifact_ref is None) != (self.artifact_hash is None):
            raise ValueError("Analysis Shadow artifact ref/hash must appear together")
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("Analysis Shadow stage reason codes must be unique")
        return self


class AnalysisShadowEvidenceProjection(ContractModel):
    bundle_id: ContractId
    bundle_revision: int = Field(ge=1)
    bundle_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    requirement_count: int = Field(ge=0)
    evidence_item_count: int = Field(ge=0)
    covered_requirement_count: int = Field(ge=0)
    limited_requirement_count: int = Field(ge=0)
    missing_requirement_count: int = Field(ge=0)
    duplicate_group_count: int = Field(ge=0)
    conflict_count: int = Field(ge=0)
    subject_count: int = Field(ge=0)
    dimension_count: int = Field(ge=0)
    subject_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)
    dimension_ids: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=64)
    sufficiency_outcome: Literal[
        "sufficient", "delta_required", "stop_with_limitations", "refused"
    ]
    reason_codes: tuple[NonEmptyStr, ...] = ()


class AnalysisShadowDirectiveProjection(ContractModel):
    source: Literal["routing", "legacy_fallback", "unavailable"]
    directive_id: ContractId | None = None
    directive_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    analysis_kind: AnalysisKind | None = None
    subject_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)
    dimension_ids: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=64)
    dimension_selectors: tuple[NonEmptyStr, ...] = Field(
        default_factory=tuple,
        max_length=16,
    )
    time_scope: NonEmptyStr | None = None
    requested_output_shapes: tuple[AnalysisOutputShape, ...] = Field(
        default_factory=tuple,
        max_length=4,
    )
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def _artifact_is_complete(self) -> "AnalysisShadowDirectiveProjection":
        if (self.directive_id is None) != (self.directive_hash is None):
            raise ValueError("Analysis directive ref/hash must appear together")
        if self.source == "unavailable" and self.directive_id is not None:
            raise ValueError("unavailable Analysis directive cannot carry an artifact")
        if self.source != "unavailable" and self.directive_id is None:
            raise ValueError("available Analysis directive requires an artifact")
        return self


class AnalysisShadowLegacyProjection(ContractModel):
    capability_id: ContractId
    result_status: Literal["completed", "partial", "denied", "failed", "cancelled"]
    item_count: int = Field(ge=0)
    data_access_count: int = Field(ge=0)
    dimension_count: int = Field(ge=0)
    result_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")


class AnalysisShadowOutputProjection(ContractModel):
    outcome: Literal[
        "not_run",
        "verified",
        "verified_with_limitations",
        "budget_exceeded",
        "refused",
        "failed",
    ]
    strategy_id: ContractId | None = None
    strategy_version: NonEmptyStr | None = None
    verified_claim_count: int = Field(default=0, ge=0)
    rejected_claim_count: int = Field(default=0, ge=0)
    comparison_matrix_count: int = Field(default=0, ge=0)
    calculation_count: int = Field(default=0, ge=0)
    limitation_count: int = Field(default=0, ge=0)
    snapshot: VerifiedAnalysisSnapshotV2 | None = None
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _snapshot_matches_outcome(self) -> "AnalysisShadowOutputProjection":
        verified = self.outcome in {"verified", "verified_with_limitations"}
        if verified != (self.snapshot is not None):
            raise ValueError("only verified Analysis Shadow output carries a Snapshot")
        return self


class AnalysisShadowComparisonRecord(ContractModel):
    schema_version: Literal[ANALYSIS_SHADOW_RECORD_SCHEMA_VERSION] = (
        ANALYSIS_SHADOW_RECORD_SCHEMA_VERSION
    )
    comparison_id: ContractId
    execution_evidence_comparison_id: ContractId | None = None
    request_ref: RequestRef
    analysis_kind: AnalysisKind | None = None
    directive: AnalysisShadowDirectiveProjection = Field(
        default_factory=lambda: AnalysisShadowDirectiveProjection(
            source="unavailable",
            reason_codes=("ANALYSIS_DIRECTIVE_NOT_RECORDED",),
        )
    )
    legacy: AnalysisShadowLegacyProjection
    evidence: AnalysisShadowEvidenceProjection
    shadow: AnalysisShadowOutputProjection
    stages: tuple[AnalysisShadowStageProjection, ...] = Field(min_length=1, max_length=5)
    verdict: AnalysisShadowVerdict
    created_at: datetime
    expires_at: datetime

    @field_validator("created_at", "expires_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Analysis Shadow timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _record_is_closed(self) -> "AnalysisShadowComparisonRecord":
        if self.expires_at <= self.created_at:
            raise ValueError("Analysis Shadow expiry must follow creation")
        stage_names = tuple(stage.stage for stage in self.stages)
        if len(stage_names) != len(set(stage_names)):
            raise ValueError("Analysis Shadow stages must be unique")
        return self

    @property
    def record_hash(self) -> str:
        return canonical_sha256(self)


class AnalysisShadowListItem(ContractModel):
    comparison_id: ContractId
    request_id: ContractId
    trace_id: ContractId
    analysis_kind: AnalysisKind | None = None
    capability_id: ContractId
    verdict: AnalysisShadowVerdict
    evidence_item_count: int = Field(ge=0)
    verified_claim_count: int = Field(ge=0)
    limitation_count: int = Field(ge=0)
    created_at: datetime

    @classmethod
    def from_record(cls, record: AnalysisShadowComparisonRecord) -> "AnalysisShadowListItem":
        return cls(
            comparison_id=record.comparison_id,
            request_id=record.request_ref.request_id,
            trace_id=record.request_ref.trace_id,
            analysis_kind=record.analysis_kind,
            capability_id=record.legacy.capability_id,
            verdict=record.verdict,
            evidence_item_count=record.evidence.evidence_item_count,
            verified_claim_count=record.shadow.verified_claim_count,
            limitation_count=record.shadow.limitation_count,
            created_at=record.created_at,
        )


class AnalysisShadowComparisonPage(ContractModel):
    schema_version: Literal[ANALYSIS_SHADOW_PAGE_SCHEMA_VERSION] = (
        ANALYSIS_SHADOW_PAGE_SCHEMA_VERSION
    )
    items: tuple[AnalysisShadowListItem, ...]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=200)
    total: int = Field(ge=0)
    pages: int = Field(ge=0)

    @classmethod
    def build(
        cls,
        records: list[AnalysisShadowComparisonRecord],
        *,
        page: int,
        page_size: int,
    ) -> "AnalysisShadowComparisonPage":
        offset = (page - 1) * page_size
        selected = records[offset : offset + page_size]
        return cls(
            items=tuple(AnalysisShadowListItem.from_record(record) for record in selected),
            page=page,
            page_size=page_size,
            total=len(records),
            pages=math.ceil(len(records) / page_size) if records else 0,
        )


class AnalysisShadowComparisonSummary(ContractModel):
    schema_version: Literal[ANALYSIS_SHADOW_SUMMARY_SCHEMA_VERSION] = (
        ANALYSIS_SHADOW_SUMMARY_SCHEMA_VERSION
    )
    total: int = Field(ge=0)
    verified: int = Field(ge=0)
    limited: int = Field(ge=0)
    routing_gaps: int = Field(ge=0)
    evidence_gaps: int = Field(ge=0)
    analysis_gaps: int = Field(ge=0)
    errors: int = Field(ge=0)
    updated_at: datetime | None = None


class AnalysisShadowComparisonStore(Protocol):
    def append(
        self, record: AnalysisShadowComparisonRecord
    ) -> AnalysisShadowComparisonRecord: ...

    def get(self, comparison_id: str) -> AnalysisShadowComparisonRecord | None: ...

    def list_records(
        self,
        *,
        verdict: AnalysisShadowVerdict | None = None,
        analysis_kind: AnalysisKind | None = None,
        capability_id: str | None = None,
    ) -> list[AnalysisShadowComparisonRecord]: ...

    def purge_expired(self, *, limit: int = 1000) -> int: ...
