"""MySQL SqlExecutor backed by SQLAlchemy.

This adapter is the only place that knows about MySQL connection pools. Domain
DB code still receives a parameterized SqlQuery and never interpolates values
into SQL strings.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.engine import URL, Engine

from app.domain.db.executor import SqlExecutionError
from app.domain.db.sql_builder import SqlQuery


@dataclass(frozen=True)
class MySqlConfig:
    host: str
    port: int
    user: str
    password: str
    database: str
    charset: str = "utf8mb4"
    pool_size: int = 5
    query_timeout: int = 60
    connect_timeout: int = 5
    read_timeout: int = 30
    write_timeout: int = 30
    require_non_root: bool = True

    @property
    def is_complete(self) -> bool:
        return bool(self.host and self.user and self.database)


class MySqlSqlExecutor:
    """Execute parameterized V1-compatible SQL against MySQL."""

    def __init__(self, config: MySqlConfig, *, engine: Engine | None = None) -> None:
        if config.require_non_root and config.user.strip().lower() == "root":
            raise ValueError("refusing to use root MySQL user when require_non_root is enabled")
        self._config = config
        self._engine = engine or create_engine(
            URL.create(
                "mysql+pymysql",
                username=config.user,
                password=config.password,
                host=config.host,
                port=config.port,
                database=config.database,
                query={"charset": config.charset},
            ),
            pool_size=max(1, config.pool_size),
            pool_pre_ping=True,
            connect_args={
                "connect_timeout": config.connect_timeout,
                "read_timeout": config.read_timeout,
                "write_timeout": config.write_timeout,
            },
        )

    def execute(self, query: SqlQuery) -> list[list[Any]]:
        # Same contract as the Oracle adapter: only SqlExecutionError may escape,
        # so db_service's error branch (and its audit) always runs.
        try:
            with self._engine.connect() as connection:
                result = connection.exec_driver_sql(query.sql, query.params)
                return [list(row) for row in result.fetchall()]
        except SqlExecutionError:
            raise
        except Exception as exc:
            raise SqlExecutionError("mysql_execution_failed", str(exc)) from exc
