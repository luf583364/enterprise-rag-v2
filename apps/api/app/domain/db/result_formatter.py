"""Result formatter (P3, fix package 五).

Turns raw rows into a `DbResultDTO` — and is **forbidden from guessing fields**.
If a requested field is not among the query's columns, it goes to
`missing_fields` so the answer layer degrades explicitly ("not found") instead
of fabricating a value (E1). Duplicate rows are de-duped (E2). No second column
inference here.
"""

from __future__ import annotations

from app.domain.db.models import DbResultDTO
from app.domain.db.sql_builder import SqlQuery


def format_result(
    query: SqlQuery, rows: list[list], *, requested_fields: list[str] | None = None
) -> DbResultDTO:
    projected = _project_rows(rows, len(query.columns))
    deduped = _dedupe(projected)
    missing = [f for f in (requested_fields or []) if f not in query.columns]
    warnings: list[str] = []
    if not deduped:
        warnings.append("no_rows")
    return DbResultDTO(
        columns=list(query.columns),
        rows=deduped,
        missing_fields=missing,
        warnings=warnings,
        query_meta={
            "query_type": query.query_type,
            "query_id": query.query_id,
            "db_slot": query.db_slot,
        },
        presentation=query.presentation,
    )


def _dedupe(rows: list[list]) -> list[list]:
    seen: set[tuple] = set()
    out: list[list] = []
    for row in rows:
        key = tuple(row)
        if key in seen:
            continue
        seen.add(key)
        out.append(list(row))
    return out


def _project_rows(rows: list[list], column_count: int) -> list[list]:
    return [list(row[:column_count]) for row in rows]
