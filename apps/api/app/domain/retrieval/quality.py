"""Quality gate for vector chunks before indexing."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass

from app.domain.retrieval.vector_store_port import VectorRecord

PROSE_MIN_CHARS = 20
TABLE_ROW_MIN_CHARS = 8

_WHITESPACE_RE = re.compile(r"\s+")
_SOURCE_FIELDS = (
    "kb_id",
    "file_id",
    "revision_id",
    "chunk_type",
    "page",
    "sheet_name",
    "block_id",
    "table_id",
    "row_id",
    "source_span",
    "chunk_part",
)


@dataclass(frozen=True)
class QualityStats:
    input: int
    kept: int
    dropped_tiny: int
    dropped_dup: int

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


def filter_low_quality(
    records: list[VectorRecord],
    *,
    native_pdf_pages: frozenset[int] = frozenset(),
) -> tuple[list[VectorRecord], QualityStats]:
    kept: list[VectorRecord] = []
    seen: set[tuple[object, ...]] = set()
    dropped_tiny = 0
    dropped_dup = 0

    for record in records:
        text = record.text.strip()
        # A short, readable PDF page still carries its own source evidence.
        min_chars = (
            1
            if (
                record.metadata.get("chunk_type") == "prose"
                and record.metadata.get("source_type") == "pdf"
                and record.metadata.get("page") in native_pdf_pages
            )
            else _min_chars(record)
        )
        if len(text) < min_chars:
            dropped_tiny += 1
            continue

        # Identical text at a different location remains a distinct citation.
        dedupe_key = (
            _normalize_for_dedupe(text),
            *(record.metadata.get(key) for key in _SOURCE_FIELDS),
        )
        if dedupe_key in seen:
            dropped_dup += 1
            continue

        seen.add(dedupe_key)
        kept.append(record)

    stats = QualityStats(
        input=len(records),
        kept=len(kept),
        dropped_tiny=dropped_tiny,
        dropped_dup=dropped_dup,
    )
    return kept, stats


def _min_chars(record: VectorRecord) -> int:
    # A continuation can be short or repeat another part of the same source.
    if record.metadata.get("chunk_part"):
        return 1
    if record.metadata.get("chunk_type") in {"table_row", "table_text"}:
        return TABLE_ROW_MIN_CHARS
    return PROSE_MIN_CHARS


def _normalize_for_dedupe(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text)
    return _WHITESPACE_RE.sub("", normalized)
