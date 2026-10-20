"""SQL executor seam (P3).

`SqlExecutor` runs a parameterized `SqlQuery` and returns rows. The real
implementation is infrastructure; domain/app code only sees this protocol.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol, runtime_checkable

from app.domain.db.sql_builder import SqlQuery


@runtime_checkable
class SqlCancellationToken(Protocol):
    """Transport-only cancellation seam shared by SQL executor providers."""

    @property
    def is_cancelled(self) -> bool: ...

    def register_cancel_callback(self, callback: Callable[[], None]) -> Callable[[], None]: ...


@runtime_checkable
class SqlExecutor(Protocol):
    def execute(
        self,
        query: SqlQuery,
        *,
        cancellation_token: SqlCancellationToken | None = None,
    ) -> list[list]: ...


class SqlExecutionError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class DatabaseSlotNotConfigured(SqlExecutionError):
    def __init__(self, db_slot: str) -> None:
        super().__init__("db_slot_not_configured", f"database slot is not configured: {db_slot}")


def has_precise_datetime_support(executor: SqlExecutor, db_slot: str) -> bool:
    capability = getattr(executor, "supports_timezone_aware_datetime_parameters", False)
    return (capability(db_slot) if callable(capability) else capability) is True


class UnavailableGovernedSqlExecutor:
    """Explicit refusal adapter; never opens an unqualified database provider."""

    def execute(self, query: SqlQuery, *, cancellation_token: SqlCancellationToken | None = None):
        raise SqlExecutionError(
            "governed_database_executor_unavailable",
            "database driver does not provide the required governed execution controls",
        )


class InMemorySqlExecutor:
    """Fake executor keyed by (query_type, param) -> rows. For tests/dev only."""

    def __init__(self, rows_by_key: dict[tuple[str, str], list[list]] | None = None) -> None:
        self._rows = rows_by_key or {}

    def execute(
        self,
        query: SqlQuery,
        *,
        cancellation_token: SqlCancellationToken | None = None,
    ) -> list[list]:
        key = (query.query_type, query.params[0] if query.params else "")
        return self._rows.get(key, [])


class RoutingSqlExecutor:
    """Route a query to the configured executor for its catalog db_slot."""

    def __init__(self, executors_by_slot: dict[str, SqlExecutor]) -> None:
        self._executors = dict(executors_by_slot)

    def supports_timezone_aware_datetime_parameters(self, db_slot: str) -> bool:
        executor = self._executors.get(db_slot)
        return executor is not None and has_precise_datetime_support(executor, db_slot)

    def execute(
        self,
        query: SqlQuery,
        *,
        cancellation_token: SqlCancellationToken | None = None,
    ) -> list[list]:
        executor = self._executors.get(query.db_slot)
        if executor is None:
            raise DatabaseSlotNotConfigured(query.db_slot or "<empty>")
        if cancellation_token is None:
            return executor.execute(query)
        return executor.execute(query, cancellation_token=cancellation_token)

    def readonly_metadata_connection(self, db_slot: str):
        executor = self._executors.get(db_slot)
        if executor is None:
            raise DatabaseSlotNotConfigured(db_slot)
        factory = getattr(executor, "readonly_metadata_connection", None)
        if not callable(factory):
            raise DatabaseSlotNotConfigured(db_slot)
        return factory()
