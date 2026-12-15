"""Build SQL executors from the unified V2 application config."""

from __future__ import annotations

import logging

from app.core.app_config import AppConfig, DatabaseSlotConfig, get_app_config
from app.core.config import Settings
from app.domain.db.executor import (
    InMemorySqlExecutor,
    RoutingSqlExecutor,
    SqlExecutor,
    UnavailableGovernedSqlExecutor,
)
from app.domain.db.access import supports_governed_database_execution
from app.domain.db.catalog import QueryCatalog, build_query_catalog
from app.infrastructure.db.mysql_executor import MySqlConfig, MySqlSqlExecutor
from app.infrastructure.db.oracle_executor import OracleConfig, OracleSqlExecutor
from app.infrastructure.secrets import EnvSecretProvider, SecretProvider

logger = logging.getLogger(__name__)


def build_sql_executor(
    settings: Settings,
    app_config: AppConfig | None = None,
    *,
    secret_provider: SecretProvider | None = None,
    query_catalog: QueryCatalog | None = None,
) -> SqlExecutor:
    """Return a DB-slot routing executor.

    Runtime never reads V1 database.yaml. DB connections are sourced only from
    the unified V2 config. Tests use the deterministic in-memory executor.
    """

    if settings.app_env == "test":
        return InMemorySqlExecutor()

    config = app_config or get_app_config()
    provider = secret_provider or EnvSecretProvider()
    active_query_catalog = query_catalog or build_query_catalog(config)
    executors: dict[str, SqlExecutor] = {}
    for slot, database in config.databases.items():
        if slot == "sales_db" and getattr(settings.flags, "sales_provider_v1", False):
            executors[slot] = UnavailableGovernedSqlExecutor()
            continue
        if not database.enabled:
            continue
        if not database.is_complete:
            logger.warning("database slot %s enabled but incomplete; skipping", slot)
            continue
        if (
            settings.flags.enterprise_resource_authorization_v1
            and not supports_governed_database_execution(database.driver)
        ):
            executors[slot] = UnavailableGovernedSqlExecutor()
            continue
        executors[slot] = _build_executor(
            _resolve_database_password(database, provider), active_query_catalog
        )
    return RoutingSqlExecutor(executors)


def build_sales_publication_executor(
    config: AppConfig, *, slot_name: str = "sales_db"
) -> OracleSqlExecutor:
    if slot_name not in {"sales_db", "express_db"}:
        raise ValueError("unknown business publication slot")
    slot = config.databases[slot_name]
    if slot.driver != "oracle+oracledb" or not (
        slot.enabled and slot.is_complete and slot.readonly
    ):
        raise ValueError("business publication requires a configured read-only Oracle source")
    return _build_oracle_executor(
        _resolve_database_password(slot, EnvSecretProvider()), build_query_catalog(config)
    )


def _resolve_database_password(
    config: DatabaseSlotConfig, secret_provider: SecretProvider
) -> DatabaseSlotConfig:
    if not config.password:
        return config
    resolved = secret_provider.get(config.password)
    if resolved is None:
        return config
    return config.model_copy(update={"password": resolved})


def _build_executor(config: DatabaseSlotConfig, catalog: QueryCatalog) -> SqlExecutor:
    if config.driver == "oracle+oracledb":
        return _build_oracle_executor(config, catalog)
    return _build_mysql_executor(config)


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


def _build_oracle_executor(config: DatabaseSlotConfig, catalog: QueryCatalog) -> OracleSqlExecutor:
    if not config.readonly:
        raise RuntimeError("Oracle governed-query slots must be configured read-only")
    return OracleSqlExecutor(
        OracleConfig(
            host=config.host,
            port=config.port,
            user=config.user,
            password=config.password,
            database=config.database,
            service_name=config.service_name,
            sid=config.sid,
            dsn=config.dsn,
            pool_size=config.pool_size,
            query_timeout=config.query_timeout,
            connect_timeout=config.connect_timeout,
            require_non_root=config.require_non_root,
            oracle_client_lib_dir=config.oracle_client_lib_dir,
        ),
        catalog=catalog,
    )
