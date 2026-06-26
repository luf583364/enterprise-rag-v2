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

    buffer: list[str] = []
    buffer_len = 0
    part = 0

    def flush() -> None:
        nonlocal buffer, buffer_len, part
        if not buffer:
            return
        text = "\n".join(buffer)
        records.append(
            VectorRecord(
                id=f"{doc.file_id}:prose:{part}",
                text=text,
                metadata=build_chunk_metadata(
                    kb_id=kb_id,
                    file_id=doc.file_id,
                    file_name=doc.file_name,
                    chunk_type="prose",
                ),
            )
        )
        part += 1
        buffer = []
        buffer_len = 0

    for block in doc.blocks:
        if not block.text.strip():
            continue
        if buffer_len + len(block.text) > max_chars:
            flush()
        buffer.append(block.text)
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
                        page=table.page,
                        table_id=table.table_id,
                        row_id=row.row_id,
                    ),
                )
            )
    return records
