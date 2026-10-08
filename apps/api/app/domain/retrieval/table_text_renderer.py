"""Render preprocessed tables into row-level text evidence.

This is a retrieval fallback, not schema inference. It faithfully expresses the
table title, headers, and row key/value content so tables remain searchable even
when TableFact inference falls back or waits for review.
"""

from __future__ import annotations

import re

from app.domain.ingestion.parsers.base import ParsedTable
from app.domain.retrieval.metadata import ProductKnowledgeMetadata, build_chunk_metadata
from app.infrastructure.vector.base import VectorRecord


def has_repeated_caption_headers(text: str) -> bool:
    """Detect the old renderer's full-width caption used as every column name.

    This identifies a structural defect, never assigns business meanings to
    columns. The original text remains authoritative and is not rewritten.
    """
    header_lines = [line[9:] for line in text.splitlines() if line.startswith("headers: ")]
    if len(header_lines) != 1:
        return False
    headers = header_lines[0].split(" / ")
    return len(headers) > 1 and len({re.sub(r"#\d+$", "", h) for h in headers}) == 1


def render_table_text_records(
    table: ParsedTable,
    *,
    kb_id: str,
    file_id: str,
    file_name: str,
    knowledge_metadata: ProductKnowledgeMetadata | dict | None = None,
) -> list[VectorRecord]:
    if not table.rows:
        return []

    title = " / ".join(table.title_candidates)
    headers = " / ".join(h for h in table.headers if h)
    ctx = table.context
    records: list[VectorRecord] = []

    for row in table.rows:
        row_text = "; ".join(f"{key}={value}" for key, value in row.cells.items())
        text_parts = [
            part
            for part in (
                f"table_title: {title}" if title else "",
                f"headers: {headers}" if headers else "",
                f"row: {row_text}",
            )
            if part
        ]
        records.append(
            VectorRecord(
                id=f"{file_id}:{table.table_id}:table_text:{row.row_id}",
                text="\n".join(text_parts),
                metadata=build_chunk_metadata(
                    kb_id=kb_id,
                    file_id=file_id,
                    file_name=file_name,
                    chunk_type="table_text",
                    source_type=ctx.source_type if ctx else None,
                    page=row.page if row.page is not None else table.page,
                    sheet_name=ctx.sheet_name if ctx else None,
                    table_id=table.table_id,
                    row_id=row.row_id,
                    source_span=row.source_span,
                    knowledge_metadata=knowledge_metadata,
                ),
            )
        )

    return records
