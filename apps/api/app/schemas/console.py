"""Console (/api/admin) payload contracts — P0/P3/P4 alignment.

Contract owner: Claude. These pydantic models MIRROR the already-built
frontend types in apps/web/src/modules/console/api/types.ts — the frontend
shipped first, so its field names are the contract. JSON is camelCase (the TS
side), Python stays snake_case via the alias generator; FastAPI serializes
by alias by default, so routes just declare response_model and return these.

Any change here is a contract change: update the TS mirror + mock data +
this file + the route + the gate test together (iron law #4 — no silent
contract drift).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from app.domain.observability.badcase import BadCaseRecord
from app.domain.observability.models import QueryLogRecord


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


# --- shared -----------------------------------------------------------------

RunStatus = Literal["completed", "running", "failed"]
IndexStatus = Literal["ready", "active", "building", "failed"]
KpiTone = Literal["blue", "success", "warning", "danger", "purple"]


class EvidenceItem(CamelModel):
    id: str
    source: str
    score: float
    preview: str


class FailureSample(CamelModel):
    id: str
    query: str
    reason: str
    expected: str
    actual: str
    evidence: list[EvidenceItem] = Field(default_factory=list)


class KpiItem(CamelModel):
    """TS `RetrievalKpi` — also reused by the overview metrics row."""

    id: str
    label: str
    value: str
    delta: str
    delta_up: bool
    tone: KpiTone
    icon: str


# --- P0-3: GET /api/admin/overview -------------------------------------------


class OverviewTrendPoint(CamelModel):
    date: str
    requests: int
    p95: int
    avg: int  # mean latency_ms that day (0 on empty days)


class OverviewRouteShare(CamelModel):
    route: str  # doc|db|hybrid|clarify|chat
    label: str
    value: int  # percentage 0-100


KnowledgeBaseIndexHealthStatus = Literal[
    "ready",
    "partial_ready",
    "indexing",
    "staging_only",
    "no_vectors",
    "index_unavailable",
    "stale",
    "needs_attention",
    "empty",
]


class OverviewKbHealth(CamelModel):
    kb_id: str
    name: str
    status: KnowledgeBaseIndexHealthStatus
    file_count: int
    index_note: str
    can_query: bool = False
    reason: str = ""
    action_hint: str | None = None
    active_chunk_count: int = 0
    stored_chunk_count: int = 0
    unique_chunk_count: int = 0
    active_collection: str | None = None
    registry_collection: str | None = None
    staging_collection: str | None = None


class OverviewPayload(CamelModel):
    metrics: list[KpiItem]
    trend: list[OverviewTrendPoint]
    route_share: list[OverviewRouteShare]
    # QueryLogRecord/BadCaseRecord are snake_case on the wire today (the
    # traces/bad-cases pages already consume them raw) — keep them as-is.
    anomalies: list[QueryLogRecord]
    pending_bad_cases: list[BadCaseRecord] = Field(alias="pendingBadCases")
    kb_health: list[OverviewKbHealth]


# --- Live knowledge-base runtime snapshot -----------------------------------

KnowledgeBaseRuntimeHealth = KnowledgeBaseIndexHealthStatus
KnowledgeBaseDocumentState = Literal[
    "active",
    "staged_only",
    "multi_collection",
    "missing",
    "processing",
    "failed",
    "index_unavailable",
]


class KnowledgeBaseCollectionStat(CamelModel):
    collection: str
    chunk_count: int
    roles: list[str] = Field(default_factory=list)


class KnowledgeBaseRuntimeDocument(CamelModel):
    job_id: str
    file_id: str
    filename: str
    content_type: str
    content_hash: str | None = None
    status: str
    stage: str | None = None
    progress: int
    enabled: bool
    error: str | None = None
    created_at: str
    updated_at: str
    active_chunk_count: int
    stored_chunk_count: int
    unique_chunk_count: int
    collection_stats: list[KnowledgeBaseCollectionStat] = Field(default_factory=list)
    data_state: KnowledgeBaseDocumentState
    retrievable: bool


class KnowledgeBaseRuntimeIndex(CamelModel):
    index_id: str
    version: int
    collection: str
    status: str
    chunk_count: int
    embedding_fingerprint: str
    created_at: str
    activated_at: str | None = None


class KnowledgeBaseRuntimeItem(CamelModel):
    kb_id: str
    name: str
    owner_actor_id: str | None = None
    owner_display_name: str | None = None
    registry_collection: str
    active_collection: str
    staging_collection: str
    health: KnowledgeBaseRuntimeHealth
    health_note: str
    file_count: int
    ready_file_count: int
    processing_file_count: int
    attention_file_count: int
    active_chunk_count: int
    stored_chunk_count: int
    unique_chunk_count: int
    created_at: str | None = None
    updated_at: str | None = None
    documents: list[KnowledgeBaseRuntimeDocument] = Field(default_factory=list)
    indexes: list[KnowledgeBaseRuntimeIndex] = Field(default_factory=list)


class KnowledgeBaseRuntimeKpis(CamelModel):
    total_knowledge_bases: int
    healthy_knowledge_bases: int
    indexing_knowledge_bases: int
    attention_documents: int


class KnowledgeBaseRuntimeSnapshot(CamelModel):
    generated_at: str
    source: Literal["runtime_state"] = "runtime_state"
    persistence_backend: str
    embedding_model: str
    embedding_fingerprint: str
    kpis: KnowledgeBaseRuntimeKpis
    knowledge_bases: list[KnowledgeBaseRuntimeItem] = Field(default_factory=list)


# --- P3-1: model experiments --------------------------------------------------


class NamedOption(CamelModel):
    id: str
    name: str
    summary: str


class IndexOption(NamedOption):
    status: IndexStatus


class DatasetOption(CamelModel):
    id: str
    name: str
    size: int
    summary: str


class ModelExperimentOptions(CamelModel):
    datasets: list[DatasetOption]
    indexes: list[IndexOption]
    baselines: list[NamedOption]


class ExperimentCandidate(CamelModel):
    id: str
    name: str
    summary: str
    status: RunStatus
    route_acc: float
    recall5: float
    recall10: float
    mrr: float
    ndcg: float
    citation: float
    unsupported: float
    p95: float


class ExperimentRun(CamelModel):
    id: str
    name: str
    dataset_id: str
    dataset: str
    baseline_id: str
    index_id: str
    status: RunStatus
    created_at: str
    summary: str
    candidates: list[ExperimentCandidate]
    failures: list[FailureSample]


class TrendPoint(CamelModel):
    date: str
    route_acc: float
    recall5: float
    p95: float
    unsupported: float


class ModelExperimentsPayload(CamelModel):
    options: ModelExperimentOptions
    experiments: list[ExperimentRun]
    trend: list[TrendPoint]


class ModelExperimentRunRequest(CamelModel):
    dataset_id: str
    index_id: str
    baseline_id: str
    router_mode: str
    top_k: int
    reranker: str
    generator_model: str


# --- P3-2: retrieval analysis -------------------------------------------------


class RetrievalFilters(CamelModel):
    dataset_id: str
    kb_id: str
    index_id: str
    strategy: str
    reranker: str
    model: str
    time_range: str
    cluster_id: str


class RetrievalConfigResult(CamelModel):
    id: str
    name: str
    description: str
    recall5: float
    recall10: float
    mrr: float
    ndcg: float
    citation: float
    unsupported: float
    p95: float


class QueryCluster(CamelModel):
    id: str
    name: str
    total: int
    fail_rate: float
    top_reason: str


class FunnelStep(CamelModel):
    name: str
    count: int
    loss_rate: float


class RetrievalAnalysisPayload(CamelModel):
    filters: RetrievalFilters
    kpis: list[KpiItem]
    config_results: list[RetrievalConfigResult]
    top_configs: list[RetrievalConfigResult]
    clusters: list[QueryCluster]
    funnel: list[FunnelStep]
    failures: list[FailureSample]


# --- P3-3: releases / datasets (frontend pages are placeholders — these
# minimal contracts are the starting point, extend with the page build) -------


class ReleaseInfo(CamelModel):
    release_id: str
    created_at: str
    manifest_hash: str
    active: bool
    notes: str = ""


class DatasetInfo(CamelModel):
    dataset_id: str
    name: str
    kind: Literal["frozen_eval", "train"]
    size: int
    created_at: str
    summary: str = ""


# --- P4: governance read models ----------------------------------------------


class QueryCatalogEntry(CamelModel):
    query_id: str
    query_type: str
    description: str = ""
    required_slots: list[str] = Field(default_factory=list)
    allowed_roles: list[str] = Field(default_factory=list)
    datasource: str = ""


class PolicyRoleSummary(CamelModel):
    role: str
    label: str
    user_count: int = 0
    active_user_count: int = 0
    allowed_query_count: int = 0
    restricted_field_count: int = 0
    is_builtin: bool = True


class RowFilterPolicy(CamelModel):
    query_id: str
    query_type: str = ""
    datasource: str = ""
    column: str
    expression: str


class FieldPolicy(CamelModel):
    query_id: str
    datasource: str = ""
    field: str
    kind: str  # masked | role_restricted
    roles: list[str] = Field(default_factory=list)


class PolicyOverview(CamelModel):
    role_count: int = 0
    policy_count: int = 0
    protected_datasource_count: int = 0
    denied_recent_count: int = 0
    denied_window_days: int = 7


class PoliciesPayload(CamelModel):
    overview: PolicyOverview
    roles: list[PolicyRoleSummary] = Field(default_factory=list)
    row_filters: list[RowFilterPolicy] = Field(default_factory=list)
    field_policies: list[FieldPolicy] = Field(default_factory=list)
    datasources: list["DatasourceInfo"] = Field(default_factory=list)


class DatasourceInfo(CamelModel):
    name: str
    dialect: str  # mysql|oracle
    host_masked: str
    status: Literal["configured", "unreachable", "disabled"]


class ExportRequest(CamelModel):
    kind: Literal["badcases", "queries", "audit"]
    fmt: Literal["jsonl", "csv"] = "jsonl"
    limit: int = 1000
