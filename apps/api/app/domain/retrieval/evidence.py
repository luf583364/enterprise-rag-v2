"""Evidence DTOs (P3) — the single provenance carrier from retrieval to answer.

An `EvidenceItem` holds the retrieved text plus exactly the fields a citation
needs (file/page/sheet/table/row/source_span). The API layer maps it to the
wire `CitationItem` (iron law #9: one citation source of truth, no second
mapping). `EvidencePack` is what the planner returns and the answer layer
consumes — answers are grounded in `items`, never beyond them.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1

EvidenceSource = Literal["table_fact", "chunk"]


class ResourceRetrievalTraceV1(BaseModel):
    """Internal per-resource performance trace; never projected to Delivery."""

    kb_id: str
    candidate_count: int = Field(default=0, ge=0)
    dense_latency_ms: int = Field(default=0, ge=0)
    lexical_latency_ms: int = Field(default=0, ge=0)
    hybrid_latency_ms: int = Field(default=0, ge=0)
    total_latency_ms: int = Field(default=0, ge=0)


class EvidenceItem(BaseModel):
    text: str
    score: float = 0.0
    retrieval_score: float | None = None
    source_type: EvidenceSource
    kb_id: str
    file_id: str
    file_name: str | None = None
    page: int | None = None
    sheet_name: str | None = None
    table_id: str | None = None
    row_id: str | None = None
    source_span: str | None = None
    index_version: str | None = None
    knowledge_base_lineage: KnowledgeBaseEvidenceLineageV1 | None = None

    @model_validator(mode="after")
    def _lineage_matches_public_identity(self) -> "EvidenceItem":
        lineage = self.knowledge_base_lineage
        if lineage is None:
            return self
        if lineage.kb_id != self.kb_id:
            raise ValueError("knowledge base lineage KB mismatch")
        if lineage.document_id != self.file_id:
            raise ValueError("knowledge base lineage document mismatch")
        if lineage.source_kind != self.source_type:
            raise ValueError("knowledge base lineage source kind mismatch")
        if self.index_version is not None and (
            self.index_version != lineage.document_index_version_id
        ):
            raise ValueError("knowledge base lineage index mismatch")
        return self


class EvidencePack(BaseModel):
    query: str
    # The immutable active index id used for this retrieval. Legacy shared
    # collections have no trustworthy version and must keep this unset.
    index_version: str | None = None
    items: list[EvidenceItem] = Field(default_factory=list)
    table_fact_hits: int = 0
    vector_hits: int = 0
    reranked: bool = False
    detected_company: str | None = None
    candidate_k: int = 0
    retrieved_count: int = 0
    rerank_top_n: int = 0
    rerank_input_count: int = 0
    rerank_output_count: int = 0
    context_default_top_n: int = 0
    context_selected_count: int = 0
    context_dropped_count: int = 0
    context_tokens: int = 0
    context_selection_mode: str = ""
    candidate_source_count: int = 0
    selected_source_count: int = 0
    max_chunks_per_source: int = 0
    embedding_fingerprint: str = ""
    embedding_call_count: int = Field(default=0, ge=0, le=1)
    embedding_latency_ms: int = Field(default=0, ge=0)
    dense_latency_ms: int = Field(default=0, ge=0)
    lexical_latency_ms: int = Field(default=0, ge=0)
    hybrid_latency_ms: int = Field(default=0, ge=0)
    rerank_strategy: Literal["none", "per_resource", "global"] = "none"
    rerank_invocation_count: int = Field(default=0, ge=0)
    rerank_queue_wait_ms: int = Field(default=0, ge=0)
    rerank_inference_ms: int = Field(default=0, ge=0)
    rrf_latency_ms: int = Field(default=0, ge=0)
    dedup_latency_ms: int = Field(default=0, ge=0)
    coverage_latency_ms: int = Field(default=0, ge=0)
    retrieval_total_latency_ms: int = Field(default=0, ge=0)
    resource_traces: list[ResourceRetrievalTraceV1] = Field(
        default_factory=list,
        exclude=True,
    )
    searched_resource_ids: list[str] = Field(default_factory=list)
    hit_resource_ids: list[str] = Field(default_factory=list)
    failed_resource_ids: list[str] = Field(default_factory=list)
    # Internal execution metadata. Public delivery exposes only a generic
    # limitation and a count; it never needs failed KB names or backend data.
    partial_result: bool = False
    unavailable_source_count: int = Field(default=0, ge=0, le=10)

    @model_validator(mode="after")
    def _partial_result_metadata_is_consistent(self) -> "EvidencePack":
        if self.partial_result != (self.unavailable_source_count > 0):
            raise ValueError("partial result metadata is inconsistent")
        return self
