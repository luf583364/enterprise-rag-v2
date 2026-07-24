"""Governed document-date matching for retrieval metadata.

Newly governed product documents use ``event_date`` or ``effective_date``.
Legacy daily-note indexes predate those fields, so a strict leading ISO date in
the source filename is accepted as a compatibility projection. Arbitrary years
inside filenames (for example GB/T 26752-2020) are never treated as dates.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Mapping

_LEADING_ISO_DATE_RE = re.compile(r"^(?P<value>\d{4}-\d{2}-\d{2})(?:$|[._\-\s])")


def matches_document_date_range(
    metadata: Mapping[str, Any],
    value: object,
) -> bool:
    if not isinstance(value, Mapping):
        return False
    start = _as_date(value.get("start"))
    end = _as_date(value.get("end"))
    if start is None or end is None or end < start:
        return False
    document_date = document_date_from_metadata(metadata)
    return document_date is not None and start <= document_date <= end


def document_date_from_metadata(metadata: Mapping[str, Any]) -> date | None:
    for key in ("event_date", "effective_date", "document_date"):
        parsed = _as_date(metadata.get(key))
        if parsed is not None:
            return parsed
    file_name = str(metadata.get("file_name") or "").strip()
    match = _LEADING_ISO_DATE_RE.match(file_name)
    return _as_date(match.group("value")) if match else None


def _as_date(value: object) -> date | None:
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None
