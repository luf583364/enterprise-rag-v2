"""Quality gate for vector chunks before indexing."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass

from app.infrastructure.vector.base import VectorRecord

PROSE_MIN_CHARS = 20
TABLE_ROW_MIN_CHARS = 8

_WHITESPACE_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class QualityStats:
    input: int
    kept: int
    dropped_tiny: int
    dropped_dup: int

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


def filter_low_quality(records: list[VectorRecord]) -> tuple[list[VectorRecord], QualityStats]:
    kept: list[VectorRecord] = []
    seen: set[str] = set()
    dropped_tiny = 0
    dropped_dup = 0

    for record in records:
        text = record.text.strip()
        min_chars = _min_chars(record)
        if len(text) < min_chars:
            dropped_tiny += 1
            continue

        dedupe_key = _normalize_for_dedupe(text)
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
    if record.metadata.get("chunk_type") in {"table_row", "table_text"}:
        return TABLE_ROW_MIN_CHARS
    return PROSE_MIN_CHARS


def _normalize_for_dedupe(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text)
    return _WHITESPACE_RE.sub("", normalized)
