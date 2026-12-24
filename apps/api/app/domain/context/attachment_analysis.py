"""Private, deterministic contracts for full-text chat attachment analysis."""

from __future__ import annotations

import hashlib
import re
from typing import Literal

from pydantic import BaseModel, Field

from app.domain.ingestion.parsers.base import ParsedDocument
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.tokens.estimator import estimate_tokens

MANIFEST_SCHEMA = "attachment-analysis-manifest.v1"
TABLE_MANIFEST_SCHEMA = "attachment-table-manifest.v1"
TABLE_CELL_SEPARATOR = " | "
CHUNKER_VERSION = "attachment-structural-chunker.v1"
PARSER_CONTRACT_VERSION = "document-parser-contract.v1"


def chunk_ordinal(attachment_ref: str, chunk_id: str) -> int | None:
    match = re.fullmatch(re.escape(attachment_ref) + r":chunk:([1-9][0-9]*):[0-9a-f]{16}", chunk_id)
    return int(match[1]) if match else None


class AttachmentSourceLocatorV1(BaseModel):
    page: int | None = None
    heading_path: tuple[str, ...] = ()
    sheet_name: str | None = None
    table_id: str | None = None
    row_start: int | None = None
    row_end: int | None = None
    source_span: str | None = None
    char_start: int | None = None
    char_end: int | None = None


class AttachmentSegmentV1(BaseModel):
    segment_id: str
    kind: Literal["text", "table_row"]
    text: str
    locator: AttachmentSourceLocatorV1


class AttachmentAnalysisManifestV1(BaseModel):
    schema_version: Literal["attachment-analysis-manifest.v1", "attachment-table-manifest.v1"] = (
        MANIFEST_SCHEMA
    )
    attachment_ref: str
    file_name: str
    content_type: str
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    parser_name: str = "unknown"
    parser_version: str = PARSER_CONTRACT_VERSION
    source_truncated: bool = False
    segments: tuple[AttachmentSegmentV1, ...]

    @property
    def manifest_hash(self) -> str:
        return canonical_sha256(self)

    @property
    def manifest_id(self) -> str:
        return f"attachment-manifest:{self.manifest_hash[:24]}"


class AttachmentChunkV1(BaseModel):
    chunk_id: str
    ordinal: int = Field(ge=1)
    segment_id: str
    attachment_ref: str
    file_name: str
    text: str
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    token_estimate: int = Field(ge=1)
    locator: AttachmentSourceLocatorV1


class AttachmentChunkManifestV1(BaseModel):
    schema_version: Literal["attachment-chunk-manifest.v1"] = "attachment-chunk-manifest.v1"
    chunker_version: Literal["attachment-structural-chunker.v1"] = CHUNKER_VERSION
    parser_name: str
    parser_version: str
    target_tokens: int = Field(ge=128, le=4_000)
    attachment_ref: str
    source_content_hash: str
    source_truncated: bool
    chunks: tuple[AttachmentChunkV1, ...]

    @property
    def total_chunks(self) -> int:
        return len(self.chunks)

    @property
    def chunk_manifest_hash(self) -> str:
        return canonical_sha256(self)

    @property
    def chunk_manifest_id(self) -> str:
        return f"attachment-chunk-manifest:{self.chunk_manifest_hash[:24]}"


def project_attachment_manifest(
    document: ParsedDocument,
    *,
    attachment_ref: str,
    source_truncated: bool,
    parser_name: str = "unknown",
    parser_version: str = PARSER_CONTRACT_VERSION,
    max_chars: int = 200_000,
) -> AttachmentAnalysisManifestV1:
    positioned: list[tuple[int, AttachmentSegmentV1]] = []
    for index, block in enumerate(document.blocks, start=1):
        text = block.text.strip()
        if not text:
            continue
        positioned.append(
            (
                index,
                AttachmentSegmentV1(
                    segment_id=f"block:{block.block_id}",
                    kind="text",
                    text=text,
                    locator=AttachmentSourceLocatorV1(
                        page=block.page,
                        heading_path=tuple(block.heading_path),
                        source_span=block.source_span,
                    ),
                ),
            )
        )
    # Legacy projections cannot establish column boundaries or prove that no
    # row was skipped. Bind the stronger invariant in the existing manifest hash.
    rectangular = False
    for table in document.tables:
        sheet_name = table.context.sheet_name if table.context is not None else None
        rows = table.raw_matrix or [list(row.cells.values()) for row in table.rows]
        rectangular = (
            len(document.tables) == 1
            and not document.blocks
            and table.parser_name in {"csv", "openpyxl"}
            and not table.merged_ranges
            and bool(table.raw_matrix and table.raw_matrix[0])
        )
        preceding = getattr(table, "preceding_block_count", None)
        position = len(document.blocks) if preceding is None else preceding
        for row_index, row in enumerate(rows, start=1):
            cells = ["" if cell is None else str(cell).strip() for cell in row]
            text = TABLE_CELL_SEPARATOR.join(cells)
            if rectangular and (
                len(cells) != len(rows[0]) or text.split(TABLE_CELL_SEPARATOR) != cells
            ):
                rectangular = False
            # All-empty, explicitly delimited records still contribute cells.
            # A blank single-column record has no representable text in v1.
            if not any(cells) and not (rectangular and len(cells) > 1):
                rectangular = False
                continue
            positioned.append(
                (
                    position,
                    AttachmentSegmentV1(
                        segment_id=f"table:{table.table_id}:row:{row_index}",
                        kind="table_row",
                        text=text,
                        locator=AttachmentSourceLocatorV1(
                            page=table.page,
                            sheet_name=sheet_name,
                            table_id=table.table_id,
                            row_start=row_index,
                            row_end=row_index,
                            source_span=f"table:{table.table_id}:row:{row_index}",
                        ),
                    ),
                )
            )
    # Stable ordering keeps consecutive tables and their rows together after
    # the preceding paragraph. Older parsers supply no position and keep their order.
    segments = [segment for _, segment in sorted(positioned, key=lambda item: item[0])]
    bounded: list[AttachmentSegmentV1] = []
    remaining = max(max_chars, 0)
    for segment in segments:
        if remaining <= 0:
            break
        text = segment.text[:remaining]
        if text:
            bounded.append(segment.model_copy(update={"text": text}))
            remaining -= len(text)
    source_truncated = (
        source_truncated
        or len(bounded) < len(segments)
        or any(left.text != right.text for left, right in zip(bounded, segments, strict=False))
    )
    canonical_text = "\n".join(segment.text for segment in bounded)
    return AttachmentAnalysisManifestV1(
        schema_version=TABLE_MANIFEST_SCHEMA
        if rectangular and not source_truncated
        else MANIFEST_SCHEMA,
        attachment_ref=attachment_ref,
        file_name=document.file_name,
        content_type=document.content_type,
        content_hash=_sha256(canonical_text),
        parser_name=parser_name,
        parser_version=parser_version,
        source_truncated=source_truncated,
        segments=tuple(bounded),
    )


def build_attachment_chunks(
    manifest: AttachmentAnalysisManifestV1,
    *,
    target_tokens: int = 2_000,
) -> AttachmentChunkManifestV1:
    if target_tokens < 128:
        raise ValueError("attachment chunk target must be at least 128 tokens")
    chunks: list[AttachmentChunkV1] = []
    manifest_hash = manifest.manifest_hash
    for segment in manifest.segments:
        parts = _split_segment(segment.text, target_tokens=target_tokens)
        offset = 0
        for part in parts:
            start = segment.text.find(part, offset)
            if start < 0:
                start = offset
            end = start + len(part)
            offset = end
            locator = segment.locator.model_copy(update={"char_start": start, "char_end": end})
            ordinal = len(chunks) + 1
            content_hash = _sha256(part)
            chunk_identity = canonical_sha256(
                {
                    "manifest_hash": manifest_hash,
                    "chunker_version": CHUNKER_VERSION,
                    "target_tokens": target_tokens,
                    "ordinal": ordinal,
                    "segment_id": segment.segment_id,
                    "locator": locator.model_dump(mode="json"),
                    "content_hash": content_hash,
                }
            )
            chunks.append(
                AttachmentChunkV1(
                    chunk_id=(f"{manifest.attachment_ref}:chunk:{ordinal}:{chunk_identity[:16]}"),
                    ordinal=ordinal,
                    segment_id=segment.segment_id,
                    attachment_ref=manifest.attachment_ref,
                    file_name=manifest.file_name,
                    text=part,
                    content_hash=content_hash,
                    token_estimate=max(estimate_tokens(part), 1),
                    locator=locator,
                )
            )
    return AttachmentChunkManifestV1(
        parser_name=manifest.parser_name,
        parser_version=manifest.parser_version,
        target_tokens=target_tokens,
        attachment_ref=manifest.attachment_ref,
        source_content_hash=manifest.content_hash,
        source_truncated=manifest.source_truncated,
        chunks=tuple(chunks),
    )


def _split_segment(text: str, *, target_tokens: int) -> tuple[str, ...]:
    if estimate_tokens(text) <= target_tokens:
        return (text,)
    parts: list[str] = []
    start = 0
    while start < len(text):
        low = start + 1
        high = len(text)
        best = start + 1
        while low <= high:
            middle = (low + high) // 2
            candidate = text[start:middle]
            if estimate_tokens(candidate) <= target_tokens:
                best = middle
                low = middle + 1
            else:
                high = middle - 1
        parts.append(text[start:best])
        start = best
    return tuple(parts)


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()
