"""Build SQL executors from the unified V2 application config."""

from __future__ import annotations

import logging

from app.core.app_config import AppConfig, DatabaseSlotConfig, get_app_config
from app.core.config import Settings
from app.domain.db.executor import InMemorySqlExecutor, RoutingSqlExecutor, SqlExecutor
from app.infrastructure.db.mysql_executor import MySqlConfig, MySqlSqlExecutor

logger = logging.getLogger(__name__)


def build_sql_executor(settings: Settings, app_config: AppConfig | None = None) -> SqlExecutor:
    """Return a DB-slot routing executor.

    Runtime never reads V1 database.yaml. DB connections are sourced only from
    the unified V2 config. Tests use the deterministic in-memory executor.
    """

    if settings.app_env == "test":
        return InMemorySqlExecutor()

    config = app_config or get_app_config()
    executors: dict[str, SqlExecutor] = {}
    for slot, database in config.databases.items():
        if not database.enabled:
            continue
        if not database.is_complete:
            logger.warning("database slot %s enabled but incomplete; skipping", slot)
            continue
        executors[slot] = _build_mysql_executor(database)
    return RoutingSqlExecutor(executors)


def _build_mysql_executor(config: DatabaseSlotConfig) -> MySqlSqlExecutor:
    return MySqlSqlExecutor(
        MySqlConfig(
            host=config.host,
            port=config.port,
            user=config.user,
            password=config.password,
            database=config.database,
            charset=config.charset,
            pool_size=config.pool_size,
            query_timeout=config.query_timeout,
            connect_timeout=config.connect_timeout,
            read_timeout=config.read_timeout,
            write_timeout=config.write_timeout,
            require_non_root=config.require_non_root,
        )
    )
