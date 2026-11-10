from unittest.mock import Mock

import pytest

from app.application.data_services.database_source_catalog import with_database_query_sources
from app.application.data_services.db_service import DbService
from app.core.app_config import DatabaseSlotConfig
from app.core.config import Settings
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.db.catalog import build_query_catalog
from app.domain.db.sql_builder import SqlQuery
from app.infrastructure.db.factory import build_sql_executor
from app.tests.audit_fakes import RecordingAuditSink
from app.tests.test_db_catalog_policy import _config_with_catalog, _order_catalog_item


def _config():
    config = _config_with_catalog(_order_catalog_item())
    return config.model_copy(
        update={
            "databases": {
                "sales_db": DatabaseSlotConfig(
                    enabled=True,
                    readonly=True,
                    driver="mysql+pymysql",
                    host="synthetic",
                    user="reader",
                    database="sales",
                )
            }
        }
    )


def test_readonly_declaration_cannot_enable_an_unqualified_mysql_adapter(monkeypatch):
    config = _config()
    catalog = build_query_catalog(config)
    registry = with_database_query_sources(AgentRunRegistry(), catalog, config.databases)
    assert registry.enabled_source("sales_db") is None
    assert registry.sources[0].status == "disabled"
    mysql = Mock(side_effect=AssertionError("unqualified driver must not even be constructed"))
    monkeypatch.setattr("app.infrastructure.db.factory._build_mysql_executor", mysql)
    monkeypatch.setenv("FF_V2_ENTERPRISE_RESOURCE_AUTHORIZATION_V1", "true")
    monkeypatch.setenv("FF_V2_RESOURCE_AUTHORIZATION_V2", "true")
    monkeypatch.setenv("FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE", "enforce")
    settings = Settings(app_env="dev", _env_file=None)
    executor = build_sql_executor(settings, config, query_catalog=catalog)
    sink = RecordingAuditSink()
    result = DbService(executor, catalog=catalog, observability_sink=sink).query(
        "订单 RD0792504250068 详情", role="system"
    )
    assert not result.rows and result.warnings == ["governed_database_executor_unavailable"]
    assert len(sink.records) == 1 and sink.records[0].outcome == "error"
    mysql.assert_not_called()


@pytest.mark.parametrize("enabled", [False, True])
def test_oracle_registration_remains_executable_only_when_configured(enabled):
    config = _config().model_copy(
        update={
            "databases": {
                "sales_db": DatabaseSlotConfig(
                    enabled=enabled,
                    readonly=True,
                    driver="oracle+oracledb",
                    host="synthetic",
                    user="reader",
                    service_name="sales",
                )
            }
        }
    )
    registry = with_database_query_sources(
        AgentRunRegistry(), build_query_catalog(config), config.databases
    )
    assert (registry.enabled_source("sales_db") is not None) == enabled


def test_flag_off_retains_the_explicit_legacy_mysql_compatibility_adapter(monkeypatch):
    mysql = Mock(return_value=Mock(execute=Mock(return_value=[["legacy-only"]])))
    monkeypatch.setattr("app.infrastructure.db.factory._build_mysql_executor", mysql)
    monkeypatch.setenv("FF_V2_ENTERPRISE_RESOURCE_AUTHORIZATION_V1", "false")
    settings = Settings(app_env="dev", _env_file=None)
    executor = build_sql_executor(settings, _config())
    assert executor.execute(SqlQuery(sql="SELECT 1", db_slot="sales_db")) == [["legacy-only"]]
    mysql.assert_called_once()
