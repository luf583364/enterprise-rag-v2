"""Deterministic document chunker (P2 dispatch item 4).

Prose blocks are packed into ~`max_chars` chunks on block boundaries; each table
row becomes its own `table_row` chunk so structured retrieval and citation stay
row-level (TF06). Output is a `VectorRecord` list ready to upsert. No business
semantics here — purely structural — so the chunk boundaries are reproducible
across rebuilds."""

from __future__ import annotations

from app.domain.ingestion.parsers.base import ParsedDocument
from app.domain.retrieval.metadata import build_chunk_metadata
from app.infrastructure.vector.base import VectorRecord

DEFAULT_MAX_CHARS = 600


def chunk_document(
    doc: ParsedDocument, kb_id: str, *, max_chars: int = DEFAULT_MAX_CHARS
) -> list[VectorRecord]:
    records: list[VectorRecord] = []

    buffer: list[tuple[str, object]] = []
    buffer_len = 0
    part = 0

    def flush() -> None:
        nonlocal buffer, buffer_len, part
        if not buffer:
            return
        text = "\n".join(text for text, _block in buffer)
        first_block = buffer[0][1]
        records.append(
            VectorRecord(
                id=f"{doc.file_id}:prose:{part}",
                text=text,
                metadata=build_chunk_metadata(
                    kb_id=kb_id,
                    file_id=doc.file_id,
                    file_name=doc.file_name,
                    chunk_type="prose",
                    source_type=_source_type(doc.content_type, doc.file_name),
                    page=getattr(first_block, "page", None),
                    block_id=getattr(first_block, "block_id", None),
                    source_span=getattr(first_block, "source_span", None),
                ),
            )
        )
        part += 1
        buffer = []
        buffer_len = 0

    for block in doc.blocks:
        if not block.text.strip():
            continue
        if _crosses_page_boundary(buffer, block) or buffer_len + len(block.text) > max_chars:
            flush()
        buffer.append((block.text, block))
        buffer_len += len(block.text)
    flush()

    for table in doc.tables:
        for row in table.rows:
            row_text = "; ".join(f"{k}={v}" for k, v in row.cells.items())
            records.append(
                VectorRecord(
                    id=f"{doc.file_id}:{table.table_id}:{row.row_id}",
                    text=row_text,
                    metadata=build_chunk_metadata(
                        kb_id=kb_id,
                        file_id=doc.file_id,
                        file_name=doc.file_name,
                        chunk_type="table_row",
                        source_type=table.context.source_type if table.context else None,
                        page=table.page,
                        sheet_name=table.context.sheet_name if table.context else None,
                        table_id=table.table_id,
                        row_id=row.row_id,
                        source_span=row.source_span,
                    ),
                )
            )
    return records


def _source_type(content_type: str, file_name: str):
    lowered_type = content_type.lower()
    lowered_name = file_name.lower()
    if lowered_name.endswith(".pdf") or lowered_type == "application/pdf":
        return "pdf"
    if lowered_name.endswith(".xlsx") or "spreadsheet" in lowered_type:
        return "xlsx"
    if lowered_name.endswith(".docx") or "wordprocessingml" in lowered_type:
        return "docx"
    return None


def _crosses_page_boundary(buffer: list[tuple[str, object]], block) -> bool:
    if not buffer:
        return False
    current_page = getattr(block, "page", None)
    if current_page is None:
        return False
    buffered_page = getattr(buffer[0][1], "page", None)
    return buffered_page is not None and buffered_page != current_page
