"""Chunk metadata builder + version (P2 dispatch item 4).

`CHUNK_METADATA_SCHEMA_VERSION` is bumped whenever the metadata shape changes,
so a rebuild can detect and replace stale-schema chunks instead of silently
mixing versions. The version value itself is pending human confirmation
(dispatch item 1). `chunk_type` lets retrieval filter table vs. prose before
similarity (C-row layering)."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal, Mapping

from pydantic import BaseModel, Field, model_validator

from app.domain.ingestion.parsers.base import SourceType

CHUNK_METADATA_SCHEMA_VERSION = 3

ChunkType = Literal["prose", "table_row", "table_text"]


class ProductKnowledgeMetadata(BaseModel):
    product_master_id: str = Field(min_length=1, max_length=128)
    document_type: str = Field(min_length=1, max_length=128)
    event_date: date | None = None
    effective_date: date | None = None
    document_version: str = Field(min_length=1, max_length=64)
    source_department: str = Field(min_length=1, max_length=128)
    document_validity_status: Literal["active", "superseded", "withdrawn"] = "active"
    confidentiality_level: Literal["public", "internal", "confidential", "restricted"]

    @model_validator(mode="after")
    def _require_business_date(self) -> ProductKnowledgeMetadata:
        if self.event_date is None and self.effective_date is None:
            raise ValueError("product knowledge requires event_date or effective_date")
        return self


def build_chunk_metadata(
    *,
    kb_id: str,
    file_id: str,
    file_name: str,
    chunk_type: ChunkType,
    source_type: SourceType | None = None,
    page: int | None = None,
    sheet_name: str | None = None,
    block_id: str | None = None,
    table_id: str | None = None,
    row_id: str | None = None,
    source_span: str | None = None,
    knowledge_metadata: ProductKnowledgeMetadata | Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    metadata = {
        "kb_id": kb_id,
        "file_id": file_id,
        "file_name": file_name,
        "chunk_type": chunk_type,
        "source_type": source_type,
        "page": page,
        "sheet_name": sheet_name,
        "block_id": block_id,
        "table_id": table_id,
        "row_id": row_id,
        "source_span": source_span,
        "schema_version": CHUNK_METADATA_SCHEMA_VERSION,
    }
    if knowledge_metadata is not None:
        product_metadata = (
            knowledge_metadata
            if isinstance(knowledge_metadata, ProductKnowledgeMetadata)
            else ProductKnowledgeMetadata.model_validate(knowledge_metadata)
        )
        metadata.update(product_metadata.model_dump(mode="json"))
    return metadata
