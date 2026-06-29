"""SQL executor seam (P3).

`SqlExecutor` runs a parameterized `SqlQuery` and returns rows. The real
implementation (MySQL via SQLAlchemy + a connection pool + `require_non_root`,
like V1's PooledDB/DatabaseQA) is infrastructure — Codex/owner wire it from the
DB_* config. `InMemorySqlExecutor` is the deterministic fake so the slot guard /
builder / formatter are testable without a database.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.domain.db.sql_builder import SqlQuery


@runtime_checkable
class SqlExecutor(Protocol):
    def execute(self, query: SqlQuery) -> list[list]: ...


class InMemorySqlExecutor:
    """Fake executor keyed by (query_type, param) → rows. For tests/dev only."""

    def __init__(self, rows_by_key: dict[tuple[str, str], list[list]] | None = None) -> None:
        self._rows = rows_by_key or {}

    def execute(self, query: SqlQuery) -> list[list]:
        key = (query.query_type, query.params[0] if query.params else "")
        return self._rows.get(key, [])
