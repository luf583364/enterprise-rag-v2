"""Payload-free comparison contracts for the Execution -> Evidence rollout."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal, Protocol

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.execution_result import RequestRef, RuntimeRef, ScopeGrantRef
from app.domain.observability.execution_evidence_trace import OrchestrationGraphView
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

EXECUTION_EVIDENCE_COMPARISON_SCHEMA_VERSION = "execution-evidence-comparison.v1"
COMPARISON_PAGE_SCHEMA_VERSION = "execution-evidence-comparison-page.v1"
COMPARISON_SUMMARY_SCHEMA_VERSION = "execution-evidence-comparison-summary.v1"

ComparisonVerdict = Literal[
    "match",
    "expected_governance_delta",
    "mismatch",
    "incomplete",
    "comparison_error",
]
DimensionOutcome = Literal[
    "match",
    "expected_governance_delta",
    "mismatch",
    "incomplete",
    "not_comparable",
]
ComparisonDimensionId = Literal[
    "lineage",
    "data_access_count",
    "memory_read_count",
    "pipeline_status",
    "db_projection",
    "analytics_projection",
    "rag_source_order",
    "citation_order",
    "result",
    "evidence_governance",
]
ProjectionStatus = Literal["observed", "not_applicable", "unavailable"]
PipelineResultStatus = Literal[
    "completed", "partial", "denied", "failed", "cancelled"
]

_HASH_PATTERN = r"^[0-9a-f]{64}$"
_REPLAY_REF_PATTERN = r"^replay:[0-9a-f]{32}$"
_SAFE_TOKEN = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]{0,127}$")


class ComparisonLineageProjection(ContractModel):
    """Safe identity/version proof for one side; never contains payload values."""

    scope_grant_ref: ScopeGrantRef
    runtime_ref: RuntimeRef
    source_snapshot_hashes: tuple[str, ...] = Field(default_factory=tuple, max_length=64)

    @field_validator("source_snapshot_hashes")
    @classmethod
    def _snapshot_hashes_are_sorted_unique(
        cls, value: tuple[str, ...]
    ) -> tuple[str, ...]:
        if value != tuple(sorted(set(value))):
            raise ValueError("source snapshot hashes must be sorted and unique")
        if any(len(item) != 64 or any(char not in "0123456789abcdef" for char in item) for item in value):
            raise ValueError("source snapshot hashes must be lowercase sha256 values")
        return value


class SafeResultDimensionProjection(ContractModel):
    """Caller-selected applicable dimension represented only by hashes and IDs."""

    dimension: Literal[
        "db_projection",
        "analytics_projection",
        "rag_source_order",
        "citation_order",
        "result",
    ]
    status: ProjectionStatus
    fingerprint: str | None = Field(default=None, pattern=_HASH_PATTERN)
    item_count: int = Field(default=0, ge=0)
    semantic_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=128)

    @field_validator("semantic_ids")
    @classmethod
    def _semantic_ids_are_safe(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(_SAFE_TOKEN.fullmatch(item) is None for item in value):
            raise ValueError("comparison semantic ids must be bounded identifiers")
        return value

    @model_validator(mode="after")
    def _status_controls_content(self) -> "SafeResultDimensionProjection":
        if self.status == "observed" and self.fingerprint is None:
            raise ValueError("observed comparison dimension requires a fingerprint")
        if self.status != "observed" and (
            self.fingerprint is not None or self.item_count or self.semantic_ids
        ):
            raise ValueError("non-observed comparison dimension cannot carry result metadata")
        if self.semantic_ids != tuple(sorted(set(self.semantic_ids))):
            raise ValueError("comparison semantic ids must be sorted and unique")
        return self


class EvidenceGovernanceProjection(ContractModel):
    applied: bool
    accepted_count: int = Field(default=0, ge=0)
    rejected_count: int = Field(default=0, ge=0)
    deduplicated_count: int = Field(default=0, ge=0)
    conflict_count: int = Field(default=0, ge=0)
    covered_requirement_count: int = Field(default=0, ge=0)
    limited_requirement_count: int = Field(default=0, ge=0)
    data_control_block_count: int = Field(default=0, ge=0)
    sufficiency_outcome: Literal[
        "not_evaluated",
        "sufficient",
        "delta_required",
        "stop_with_limitations",
        "refused",
    ] = "not_evaluated"
    delta_attempts: int = Field(default=0, ge=0, le=1)

    @model_validator(mode="after")
    def _not_applied_is_empty(self) -> "EvidenceGovernanceProjection":
        counters = (
            self.accepted_count,
            self.rejected_count,
            self.deduplicated_count,
            self.conflict_count,
            self.covered_requirement_count,
            self.limited_requirement_count,
            self.data_control_block_count,
            self.delta_attempts,
        )
        if not self.applied and (
            any(counters) or self.sufficiency_outcome != "not_evaluated"
        ):
            raise ValueError("non-applied governance projection must be empty")
        if self.applied and self.sufficiency_outcome == "not_evaluated":
            raise ValueError("applied governance projection requires an outcome")
        return self


class ComparisonSideProjection(ContractModel):
    pipeline: Literal["legacy", "v1"]
    lineage: ComparisonLineageProjection
    result_status: PipelineResultStatus
    data_access_count: int = Field(ge=0)
    memory_read_count: int = Field(ge=0)
    duration_ms: int = Field(ge=0)
    dimensions: tuple[SafeResultDimensionProjection, ...] = Field(max_length=5)
    governance: EvidenceGovernanceProjection

    @model_validator(mode="after")
    def _dimensions_are_unique(self) -> "ComparisonSideProjection":
        ids = tuple(item.dimension for item in self.dimensions)
        if len(ids) != len(set(ids)):
            raise ValueError("comparison dimensions must be unique")
        if ids != tuple(sorted(ids)):
            raise ValueError("comparison dimensions must use deterministic order")
        if self.pipeline == "legacy" and self.governance.applied:
            raise ValueError("legacy projection cannot claim v1 Evidence governance")
        return self


class ComparisonDimensionResult(ContractModel):
    dimension: ComparisonDimensionId
    outcome: DimensionOutcome
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=16)

    @field_validator("reason_codes")
    @classmethod
    def _reason_codes_are_safe_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)) or any(
            not item
            or len(item) > 96
            or not item.replace("_", "").replace(".", "").isalnum()
            for item in value
        ):
            raise ValueError("comparison reason codes must be safe unique identifiers")
        return value


class ExecutionEvidenceComparisonInput(ContractModel):
    request_ref: RequestRef
    capability_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=64)
    legacy: ComparisonSideProjection
    v1: ComparisonSideProjection
    graph_ref: ContractId | None = None
    graph_hash: str | None = Field(default=None, pattern=_HASH_PATTERN)
    restricted_replay_ref: str | None = Field(default=None, pattern=_REPLAY_REF_PATTERN)
    created_at: datetime
    retention_days: int = Field(default=30, ge=1, le=365)

    @field_validator("created_at")
    @classmethod
    def _created_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("comparison timestamp must be timezone-aware")
        return value

    @field_validator("capability_ids")
    @classmethod
    def _capability_ids_are_safe(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(_SAFE_TOKEN.fullmatch(item) is None for item in value):
            raise ValueError("comparison capability ids must be bounded identifiers")
        return value

    @model_validator(mode="after")
    def _input_is_closed(self) -> "ExecutionEvidenceComparisonInput":
        if self.legacy.pipeline != "legacy" or self.v1.pipeline != "v1":
            raise ValueError("comparison sides must be legacy and v1")
        if self.capability_ids != tuple(sorted(set(self.capability_ids))):
            raise ValueError("comparison capability ids must be sorted and unique")
        if (self.graph_ref is None) != (self.graph_hash is None):
            raise ValueError("comparison graph ref and hash must appear together")
        return self


class ExecutionEvidenceComparisonRecord(ContractModel):
    schema_version: Literal[EXECUTION_EVIDENCE_COMPARISON_SCHEMA_VERSION] = (
        EXECUTION_EVIDENCE_COMPARISON_SCHEMA_VERSION
    )
    comparison_id: ContractId
    request_ref: RequestRef
    capability_ids: tuple[ContractId, ...]
    legacy: ComparisonSideProjection
    v1: ComparisonSideProjection
    comparability: Literal["comparable", "not_comparable"]
    verdict: ComparisonVerdict
    dimensions: tuple[ComparisonDimensionResult, ...] = Field(min_length=1)
    graph_ref: ContractId | None = None
    graph_hash: str | None = Field(default=None, pattern=_HASH_PATTERN)
    restricted_replay_ref: str | None = Field(default=None, pattern=_REPLAY_REF_PATTERN)
    latency_delta_ms: int
    created_at: datetime
    expires_at: datetime

    @model_validator(mode="after")
    def _record_is_consistent(self) -> "ExecutionEvidenceComparisonRecord":
        if self.expires_at <= self.created_at:
            raise ValueError("comparison expiry must follow creation")
        if self.latency_delta_ms != self.v1.duration_ms - self.legacy.duration_ms:
            raise ValueError("comparison latency delta must be exact")
        if (self.graph_ref is None) != (self.graph_hash is None):
            raise ValueError("comparison graph ref and hash must appear together")
        dimension_ids = tuple(item.dimension for item in self.dimensions)
        if len(dimension_ids) != len(set(dimension_ids)):
            raise ValueError("comparison result dimensions must be unique")
        if self.comparability == "not_comparable" and self.verdict != "incomplete":
            raise ValueError("not-comparable comparison must use incomplete verdict")
        return self

    @property
    def record_hash(self) -> str:
        return canonical_sha256(self)


class ExecutionEvidenceComparisonPage(ContractModel):
    schema_version: Literal[COMPARISON_PAGE_SCHEMA_VERSION] = COMPARISON_PAGE_SCHEMA_VERSION
    items: tuple[ExecutionEvidenceComparisonRecord, ...]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=200)
    total: int = Field(ge=0)
    pages: int = Field(ge=0)


class ExecutionEvidenceComparisonSummary(ContractModel):
    schema_version: Literal[COMPARISON_SUMMARY_SCHEMA_VERSION] = (
        COMPARISON_SUMMARY_SCHEMA_VERSION
    )
    total: int = Field(ge=0)
    comparable: int = Field(ge=0)
    match: int = Field(ge=0)
    expected_governance_delta: int = Field(ge=0)
    mismatch: int = Field(ge=0)
    incomplete: int = Field(ge=0)
    comparison_error: int = Field(ge=0)
    data_control_blocks: int = Field(ge=0)
    match_rate: float = Field(ge=0, le=1)
    p95_latency_delta_ms: int
    updated_at: datetime | None = None


class ExecutionEvidenceComparisonStore(Protocol):
    def append(
        self,
        record: ExecutionEvidenceComparisonRecord,
        *,
        graph: OrchestrationGraphView | None = None,
    ) -> ExecutionEvidenceComparisonRecord: ...

    def get(self, comparison_id: str) -> ExecutionEvidenceComparisonRecord | None: ...

    def get_graph(self, comparison_id: str) -> OrchestrationGraphView | None: ...

    def list_page(
        self,
        *,
        page: int,
        page_size: int,
        verdict: ComparisonVerdict | None = None,
        capability_id: str | None = None,
    ) -> ExecutionEvidenceComparisonPage: ...

    def aggregate(self) -> ExecutionEvidenceComparisonSummary: ...

    def purge_expired(self, *, limit: int = 1000) -> int: ...
