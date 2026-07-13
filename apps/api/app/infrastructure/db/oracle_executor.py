"""Oracle SqlExecutor backed by SQLAlchemy + python-oracledb.

The domain SQL builder emits DBAPI-neutral ordered params. This adapter converts
the generated ``%s`` placeholders to Oracle named binds before execution.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from app.domain.db.executor import SqlExecutionError
from app.domain.db.sql_builder import SqlQuery

_POSITIONAL_BIND_RE = re.compile(r"%s")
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


class OracleSqlExecutor:
    """Execute parameterized governed SQL against Oracle."""

    def __init__(self, config: OracleConfig, *, engine: Engine | None = None) -> None:
        if config.require_non_root and config.user.strip().lower() in {"sys", "system"}:
            raise ValueError(
                "refusing to use SYS/SYSTEM Oracle user when require_non_root is enabled"
            )
        self._config = config
        _init_oracle_client(config.oracle_client_lib_dir)
        self._engine = engine or create_engine(
            "oracle+oracledb://",
            pool_size=max(1, config.pool_size),
            pool_pre_ping=True,
            connect_args={
                "user": config.user,
                "password": config.password,
                "dsn": _resolve_dsn(config),
            },
        )

    def execute(self, query: SqlQuery) -> list[list[Any]]:
        sql, params = _to_oracle_binds(query.sql, query.params)
        # Driver/engine failures must surface as SqlExecutionError — that is the
        # only exception type db_service's error branch (and its audit) catches.
        try:
            with self._engine.connect() as connection:
                result = connection.exec_driver_sql(sql, params)
                return [list(row) for row in result.fetchall()]
        except SqlExecutionError:
            raise
        except Exception as exc:
            raise SqlExecutionError(_classify_oracle_error(exc), str(exc)) from exc


def _resolve_dsn(config: OracleConfig) -> str:
    if config.dsn:
        return config.dsn
    service = config.service_name or config.database
    if service:
        return f"{config.host}:{config.port}/{service}"
    return f"{config.host}:{config.port}:{config.sid}"


def _classify_oracle_error(exc: Exception) -> str:
    message = str(exc).upper()
    if any(marker in message for marker in _ORACLE_NETWORK_ERROR_MARKERS):
        return "oracle_network_unreachable"
    return "oracle_execution_failed"


_ORACLE_CLIENT_INITIALIZED = False


def _init_oracle_client(lib_dir: str) -> None:
    global _ORACLE_CLIENT_INITIALIZED
    if _ORACLE_CLIENT_INITIALIZED or not lib_dir:
        return
    import oracledb

    oracledb.init_oracle_client(lib_dir=str(Path(lib_dir)))
    _ORACLE_CLIENT_INITIALIZED = True


def _to_oracle_binds(sql: str, params: tuple[str, ...]) -> tuple[str, dict[str, str]]:
    bind_names = [f"p{index}" for index in range(len(params))]
    iterator = iter(bind_names)

    def replace(_match: re.Match[str]) -> str:
        return f":{next(iterator)}"

    oracle_sql = _POSITIONAL_BIND_RE.sub(replace, sql, count=len(params))
    return oracle_sql, dict(zip(bind_names, params, strict=True))
