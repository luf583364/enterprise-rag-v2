"""Chunk metadata builder + version (P2 dispatch item 4).

`CHUNK_METADATA_SCHEMA_VERSION` is bumped whenever the metadata shape changes,
so a rebuild can detect and replace stale-schema chunks instead of silently
mixing versions. The version value itself is pending human confirmation
(dispatch item 1). `chunk_type` lets retrieval filter table vs. prose before
similarity (C-row layering)."""

from __future__ import annotations

from typing import Any, Literal

from app.domain.ingestion.parsers.base import SourceType

CHUNK_METADATA_SCHEMA_VERSION = 2

ChunkType = Literal["prose", "table_row", "table_text"]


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
) -> dict[str, Any]:
    return {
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
