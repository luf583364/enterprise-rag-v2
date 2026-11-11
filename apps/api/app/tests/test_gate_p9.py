"""P9 gate: DB governance hardening.

Contract pins stay green; placeholder acceptance specs are replaced with real
flows per the 2026-07-02 ruling.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.tests.audit_fakes import RecordingAuditSink

client = TestClient(app)

API_KEY_HEADERS = {"X-API-Key": "test-key-123456"}


def _admin_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FF_V2_UI", "true")
    monkeypatch.setenv("API_KEY", "test-key-123456")
    from app.core import config

    config.get_settings.cache_clear()


# --- contract pins (keep green throughout) -----------------------------------


def test_env_secret_provider_locked(monkeypatch: pytest.MonkeyPatch) -> None:
    """The working default: env-backed, empty-string counts as absent."""
    from app.infrastructure.secrets import EnvSecretProvider, SecretProvider

    provider = EnvSecretProvider()
    assert isinstance(provider, SecretProvider)
    monkeypatch.setenv("P9_GATE_SECRET", "s3cret-value")
    assert provider.get("P9_GATE_SECRET") == "s3cret-value"
    monkeypatch.setenv("P9_GATE_SECRET", "   ")
    assert provider.get("P9_GATE_SECRET") is None
    assert provider.get("P9_GATE_SECRET_MISSING") is None


def test_datasources_no_secret_leak_locked(monkeypatch: pytest.MonkeyPatch) -> None:
    """P4 behavior that P9 must preserve: masked hosts, zero secret material."""
    _admin_env(monkeypatch)
    response = client.get("/api/admin/datasources", headers=API_KEY_HEADERS)
    assert response.status_code == 200
    assert "password" not in json.dumps(response.json()).lower()


# --- acceptance spec ----------------------------------------------------------


def test_p9_1_db_password_resolved_via_secret_provider() -> None:
    """DB factory resolves password through SecretProvider, with fallback to
    the current config value when the provider returns None."""
    from app.core.app_config import AppConfig, DatabaseSlotConfig
    from app.core.config import Settings
    from app.infrastructure.db.factory import build_sql_executor

    captured: list[DatabaseSlotConfig] = []

    class _Provider:
        def __init__(self, value: str | None) -> None:
            self.value = value

        def get(self, name: str) -> str | None:
            assert name == "SALES_DB_PASSWORD_SECRET"
            return self.value

    class _Executor:
        def execute(self, _query):
            return []

    def fake_build_mysql(config: DatabaseSlotConfig):
        captured.append(config)
        return _Executor()

    import app.infrastructure.db.factory as factory

    original = factory._build_mysql_executor
    factory._build_mysql_executor = fake_build_mysql
    try:
        db_config = AppConfig(
            databases={
                "sales_db": DatabaseSlotConfig(
                    enabled=True,
                    host="127.0.0.1",
                    database="sales",
                    user="readonly",
                    password="SALES_DB_PASSWORD_SECRET",
                )
            }
        )
        build_sql_executor(
            Settings(app_env="dev"),
            db_config,
            secret_provider=_Provider("resolved-from-provider"),
        )
        assert captured[-1].password == "resolved-from-provider"

        build_sql_executor(
            Settings(app_env="dev"),
            db_config,
            secret_provider=_Provider(None),
        )
        assert captured[-1].password == "SALES_DB_PASSWORD_SECRET"
    finally:
        factory._build_mysql_executor = original


def test_p9_2_row_filter_injected_per_role_and_validated() -> None:
    """Role-specific row filters are validated like catalog SQL, bound as
    parameters, ANDed into the query, and default-empty keeps SQL unchanged."""
    from app.application.data_services.db_service import DbService
    from app.domain.db.catalog import build_query_catalog

    catalog = build_query_catalog(
        _config(_catalog_item(row_filters={"sales": "TENANT_ORDER = :order_no"}))
    )
    executor = _CapturingExecutor([["RD0792504250068", "east"]])
    service = DbService(executor, catalog=catalog, observability_sink=RecordingAuditSink())

    result = service.query("order RD0792504250068 detail", role="sales")

    assert result.rows == [["RD0792504250068", "east"]]
    assert "TENANT_ORDER = %s" in executor.queries[-1].sql
    assert " AND " in executor.queries[-1].sql
    assert executor.queries[-1].params == ("RD0792504250068", "RD0792504250068")

    executor = _CapturingExecutor([["RD0792504250068", "east"]])
    DbService(executor, catalog=catalog, observability_sink=RecordingAuditSink()).query(
        "order RD0792504250068 detail", role="system"
    )
    assert executor.queries[-1].sql == ("SELECT ORDERNUM, REGION FROM ORDERS WHERE ORDERNUM = %s")
    assert executor.queries[-1].params == ("RD0792504250068",)

    invalids = [
        _catalog_item(row_filters={"sales": "REGION = :order_no;"}),
        _catalog_item(row_filters={"sales": "REGION IN (DELETE FROM audit_log)"}),
        _catalog_item(row_filters={"sales": "REGION = :undeclared"}),
    ]
    for invalid in invalids:
        with pytest.raises(ValueError):
            build_query_catalog(_config(invalid))


def test_p9_3_role_field_matrix_prunes_columns() -> None:
    """Configured role_fields prune columns; unconfigured roles keep current
    behavior; unknown fields fail at catalog build."""
    from app.application.data_services.db_service import DbService
    from app.domain.db.catalog import build_query_catalog
    from app.domain.db.executor import InMemorySqlExecutor

    catalog = build_query_catalog(_config(_catalog_item(role_fields={"logistics": ["ORDERNUM"]})))
    executor = InMemorySqlExecutor(
        {("sales_order", "RD0792504250068"): [["RD0792504250068", "east"]]}
    )
    service = DbService(executor, catalog=catalog, observability_sink=RecordingAuditSink())

    logistics = service.query("order RD0792504250068 detail", role="logistics")
    assert logistics.columns == ["ORDERNUM"]
    assert logistics.rows == [["RD0792504250068"]]

    system = service.query("order RD0792504250068 detail", role="system")
    assert system.columns == ["ORDERNUM", "REGION"]
    assert system.rows == [["RD0792504250068", "east"]]

    with pytest.raises(ValueError, match="role_fields"):
        build_query_catalog(
            _config(_catalog_item(role_fields={"logistics": ["ORDERNUM", "NOT_A_FIELD"]}))
        )


def test_p9_4_denied_audit_visible_before_return(tmp_path) -> None:
    """With outbox and a broken sink, policy-denied audit is durable in outbox
    before query() returns."""
    from app.application.data_services.db_service import DbService
    from app.core.app_config import QueryCatalogItemConfig
    from app.domain.db.catalog import build_query_catalog
    from app.domain.db.executor import InMemorySqlExecutor
    from app.infrastructure.observability.outbox import SqliteOutboxStore
    from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory

    engine = make_engine(f"sqlite:///{tmp_path / 'state.db'}")
    init_db(engine)
    outbox = SqliteOutboxStore(make_session_factory(engine))
    service = DbService(
        InMemorySqlExecutor({}),
        catalog=build_query_catalog(
            _config(
                QueryCatalogItemConfig(
                    id="admin_only",
                    query_type="sales_order",
                    db_slot="sales_db",
                    required_slots=["order_no"],
                    roles=["admin"],
                    sql="SELECT ORDERNUM FROM ORDERS WHERE ORDERNUM = :order_no",
                    result_fields=["ORDERNUM"],
                )
            )
        ),
        default_role="sales",
        observability_sink=_BrokenSink(),
        outbox=outbox,
    )

    result = service.query("order RD0792504250068 detail")

    assert result.warnings == ["access_denied"]
    pending = outbox.pending()
    assert len(pending) == 1
    assert pending[0]["kind"] == "audit"
    assert pending[0]["attempts"] == 1
    assert pending[0]["payload"]["outcome"] == "denied"
    assert pending[0]["payload"]["reason"] == "access_denied"


def _config(item):
    from app.core.app_config import AppConfig, GovernedQueryConfig

    return AppConfig(governed_query=GovernedQueryConfig(catalog=[item]))


def _catalog_item(**overrides: Any):
    from app.core.app_config import QueryCatalogItemConfig

    data = {
        "id": "sales_order_detail",
        "query_type": "sales_order",
        "db_slot": "sales_db",
        "required_slots": ["order_no"],
        "optional_slots": [],
        "roles": ["system", "sales", "logistics"],
        "sql": "SELECT ORDERNUM, REGION FROM ORDERS WHERE ORDERNUM = :order_no",
        "result_fields": ["ORDERNUM", "REGION"],
    }
    data.update(overrides)
    return QueryCatalogItemConfig(**data)


class _CapturingExecutor:
    def __init__(self, rows: list[list]) -> None:
        self.rows = rows
        self.queries = []

    def execute(self, query):
        self.queries.append(query)
        return self.rows


class _BrokenSink:
    def record_audit(self, _record):
        raise OSError("sink unavailable")
