import pytest

from app.core.app_config import AppConfig, DatabaseSlotConfig
from app.core.config import Settings
from app.domain.db.executor import (
    DatabaseSlotNotConfigured,
    RoutingSqlExecutor,
    UnavailableGovernedSqlExecutor,
    has_precise_datetime_support,
)
from app.domain.db.catalog import QueryCatalog
from app.domain.db.sql_builder import SqlQuery
from app.infrastructure.db.factory import build_sql_executor


def test_db_factory_uses_only_unified_config_slots():
    settings = Settings(app_env="dev")
    config = AppConfig(
        databases={
            "business_db_1": DatabaseSlotConfig(enabled=False),
            "business_db_2": DatabaseSlotConfig(enabled=False),
        }
    )

    executor = build_sql_executor(settings, config)

    assert isinstance(executor, RoutingSqlExecutor)
    query = SqlQuery(sql="SELECT 1", db_slot="business_db_1", query_type="order_info")
    try:
        executor.execute(query)
    except DatabaseSlotNotConfigured as exc:
        assert exc.code == "db_slot_not_configured"
    else:  # pragma: no cover
        raise AssertionError("unconfigured db slot should be rejected")


def test_db_factory_test_env_uses_in_memory_executor():
    settings = Settings(app_env="test")
    config = AppConfig(
        databases={
            "future_db": DatabaseSlotConfig(
                enabled=True,
                host="127.0.0.1",
                database="future",
                user="readonly",
            )
        }
    )
    executor = build_sql_executor(settings, config)
    query = SqlQuery(
        sql="SELECT order_no FROM orders WHERE order_no=%s",
        params=("RD0792504250068",),
        db_slot="future_db",
        query_type="order_info",
    )

    assert executor.execute(query) == []


def test_db_factory_routes_oracle_slot_by_driver(monkeypatch):
    created = []

    class _FakeOracleExecutor:
        def execute(self, _query):
            return [["ok"]]

    def fake_build_oracle(config, catalog):
        created.append((config, catalog))
        return _FakeOracleExecutor()

    monkeypatch.setattr("app.infrastructure.db.factory._build_oracle_executor", fake_build_oracle)
    settings = Settings(app_env="dev")
    config = AppConfig(
        databases={
            "business_db_1": DatabaseSlotConfig(
                enabled=True,
                driver="oracle+oracledb",
                host="127.0.0.1",
                port=1521,
                service_name="ORCLPDB1",
                user="readonly",
            )
        }
    )

    executor = build_sql_executor(settings, config)
    query = SqlQuery(sql="SELECT 1 FROM dual", db_slot="business_db_1", query_type="order_info")

    assert executor.execute(query) == [["ok"]]
    assert created and created[0][0].driver == "oracle+oracledb"
    assert created[0][1].all() == []


def test_db_factory_injects_the_exact_server_owned_query_catalog(monkeypatch) -> None:
    created = []

    class _FakeOracleExecutor:
        def execute(self, _query):
            return []

    def fake_build_oracle(config, catalog):
        created.append((config, catalog))
        return _FakeOracleExecutor()

    monkeypatch.setattr("app.infrastructure.db.factory._build_oracle_executor", fake_build_oracle)
    catalog = QueryCatalog([])
    config = AppConfig(
        databases={
            "sales_db": DatabaseSlotConfig(
                enabled=True,
                driver="oracle+oracledb",
                host="127.0.0.1",
                service_name="ORCLPDB1",
                user="readonly",
            )
        }
    )

    build_sql_executor(Settings(app_env="dev"), config, query_catalog=catalog)

    assert created[0][1] is catalog

    settings = Settings(app_env="dev")
    provider_settings = settings.model_copy(
        update={"flags": settings.flags.model_copy(update={"sales_provider_v1": True})}
    )
    provider_executor = build_sql_executor(provider_settings, config, query_catalog=catalog)
    assert len(created) == 1
    with pytest.raises(DatabaseSlotNotConfigured):
        provider_executor.readonly_metadata_connection("sales_db")


def test_db_factory_rejects_oracle_slot_not_declared_readonly() -> None:
    settings = Settings(app_env="dev")
    config = AppConfig(
        databases={
            "business_db_1": DatabaseSlotConfig(
                enabled=True,
                driver="oracle+oracledb",
                host="127.0.0.1",
                port=1521,
                service_name="ORCLPDB1",
                user="readonly",
                readonly=False,
            )
        }
    )

    with pytest.raises(RuntimeError, match="configured read-only"):
        build_sql_executor(settings, config)


@pytest.mark.parametrize("capability", [True, False, None, 1, "true"])
def test_precise_datetime_capability_is_bound_to_selected_slot(capability) -> None:
    class Connector:
        supports_timezone_aware_datetime_parameters = capability

        def execute(self, query, **kwargs):
            raise AssertionError("capability discovery must not execute SQL")

    executor = RoutingSqlExecutor(
        {"selected": Connector(), "unavailable": UnavailableGovernedSqlExecutor()}
    )

    assert has_precise_datetime_support(executor, "selected") is (capability is True)
    assert has_precise_datetime_support(executor, "unavailable") is False
    assert has_precise_datetime_support(executor, "missing") is False
    assert has_precise_datetime_support(RoutingSqlExecutor({}), "selected") is False
