"""Table-shape signature (TM-1).

A stable hash of a table's *shape* — normalized headers + column count + title
shape + parser family — so two tables of the same type share one signature and
reuse one approved mapping (learn-once-apply-many; this is "fix the pattern, not
the instance" at the data layer). Cell *values* never enter the signature.
"""

from __future__ import annotations

import hashlib

from app.domain.ingestion.parsers.base import ParsedTable
from app.domain.table_facts.normalize import normalize_header


def table_signature(table: ParsedTable, parser_family: str = "unknown") -> str:
    headers = tuple(normalize_header(h) for h in table.headers)
    has_title = bool(table.title_candidates)
    payload = "|".join(
        [
            parser_family,
            f"ncols={len(headers)}",
            f"title={int(has_title)}",
            "headers=" + ",".join(headers),
        ]
    )
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()  # noqa: S324 - non-crypto id
