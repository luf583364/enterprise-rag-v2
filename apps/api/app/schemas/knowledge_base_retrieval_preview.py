"""HTTP contract for a single published knowledge-base retrieval preview."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.events import CitationItem


class RetrievalPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    expected_release_id: str = Field(min_length=1, max_length=256)
    comparison_ref: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class RetrievalPreviewComparison(BaseModel):
    ref: str
    service_host: str


class RetrievalPreviewIndex(BaseModel):
    schema_version: Literal["knowledge-retrieval-preview-index.v1"] = (
        "knowledge-retrieval-preview-index.v1"
    )
    release_id: str
    index_version: int
    embedding_model: str | None
    comparison: RetrievalPreviewComparison | None = None


class RetrievalPreviewHit(CitationItem):
    focus_text: str | None = None


class RetrievalPreviewResult(BaseModel):
    schema_version: Literal["knowledge-retrieval-preview-result.v1"] = (
        "knowledge-retrieval-preview-result.v1"
    )
    request_id: str
    index: RetrievalPreviewIndex
    method: Literal["local_lexical"] = "local_lexical"
    hits: list[RetrievalPreviewHit]


class ComparedPreviewHit(RetrievalPreviewHit):
    lexical_rank: int | None
    vector_rank: int | None
    lexical_score: float | None
    vector_score: float | None


class RetrievalPreviewHybridResult(BaseModel):
    schema_version: Literal["knowledge-retrieval-preview-result.v2"] = (
        "knowledge-retrieval-preview-result.v2"
    )
    request_id: str
    index: RetrievalPreviewIndex
    method: Literal["hybrid"] = "hybrid"
    hits: list[ComparedPreviewHit]
    lexical_hits: list[RetrievalPreviewHit]
    rerank_status: Literal["unavailable", "applied", "failed"] = "unavailable"
