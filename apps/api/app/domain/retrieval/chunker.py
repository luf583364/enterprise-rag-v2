"""Deterministic document chunker (P2 dispatch item 4).

Prose blocks are packed into ~`max_chars` chunks on block boundaries; each table
row becomes its own `table_row` chunk so structured retrieval and citation stay
row-level (TF06). Output is a `VectorRecord` list ready to upsert. No business
semantics here — purely structural — so the chunk boundaries are reproducible
across rebuilds."""

from __future__ import annotations

from dataclasses import dataclass
import re

from app.domain.ingestion.parsers.base import ParsedBlock, ParsedDocument
from app.domain.retrieval.metadata import ProductKnowledgeMetadata, build_chunk_metadata
from app.domain.retrieval.quality import PROSE_MIN_CHARS
from app.domain.retrieval.table_text_renderer import table_row_text
from app.domain.tokens.embedding_budget import EmbeddingInputBudget, split_embedding_text
from app.domain.retrieval.vector_store_port import VectorRecord

DEFAULT_MAX_CHARS = 600
# Compatibility limit for callers without a model-bound input budget.
MAX_EMBEDDING_RECORD_CHARS = 2_000
_SENTENCE_END = re.compile(r"[。！？!?]|(?<!\d)\.(?=\s|$)")


def chunk_document(
    doc: ParsedDocument,
    kb_id: str,
    *,
    max_chars: int = DEFAULT_MAX_CHARS,
    structure_aware: bool = False,
    overlap_chars: int = 0,
    knowledge_metadata: ProductKnowledgeMetadata | dict | None = None,
) -> list[VectorRecord]:
    if max_chars < 80:
        raise ValueError("max_chars must be at least 80")
    if overlap_chars < 0 or overlap_chars >= max_chars:
        raise ValueError("overlap_chars must be non-negative and smaller than max_chars")
    if structure_aware:
        return _chunk_structural_blocks(
            doc,
            kb_id,
            max_chars=max_chars,
            overlap_chars=overlap_chars,
            knowledge_metadata=knowledge_metadata,
        ) + _chunk_table_rows(doc, kb_id, knowledge_metadata)

    return (
        _chunk_legacy_blocks(doc, kb_id, max_chars, knowledge_metadata)
        + _chunk_pdf_continuations(doc, kb_id, max_chars, knowledge_metadata)
        + _chunk_table_rows(doc, kb_id, knowledge_metadata)
    )


def _chunk_legacy_blocks(
    doc: ParsedDocument,
    kb_id: str,
    max_chars: int,
    knowledge_metadata: ProductKnowledgeMetadata | dict | None,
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
        if _crosses_page_boundary(buffer, block):
            flush()
        pieces = _split_text(block.text, max_chars, prefer_sentences=True)
        # Do not turn a valid block's final sentence into a tiny, filtered-out tail.
        if len(pieces) > 1 and len(pieces[-1]) < PROSE_MIN_CHARS:
            tail = pieces.pop()
            previous = pieces.pop()
            boundary = max(
                (
                    match.end()
                    for match in _SENTENCE_END.finditer(previous)
                    if PROSE_MIN_CHARS <= match.end() <= len(previous) + len(tail) - PROSE_MIN_CHARS
                ),
                default=len(previous) + len(tail) - PROSE_MIN_CHARS,
            )
            pieces.extend((previous[:boundary], previous[boundary:] + tail))
        for text in pieces:
            separator_chars = 1 if buffer else 0
            if buffer_len + separator_chars + len(text) > max_chars:
                flush()
                separator_chars = 0
            buffer.append((text, block))
            buffer_len += separator_chars + len(text)
    flush()

    return records


def _chunk_pdf_continuations(
    doc: ParsedDocument,
    kb_id: str,
    max_chars: int,
    knowledge_metadata: ProductKnowledgeMetadata | dict | None,
) -> list[VectorRecord]:
    records = []
    for previous, following in zip(doc.blocks, doc.blocks[1:]):
        sentence = previous.page_continuation
        if not sentence or len(sentence) > max_chars or previous.page is None:
            continue
        if following.page != previous.page + 1 or following.kind != "paragraph":
            continue
        records.append(
            VectorRecord(
                id=f"{doc.file_id}:continuation:{previous.page}-{following.page}",
                text=sentence,
                metadata=build_chunk_metadata(
                    kb_id=kb_id,
                    file_id=doc.file_id,
                    file_name=doc.file_name,
                    chunk_type="prose",
                    source_type="pdf",
                    block_id=_block_range(previous, following),
                    source_span=f"pages:{previous.page}-{following.page}",
                    knowledge_metadata=knowledge_metadata,
                ),
            )
        )
    return records


def _chunk_table_rows(
    doc: ParsedDocument,
    kb_id: str,
    knowledge_metadata: ProductKnowledgeMetadata | dict | None,
) -> list[VectorRecord]:
    records: list[VectorRecord] = []
    for table in doc.tables:
        for row in table.rows:
            row_text = table_row_text(row)
            if not row_text:
                continue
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
                        page=row.page if row.page is not None else table.page,
                        sheet_name=table.context.sheet_name if table.context else None,
                        table_id=table.table_id,
                        row_id=row.row_id,
                        source_span=row.source_span,
                        knowledge_metadata=knowledge_metadata,
                    ),
                )
            )
    return records


@dataclass(frozen=True)
class _StructuralPiece:
    text: str
    block: ParsedBlock


def _chunk_structural_blocks(
    doc: ParsedDocument,
    kb_id: str,
    *,
    max_chars: int,
    overlap_chars: int,
    knowledge_metadata: ProductKnowledgeMetadata | dict | None,
) -> list[VectorRecord]:
    """Pack normalized structural units without crossing heading scopes.

    Headings are repeated as context on every child chunk. Fenced code and
    Markdown tables remain atomic when they fit; oversized instances are split
    by lines/rows instead of being cut at arbitrary character offsets.
    """

    records: list[VectorRecord] = []
    source_type = _source_type(doc.content_type, doc.file_name)
    buffer: list[_StructuralPiece] = []
    active_path: tuple[str, ...] = ()
    part = 0
    previous_tail = ""
    previous_tail_block: ParsedBlock | None = None

    def flush() -> None:
        nonlocal buffer, part, previous_tail, previous_tail_block
        if not buffer:
            return
        prefix = _heading_prefix(active_path, max_chars)
        body_pieces = buffer
        if (
            active_path
            and prefix.endswith(buffer[0].text.strip())
            and active_path[-1] == buffer[0].text.strip()
        ):
            body_pieces = buffer[1:]
        body = "\n\n".join(piece.text.strip() for piece in body_pieces if piece.text.strip())
        text = "\n\n".join(filter(None, (prefix, body)))
        first_block = buffer[0].block
        last_block = buffer[-1].block
        records.append(
            VectorRecord(
                id=f"{doc.file_id}:prose:{part}",
                text=text,
                metadata=build_chunk_metadata(
                    kb_id=kb_id,
                    file_id=doc.file_id,
                    file_name=doc.file_name,
                    chunk_type="prose",
                    source_type=source_type,
                    page=first_block.page,
                    block_id=first_block.block_id
                    if source_type == "docx"
                    else _block_range(first_block, last_block),
                    source_span=_line_span(first_block, last_block),
                    knowledge_metadata=knowledge_metadata,
                ),
            )
        )
        part += 1
        previous_tail = _overlap_tail(buffer, overlap_chars)
        previous_tail_block = last_block if previous_tail else None
        buffer = []

    for block in doc.blocks:
        if not block.text.strip():
            continue
        path = tuple(block.heading_path)
        prefix = _heading_prefix(path, max_chars)
        body_budget = max(40, max_chars - len(prefix) - (2 if prefix else 0))
        pieces = [
            _StructuralPiece(text=text, block=block)
            for text in _split_structural_text(block, body_budget)
            if text.strip()
        ]
        for piece in pieces:
            if buffer and path != active_path:
                flush()
                previous_tail = ""
                previous_tail_block = None
            if not buffer:
                active_path = path
                if previous_tail and previous_tail_block is not None:
                    buffer.append(_StructuralPiece(text=previous_tail, block=previous_tail_block))
            if _buffer_body_length(buffer, piece) > body_budget:
                flush()
                active_path = path
                if previous_tail and previous_tail_block is not None:
                    overlap_piece = _StructuralPiece(text=previous_tail, block=previous_tail_block)
                    if _buffer_body_length([overlap_piece], piece) <= body_budget:
                        buffer.append(overlap_piece)
            buffer.append(piece)
    flush()
    return records


def _split_structural_text(block: ParsedBlock, max_chars: int) -> list[str]:
    if len(block.text) <= max_chars:
        return [block.text]
    if block.kind == "markdown_table":
        return _split_markdown_table(block.text, max_chars)
    if block.kind == "markdown_code":
        return _split_fenced_code(block.text, max_chars)
    return [
        part.strip()
        for part in _split_text(block.text, max_chars, prefer_sentences=True)
        if part.strip()
    ]


def _split_markdown_table(text: str, max_chars: int) -> list[str]:
    lines = text.splitlines()
    if len(lines) < 3 or "|" not in lines[0]:
        return [part.strip() for part in _split_text(text, max_chars) if part.strip()]
    header = lines[:2]
    header_text = "\n".join(header)
    if len(header_text) >= max_chars:
        return [part.strip() for part in _split_text(text, max_chars) if part.strip()]
    parts: list[str] = []
    rows: list[str] = []
    for row in lines[2:]:
        candidate = "\n".join([*header, *rows, row])
        if rows and len(candidate) > max_chars:
            parts.append("\n".join([*header, *rows]))
            rows = []
        if len("\n".join([*header, row])) > max_chars:
            row_budget = max_chars - len(header_text) - 1
            parts.extend(
                f"{header_text}\n{segment.strip()}"
                for segment in _split_text(row, row_budget)
                if segment.strip()
            )
        else:
            rows.append(row)
    if rows:
        parts.append("\n".join([*header, *rows]))
    return [part.strip() for part in parts if part.strip()]


def _split_fenced_code(text: str, max_chars: int) -> list[str]:
    lines = text.splitlines()
    if len(lines) < 2 or not lines[0].lstrip().startswith(("```", "~~~")):
        return [part.strip() for part in _split_text(text, max_chars) if part.strip()]
    opening = lines[0]
    marker = opening.lstrip()[0] * 3
    closing = lines[-1] if lines[-1].lstrip().startswith(marker) else marker
    content = lines[1:-1] if lines[-1].lstrip().startswith(marker) else lines[1:]
    budget = max(20, max_chars - len(opening) - len(closing) - 2)
    parts: list[str] = []
    current: list[str] = []
    for line in content:
        candidate = "\n".join([*current, line])
        if current and len(candidate) > budget:
            parts.append("\n".join([opening, *current, closing]))
            current = []
        if len(line) > budget:
            for segment in _split_text(line, budget):
                parts.append("\n".join([opening, segment, closing]))
        else:
            current.append(line)
    if current:
        parts.append("\n".join([opening, *current, closing]))
    return parts


def _heading_prefix(path: tuple[str, ...], max_chars: int) -> str:
    if not path:
        return ""
    return "章节：" + " > ".join(path)


def _buffer_body_length(buffer: list[_StructuralPiece], next_piece: _StructuralPiece) -> int:
    return (
        sum(len(piece.text.strip()) for piece in buffer)
        + len(next_piece.text.strip())
        + 2 * len(buffer)
    )


def _overlap_tail(buffer: list[_StructuralPiece], overlap_chars: int) -> str:
    if overlap_chars <= 0 or not buffer:
        return ""
    if buffer[-1].block.kind in {"markdown_code", "markdown_table", "front_matter"}:
        return ""
    text = buffer[-1].text.strip()
    if len(text) <= overlap_chars:
        return text
    tail = text[-overlap_chars:]
    for separator in ("\n", "。", "！", "？", ";", "；", ".", " "):
        boundary = tail.find(separator)
        if 0 <= boundary < len(tail) - 1:
            return tail[boundary + 1 :].strip()
    return tail


def _block_range(first: ParsedBlock, last: ParsedBlock) -> str:
    if first.block_id == last.block_id:
        return first.block_id
    return f"{first.block_id}..{last.block_id}"


def _line_span(first: ParsedBlock, last: ParsedBlock) -> str | None:
    if first.line_start is not None and last.line_end is not None:
        return f"lines:{first.line_start}-{last.line_end}"
    if first.source_span == first.block_id and last.source_span == last.block_id:
        return _block_range(first, last)
    return first.source_span


def split_records_for_embedding(
    records: list[VectorRecord],
    *,
    max_chars: int = MAX_EMBEDDING_RECORD_CHARS,
    input_budget: EmbeddingInputBudget | None = None,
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
        parts = (
            _split_embedding_record(record, input_budget)
            if input_budget is not None
            else _split_text(record.text, max_chars)
        )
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


def _split_embedding_record(record: VectorRecord, budget: EmbeddingInputBudget) -> list[str]:
    if budget.fits(record.text):
        return [record.text]
    context, body = "", record.text
    if record.metadata.get("chunk_type") == "table_text":
        before, marker, after = body.partition("\nrow: ")
        if marker:
            context, body = before + marker, after
    elif body.startswith("章节：") and "\n\n" in body:
        before, marker, after = body.partition("\n\n")
        context, body = before + marker, after
    return split_embedding_text(body, budget, context=context)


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


def _split_text(text: str, max_chars: int, *, prefer_sentences: bool = False) -> list[str]:
    if len(text) <= max_chars:
        return [text]

    parts: list[str] = []
    remaining = text
    separators = "\n;；。！？，, "
    while len(remaining) > max_chars:
        boundary = max_chars
        nearby_break = -1
        if prefer_sentences:
            nearby_break = max(
                (
                    match.end() - 1
                    for match in _SENTENCE_END.finditer(remaining, max_chars // 2, max_chars)
                ),
                default=-1,
            )
        if nearby_break < 0:
            nearby_break = max(
                remaining.rfind(separator, max_chars // 2, max_chars) for separator in separators
            )
        if nearby_break >= max_chars // 2:
            boundary = nearby_break + 1
        parts.append(remaining[:boundary])
        remaining = remaining[boundary:]
    parts.append(remaining)
    return parts
