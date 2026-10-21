"""Shared pure query parsing; document presentation and SQL parameters use one grammar."""

import re

NORMALIZE_FIELD_RE = re.compile(r"[^0-9a-z\u3400-\u9fff]+", re.IGNORECASE)
_OUTPUT_MARKERS = ("输出", "列出", "展示", "显示")
_OUTPUT_FIELD_SPLIT_RE = re.compile(r"[、,，/；;。]+")


def requested_output_fields(query: str) -> tuple[str, ...]:
    return tuple(
        normalized
        for part in _OUTPUT_FIELD_SPLIT_RE.split(output_clause(query) or "")
        if (normalized := NORMALIZE_FIELD_RE.sub("", part.casefold()))
    )


def output_clause(query: str) -> str | None:
    matches = (
        (position, marker) for marker in _OUTPUT_MARKERS if (position := query.find(marker)) >= 0
    )
    first = min(matches, default=None, key=lambda item: item[0])
    if first is None:
        return None
    position, marker = first
    return query[position + len(marker) :].split("。", 1)[0].split("\n", 1)[0]
