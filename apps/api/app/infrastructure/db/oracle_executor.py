"""Fail-closed Oracle executor for governed, parameterized SELECT queries."""

from __future__ import annotations

import json
import logging
import re
import threading
from contextlib import contextmanager
from datetime import datetime
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from app.domain.db.executor import SqlCancellationToken, SqlExecutionError
from app.domain.db.catalog import (
    LF_ACCEPTANCE_EXECUTION_RESULT_MAP,
    LF_ACCEPTANCE_QUERY_IDS,
    QueryCatalog,
    lf_acceptance_execution_shape,
)
from app.domain.db.sql_builder import SqlQuery, require_catalog_compiled_query

_ORACLE_NAMED_BIND_RE = re.compile(r":[A-Za-z][A-Za-z0-9_]*")
_QUERY_START_RE = re.compile(r"^\s*(?:SELECT|WITH)\b", re.IGNORECASE)
_FORBIDDEN_SQL_RE = re.compile(
    r"\b(?:INSERT|UPDATE|DELETE|MERGE|CREATE|ALTER|DROP|TRUNCATE|GRANT|REVOKE|"
    r"CALL|BEGIN|DECLARE|EXECUTE|COMMIT|ROLLBACK|INTO)\b|\bFOR\s+UPDATE\b",
    re.IGNORECASE,
)
_SAFE_FIELD_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_$#]*$")
_FETCH_BATCH_SIZE = 100
logger = logging.getLogger(__name__)
_ORACLE_NETWORK_ERROR_MARKERS = (
    "ORA-12170",
    "ORA-12514",
    "ORA-12535",
    "ORA-12541",
    "ORA-12545",
    "ORA-12546",
    "ORA-12547",
    "ORA-12560",
    "DPY-6001",
    "DPY-6005",
    "TNS:PERMISSION DENIED",
    "TNS:NO LISTENER",
    "TNS:OPERATION TIMED OUT",
)
_ORACLE_TIMEOUT_ERROR_MARKERS = (
    "DPY-4024",
    "DPY-4011",
    "ORA-01013",
    "CALL TIMEOUT",
)


@dataclass(frozen=True)
class OracleConfig:
    host: str = ""
    port: int = 1521
    user: str = ""
    password: str = ""
    database: str = ""
    service_name: str = ""
    sid: str = ""
    dsn: str = ""
    pool_size: int = 5
    query_timeout: int = 60
    connect_timeout: int = 5
    require_non_root: bool = True
    oracle_client_lib_dir: str = ""

    @property
    def is_complete(self) -> bool:
        return bool(
            self.user
            and (self.dsn or (self.host and (self.service_name or self.sid or self.database)))
        )


class OracleCancellationToken:
    """Synchronous token that calls ``oracledb.Connection.cancel`` in flight."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._callbacks: list[Callable[[], None]] = []
        self._lock = threading.Lock()

    @property
    def is_cancelled(self) -> bool:
        return self._event.is_set()

    def register_cancel_callback(self, callback: Callable[[], None]) -> Callable[[], None]:
        with self._lock:
            if self._event.is_set():
                try:
                    callback()
                except Exception:
                    pass
                return lambda: None
            self._callbacks.append(callback)

        def unregister() -> None:
            with self._lock:
                if callback in self._callbacks:
                    self._callbacks.remove(callback)

        return unregister

    def cancel(self) -> None:
        with self._lock:
            if self._event.is_set():
                return
            self._event.set()
            callbacks = tuple(self._callbacks)
            self._callbacks.clear()
        for callback in callbacks:
            try:
                callback()
            except Exception:
                # The token remains set, so the executing thread still fails
                # closed without leaking provider details to the caller that
                # requested cancellation.
                continue


class OracleSqlExecutor:
    """Execute one bounded, parameterized SELECT in an explicit read-only transaction."""

    supports_timezone_aware_datetime_parameters = True

    def __init__(
        self,
        config: OracleConfig,
        *,
        catalog: QueryCatalog,
        engine: Engine | None = None,
    ) -> None:
        if config.require_non_root and config.user.strip().lower() in {"sys", "system"}:
            raise ValueError(
                "refusing to use SYS/SYSTEM Oracle user when require_non_root is enabled"
            )
        self._config = config
        self._catalog = catalog
        # Driver availability belongs to this execution capability. Constructing
        # the shared Container must not require a working Oracle installation.
        self._engine = engine
        self._engine_lock = threading.Lock()

    def _get_engine(self) -> Engine:
        with self._engine_lock:
            if self._engine is None:
                config = self._config
                try:
                    _init_oracle_client(config.oracle_client_lib_dir)
                    self._engine = create_engine(
                        "oracle+oracledb://",
                        pool_size=max(1, config.pool_size),
                        pool_pre_ping=True,
                        connect_args={
                            "user": config.user,
                            "password": config.password,
                            "dsn": _resolve_dsn(config),
                            "tcp_connect_timeout": config.connect_timeout,
                        },
                    )
                except Exception as exc:
                    logger.error("Oracle executor initialization failed (%s)", type(exc).__name__)
                    raise SqlExecutionError(
                        "oracle_execution_failed", "Oracle client initialization failed"
                    ) from exc
            return self._engine

    def execute(
        self,
        query: SqlQuery,
        *,
        cancellation_token: SqlCancellationToken | None = None,
    ) -> list[list[Any]]:
        try:
            require_catalog_compiled_query(query, self._catalog)
        except ValueError as exc:
            try:
                _require_fixed_lf_compiled_query(query)
            except ValueError:
                raise SqlExecutionError(
                    "oracle_catalog_rejected", "Oracle query is not a registered compiled query"
                ) from exc
        _validate_query_budget(query, self._config)
        _validate_governed_select(query)
        sql, params = _to_oracle_binds(query.sql, query.params)
        if cancellation_token is not None and cancellation_token.is_cancelled:
            raise SqlExecutionError("oracle_cancelled", "Oracle query was cancelled")
        unregister_cancel: Callable[[], None] | None = None
        try:
            with self._get_engine().connect() as connection:
                driver_connection = _driver_connection(connection)
                _set_call_timeout_ms(driver_connection, query.timeout_ms)
                if cancellation_token is not None:
                    unregister_cancel = cancellation_token.register_cancel_callback(
                        driver_connection.cancel
                    )
                connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                if cancellation_token is not None and cancellation_token.is_cancelled:
                    driver_connection.cancel()
                    raise SqlExecutionError("oracle_cancelled", "Oracle query was cancelled")
                result = connection.exec_driver_sql(sql, params)
                _validate_result_fields(query, result)
                return _fetch_bounded_rows(
                    result,
                    row_limit=query.result_limit,
                    byte_budget=query.byte_budget,
                    cancellation_token=cancellation_token,
                    cancel=driver_connection.cancel,
                )
        except SqlExecutionError:
            raise
        except Exception as exc:
            code = (
                "oracle_cancelled"
                if cancellation_token is not None and cancellation_token.is_cancelled
                else _classify_oracle_error(exc)
            )
            raise SqlExecutionError(code, _safe_oracle_error_message(code)) from exc
        finally:
            if unregister_cancel is not None:
                unregister_cancel()

    def health_check(self) -> bool:
        """Probe Oracle without exposing driver or connection details."""

        try:
            with self._get_engine().connect() as connection:
                driver_connection = _driver_connection(connection)
                _set_call_timeout_ms(driver_connection, self._config.connect_timeout * 1000)
                result = connection.exec_driver_sql("SELECT 1 FROM DUAL")
                return result.fetchone() is not None
        except Exception:
            return False

    @contextmanager
    def readonly_metadata_connection(self):
        """Yield the bounded driver connection used by LF schema preflight."""

        with self._get_engine().connect() as connection:
            driver_connection = _driver_connection(connection)
            _set_call_timeout_ms(driver_connection, self._config.connect_timeout * 1000)
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            yield driver_connection


def _resolve_dsn(config: OracleConfig) -> str:
    if config.dsn:
        return config.dsn
    service = config.service_name or config.database
    if service:
        return f"{config.host}:{config.port}/{service}"
    return f"{config.host}:{config.port}:{config.sid}"


def _require_fixed_lf_compiled_query(query: SqlQuery) -> None:
    if query.query_id not in LF_ACCEPTANCE_QUERY_IDS:
        raise ValueError("not a fixed LF query")
    template, db_slot = lf_acceptance_execution_shape(query.query_id)
    expected_sql = re.sub(
        r":(?:period_start|period_end_exclusive)\b",
        "TO_DATE(%s, 'YYYY-MM-DD')",
        template,
    )
    execution_aliases = tuple(alias for _, alias in LF_ACCEPTANCE_EXECUTION_RESULT_MAP)
    if (
        query.sql != expected_sql
        or query.db_slot != db_slot
        or tuple(query.columns) != execution_aliases
        or tuple(query.allowed_fields) != execution_aliases
        or query.query_type != "unknown"
        or query.result_limit != 120
        or query.timeout_ms != 15_000
        or query.byte_budget != 1_048_576
        or query.sensitive_fields
        or len(query.params) != 2
    ):
        raise ValueError("fixed LF query shape mismatch")
    for value in query.params:
        if not isinstance(value, str) or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
            raise ValueError("fixed LF query parameter mismatch")
        try:
            datetime.strptime(value, "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError("fixed LF query date parameter mismatch") from exc


def _classify_oracle_error(exc: Exception) -> str:
    message = str(exc).upper()
    if any(marker in message for marker in _ORACLE_TIMEOUT_ERROR_MARKERS):
        return "oracle_statement_timeout"
    if any(marker in message for marker in _ORACLE_NETWORK_ERROR_MARKERS):
        return "oracle_network_unreachable"
    return "oracle_execution_failed"


def _safe_oracle_error_message(code: str) -> str:
    return {
        "oracle_statement_timeout": "Oracle statement timed out",
        "oracle_cancelled": "Oracle query was cancelled",
        "oracle_network_unreachable": "Oracle database is unreachable",
        "oracle_execution_failed": "Oracle query execution failed",
    }[code]


_ORACLE_CLIENT_INITIALIZED = False
_ORACLE_CLIENT_LOCK = threading.Lock()


def _init_oracle_client(lib_dir: str) -> None:
    global _ORACLE_CLIENT_INITIALIZED
    if not lib_dir:
        return
    import oracledb

    # Multiple slots share one native client, including concurrent first calls.
    with _ORACLE_CLIENT_LOCK:
        if not _ORACLE_CLIENT_INITIALIZED:
            oracledb.init_oracle_client(lib_dir=str(Path(lib_dir)))
            _ORACLE_CLIENT_INITIALIZED = True


def _to_oracle_binds(sql: str, params: tuple[str, ...]) -> tuple[str, dict[str, str]]:
    positional_binds, has_named_bind = _scan_oracle_binds(sql)
    if has_named_bind:
        raise SqlExecutionError(
            "oracle_bind_mismatch", "Oracle named binds must be generated by the executor"
        )
    if len(positional_binds) != len(params):
        raise SqlExecutionError(
            "oracle_bind_mismatch", "Oracle query bind count does not match parameters"
        )
    bind_names = [f"p{index}" for index in range(len(params))]
    parts: list[str] = []
    previous_end = 0
    for bind_name, start in zip(bind_names, positional_binds, strict=True):
        parts.extend((sql[previous_end:start], f":{bind_name}"))
        previous_end = start + 2
    parts.append(sql[previous_end:])
    oracle_sql = "".join(parts)
    return oracle_sql, dict(zip(bind_names, params, strict=True))


def _scan_oracle_binds(sql: str) -> tuple[tuple[int, ...], bool]:
    """Find bind tokens outside SQL string literals and quoted identifiers."""

    positional_binds: list[int] = []
    has_named_bind = False
    quote: str | None = None
    index = 0
    while index < len(sql):
        char = sql[index]
        if quote is not None:
            if char == quote:
                if index + 1 < len(sql) and sql[index + 1] == quote:
                    index += 2
                    continue
                quote = None
            index += 1
            continue
        if char in {"'", '"'}:
            quote = char
            index += 1
            continue
        if sql.startswith("%s", index):
            positional_binds.append(index)
            index += 2
            continue
        if char == ":":
            match = _ORACLE_NAMED_BIND_RE.match(sql, index)
            if match is not None:
                has_named_bind = True
                index = match.end()
                continue
        index += 1
    if quote is not None:
        raise SqlExecutionError(
            "oracle_bind_mismatch", "Oracle query contains an unterminated quoted value"
        )
    return tuple(positional_binds), has_named_bind


def _validate_governed_select(query: SqlQuery) -> None:
    sql = query.sql
    if "--" in sql or "/*" in sql or "*/" in sql:
        raise SqlExecutionError("oracle_query_rejected", "Oracle query comments are forbidden")
    if ";" in sql:
        raise SqlExecutionError(
            "oracle_query_rejected", "Oracle query must contain exactly one statement"
        )
    if (
        not _QUERY_START_RE.match(sql)
        or "SELECT" not in sql.upper()
        or _FORBIDDEN_SQL_RE.search(sql)
    ):
        raise SqlExecutionError(
            "oracle_query_rejected", "Oracle executor accepts read-only SELECT statements only"
        )
    if query.query_id and not query.columns:
        raise SqlExecutionError(
            "oracle_field_not_allowed", "Oracle query requires a declared result-field allowlist"
        )
    for field in (*query.columns, *query.allowed_fields):
        if not _SAFE_FIELD_RE.fullmatch(field):
            raise SqlExecutionError(
                "oracle_field_not_allowed", "Oracle result field is not allowlisted"
            )
    declared = {field.upper() for field in query.columns}
    if query.allowed_fields and not {field.upper() for field in query.allowed_fields} <= declared:
        raise SqlExecutionError(
            "oracle_field_not_allowed", "Oracle role fields exceed declared result fields"
        )


def _driver_connection(connection: Any) -> Any:
    proxy = connection.connection
    return getattr(proxy, "driver_connection", proxy)


def _set_call_timeout_ms(driver_connection: Any, timeout_ms: int) -> None:
    if timeout_ms <= 0:
        raise SqlExecutionError(
            "oracle_statement_timeout", "Oracle statement timeout must be positive"
        )
    driver_connection.call_timeout = timeout_ms


def _validate_query_budget(query: SqlQuery, config: OracleConfig) -> None:
    slot_timeout_ms = config.query_timeout * 1000
    if slot_timeout_ms <= 0 or query.timeout_ms > slot_timeout_ms:
        raise SqlExecutionError(
            "oracle_query_budget_exceeded",
            "Oracle query timeout exceeds the configured slot budget",
        )
    if query.byte_budget <= 0:
        raise SqlExecutionError(
            "oracle_query_budget_exceeded",
            "Oracle query byte budget must be positive",
        )


def _validate_result_fields(query: SqlQuery, result: Any) -> None:
    if not query.columns:
        return
    cursor = getattr(result, "cursor", None)
    description = getattr(cursor, "description", None) or getattr(result, "description", None)
    if not description:
        raise SqlExecutionError(
            "oracle_field_not_allowed", "Oracle result fields could not be verified"
        )
    actual = tuple(str(item[0]).upper() for item in description)
    expected = tuple(field.upper() for field in query.columns)
    if actual != expected:
        raise SqlExecutionError(
            "oracle_field_not_allowed", "Oracle result fields exceed the query allowlist"
        )


def _fetch_bounded_rows(
    result: Any,
    *,
    row_limit: int,
    byte_budget: int,
    cancellation_token: SqlCancellationToken | None,
    cancel: Callable[[], None],
) -> list[list[Any]]:
    if row_limit <= 0:
        raise SqlExecutionError(
            "oracle_row_limit_invalid", "Oracle query requires a positive hard row limit"
        )
    rows: list[list[Any]] = []
    consumed_bytes = 0
    while len(rows) <= row_limit:
        if cancellation_token is not None and cancellation_token.is_cancelled:
            cancel()
            raise SqlExecutionError("oracle_cancelled", "Oracle query was cancelled")
        remaining_probe = row_limit + 1 - len(rows)
        batch = result.fetchmany(min(_FETCH_BATCH_SIZE, remaining_probe))
        if not batch:
            return rows
        for row in batch:
            materialized = list(row)
            consumed_bytes += _encoded_row_size(materialized)
            if consumed_bytes > byte_budget:
                raise SqlExecutionError(
                    "oracle_byte_budget_exceeded",
                    "Oracle result exceeded the governed hard byte budget",
                )
            rows.append(materialized)
    raise SqlExecutionError(
        "oracle_row_limit_exceeded",
        "Oracle result exceeded the governed hard row limit",
    )


def _encoded_row_size(row: list[Any]) -> int:
    """Measure one row's compact, JSON-safe payload encoding deterministically."""

    size = 2 + max(0, len(row) - 1)
    for value in row:
        if isinstance(value, (bytes, bytearray, memoryview)):
            size += len(value) + 2
            continue
        if value is None or isinstance(value, (str, int, float, bool)):
            try:
                size += len(
                    json.dumps(
                        value,
                        ensure_ascii=False,
                        allow_nan=False,
                        separators=(",", ":"),
                    ).encode("utf-8")
                )
                continue
            except (TypeError, ValueError):
                pass
        size += len(
            json.dumps(str(value), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        )
    return size
