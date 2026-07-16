"""Deterministic document chunker (P2 dispatch item 4).

Prose blocks are packed into ~`max_chars` chunks on block boundaries; each table
row becomes its own `table_row` chunk so structured retrieval and citation stay
row-level (TF06). Output is a `VectorRecord` list ready to upsert. No business
semantics here — purely structural — so the chunk boundaries are reproducible
across rebuilds."""

from __future__ import annotations

from app.domain.ingestion.parsers.base import ParsedDocument
from app.domain.retrieval.metadata import ProductKnowledgeMetadata, build_chunk_metadata
from app.infrastructure.vector.base import VectorRecord

DEFAULT_MAX_CHARS = 600
# Embedding-3 accepts at most 3,072 tokens per input. Character count is not a
# token count, but 2,000 characters is a conservative provider-agnostic guard
# for Chinese table cells (where a character can approach a token). Prose is
# already chunked at 600 chars; this additionally protects table-to-text rows.
MAX_EMBEDDING_RECORD_CHARS = 2_000


def chunk_document(
    doc: ParsedDocument,
    kb_id: str,
    *,
    max_chars: int = DEFAULT_MAX_CHARS,
    knowledge_metadata: ProductKnowledgeMetadata | dict | None = None,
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
                    knowledge_metadata=knowledge_metadata,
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
                        knowledge_metadata=knowledge_metadata,
                    ),
                )
            )
    return records


def split_records_for_embedding(
    records: list[VectorRecord], *, max_chars: int = MAX_EMBEDDING_RECORD_CHARS
) -> list[VectorRecord]:
    """Split oversized evidence without losing its source provenance.

    Table-text records are assembled after prose chunking and can contain a
    very large spreadsheet/DOCX cell. They must be split before embedding so a
    single valid source row cannot exceed a cloud provider's input limit.
    """
    if max_chars < 1:
        raise ValueError("max_chars must be positive")

    split_records: list[VectorRecord] = []
    for record in records:
        parts = _split_text(record.text, max_chars)
        if len(parts) == 1:
            split_records.append(record)
            continue
        for index, text in enumerate(parts):
            metadata = dict(record.metadata)
            metadata["chunk_part"] = index + 1
            metadata["chunk_parts"] = len(parts)
            split_records.append(
                VectorRecord(
                    id=f"{record.id}:part:{index + 1}",
                    text=text,
                    metadata=metadata,
                )
            )
    return split_records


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


def _split_text(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]

    parts: list[str] = []
    remaining = text
    separators = "\n;；。！？，, "
    while len(remaining) > max_chars:
        boundary = max_chars
        nearby_break = max(
            remaining.rfind(separator, max_chars // 2, max_chars) for separator in separators
        )
        if nearby_break >= max_chars // 2:
            boundary = nearby_break + 1
        parts.append(remaining[:boundary])
        remaining = remaining[boundary:]
    parts.append(remaining)
    return parts
