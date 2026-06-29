"""SQL executor seam (P3).

`SqlExecutor` runs a parameterized `SqlQuery` and returns rows. The real
implementation is infrastructure; domain/app code only sees this protocol.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.domain.db.sql_builder import SqlQuery


@runtime_checkable
class SqlExecutor(Protocol):
    def execute(self, query: SqlQuery) -> list[list]: ...


class SqlExecutionError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class DatabaseSlotNotConfigured(SqlExecutionError):
    def __init__(self, db_slot: str) -> None:
        super().__init__("db_slot_not_configured", f"database slot is not configured: {db_slot}")


class InMemorySqlExecutor:
    """Fake executor keyed by (query_type, param) -> rows. For tests/dev only."""

    def __init__(self, rows_by_key: dict[tuple[str, str], list[list]] | None = None) -> None:
        self._rows = rows_by_key or {}

    def execute(self, query: SqlQuery) -> list[list]:
        key = (query.query_type, query.params[0] if query.params else "")
        return self._rows.get(key, [])


class RoutingSqlExecutor:
    """Route a query to the configured executor for its catalog db_slot."""

    def __init__(self, executors_by_slot: dict[str, SqlExecutor]) -> None:
        self._executors = dict(executors_by_slot)

    def execute(self, query: SqlQuery) -> list[list]:
        executor = self._executors.get(query.db_slot)
        if executor is None:
            raise DatabaseSlotNotConfigured(query.db_slot or "<empty>")
        return executor.execute(query)
