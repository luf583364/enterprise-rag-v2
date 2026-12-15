"""Render preprocessed tables into row-level text evidence.

This is a retrieval fallback, not schema inference. It faithfully expresses the
table title, headers, and row key/value content so tables remain searchable even
when TableFact inference falls back or waits for review.
"""

from __future__ import annotations

import re

from app.domain.ingestion.parsers.base import ParsedTable, ParsedTableRow
from app.domain.retrieval.metadata import ProductKnowledgeMetadata, build_chunk_metadata
from app.domain.tokens.embedding_budget import EmbeddingInputBudget, split_embedding_text
from app.domain.retrieval.vector_store_port import VectorRecord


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
    input_budget: EmbeddingInputBudget | None = None,
) -> list[VectorRecord]:
    if not table.rows:
        return []

    title = " / ".join(dict.fromkeys(filter(None, [table.caption, *table.title_candidates])))
    headers = " / ".join(h for h in table.headers if h)
    ctx = table.context
    records: list[VectorRecord] = []

    for row in table.rows:
        row_text = table_row_text(row)
        if not row_text:
            continue
        text_parts = [
            part
            for part in (
                f"table_title: {title}" if title else "",
                f"headers: {headers}" if headers else "",
                f"row: {row_text}",
            )
            if part
        ]
        record = VectorRecord(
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
        if input_budget is None or input_budget.fits(record.text):
            records.append(record)
            continue
        context = "\n".join(text_parts[:-1])
        context = (context + "\n" if context else "") + "row: "
        parts = _bounded_row_parts(row, context, input_budget)
        for index, text in enumerate(parts):
            records.append(
                VectorRecord(
                    id=f"{record.id}:part:{index + 1}",
                    text=text,
                    metadata={
                        **record.metadata,
                        "chunk_part": index + 1,
                        "chunk_parts": len(parts),
                    },
                )
            )

    return records


def table_row_text(row: ParsedTableRow) -> str:
    if not any(value.strip() for value in (*row.unnamed_cells.values(), *row.cells.values())):
        return ""
    return "; ".join(f"{key}={value}" for key, value in _row_cells(row).items())


def _row_cells(row: ParsedTableRow) -> dict[str, str]:
    positional = {}
    for column, value in sorted(row.unnamed_cells.items()):
        label = f"第{column}列"
        while label in row.cells:
            label += "（无表头）"
        positional[label] = value
    return positional | row.cells


def _bounded_row_parts(
    row: ParsedTableRow, context: str, budget: EmbeddingInputBudget
) -> list[str]:
    parts, cells = [], []
    for key, value in _row_cells(row).items():
        cell = f"{key}={value}"
        if cells and not budget.fits(context + "; ".join([*cells, cell])):
            parts.append(context + "; ".join(cells))
            cells = []
        if budget.fits(context + cell):
            cells.append(cell)
        else:
            if not value:
                raise ValueError("EMBEDDING_CONTEXT_TOO_LARGE: table header exceeds input budget")
            parts.extend(split_embedding_text(value, budget, context=context + f"{key}="))
    if cells:
        parts.append(context + "; ".join(cells))
    return parts
