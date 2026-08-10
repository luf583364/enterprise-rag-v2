"""Evidence DTOs (P3) — the single provenance carrier from retrieval to answer.

An `EvidenceItem` holds the retrieved text plus exactly the fields a citation
needs (file/page/sheet/table/row/source_span). The API layer maps it to the
wire `CitationItem` (iron law #9: one citation source of truth, no second
mapping). `EvidencePack` is what the planner returns and the answer layer
consumes — answers are grounded in `items`, never beyond them.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

EvidenceSource = Literal["table_fact", "chunk"]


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
    searched_resource_ids: list[str] = Field(default_factory=list)
    hit_resource_ids: list[str] = Field(default_factory=list)
    failed_resource_ids: list[str] = Field(default_factory=list)
