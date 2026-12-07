from pathlib import Path

import yaml

from app.core import app_config
from app.core.app_config import get_app_config, load_app_config
from app.core.config import FeatureFlags, Settings
from app.application.data_services.database_source_catalog import database_query_source_bindings
from app.application.data_services.db_service import DbService
from app.domain.db.catalog import build_query_catalog
from app.domain.observability.sink import NullSink
from app.tests._configuration_surface_fixtures import application_config_surfaces
from app.tests._configuration_surface_fixtures import configuration_surface_path

_QUERY_POLICY_KEYS = {
    "single_fact",
    "parameter",
    "source",
    "method",
    "introduction",
    "comparison",
    "list",
    "table_aggregation",
    "summary",
    "analysis",
    "reason_risk",
    "unknown",
}


def test_example_config_has_two_database_slots_and_catalog(tmp_path: Path):
    config = load_app_config(tmp_path / "missing-local.yaml")

    assert {"sales_db", "express_db"} <= set(config.databases)
    assert config.databases["sales_db"].enabled is False
    assert config.databases["sales_db"].driver == "oracle+oracledb"
    assert config.databases["express_db"].driver == "oracle+oracledb"
    assert config.api["upload"]["max_size_mb"] == 50
    assert config.retrieval["retrieval_k"] == 10
    assert config.retrieval["reranker"]["shadow"] is False
    assert config.retrieval["query_rewrite"]["shadow"] is False
    assert "router_lora" not in type(config).model_fields
    assert config.governed_query.default_role == "system"
    assert config.goal_registry.registry_path == "config/goal_registry.example.yaml"
    assert config.governed_query.catalog
    assert all(item.db_slot in config.databases for item in config.governed_query.catalog)
    assert config.governed_query.catalog[0].sql.startswith("SELECT")
    assert "OR_ORDER.ORDERSTATE" in config.enum_labels


def test_runtime_config_merges_example_and_expands_env(tmp_path: Path, monkeypatch):
    config_path = tmp_path / "application.local.yaml"
    config_path.write_text(
        """
databases:
  sales_db:
    enabled: true
    driver: oracle+oracledb
    host: ${TEST_DB_HOST}
    service_name: business
    user: readonly
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("TEST_DB_HOST", "127.0.0.1")
    monkeypatch.setenv("V2_CONFIG_FILE", str(config_path))
    get_app_config.cache_clear()

    try:
        config = get_app_config()
        assert config.databases["sales_db"].enabled is True
        assert config.databases["sales_db"].host == "127.0.0.1"
        assert "express_db" in config.databases
    finally:
        get_app_config.cache_clear()


def test_runtime_config_expands_dotenv_values(tmp_path: Path, monkeypatch):
    config_path = tmp_path / "application.local.yaml"
    dotenv_path = tmp_path / ".env"
    config_path.write_text(
        """
databases:
  sales_db:
    enabled: true
    driver: oracle+oracledb
    host: 127.0.0.1
    port: 1521
    service_name: ORCLPDB1
    user: ${SALES_DB_USER}
    password: ${SALES_DB_PASSWORD}
""",
        encoding="utf-8",
    )
    dotenv_path.write_text(
        "SALES_DB_USER=readonly\nSALES_DB_PASSWORD=secret\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("SALES_DB_USER", raising=False)
    monkeypatch.delenv("SALES_DB_PASSWORD", raising=False)
    monkeypatch.setattr(app_config, "_DOTENV", dotenv_path)

    config = load_app_config(config_path)

    assert config.databases["sales_db"].user == "readonly"
    assert config.databases["sales_db"].password == "secret"


def test_local_empty_query_catalog_replaces_example_without_db_service_fallback(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """An enabled capability cannot execute candidates excluded from the allowlist."""
    example_path = tmp_path / "application.example.yaml"
    local_path = tmp_path / "application.local.yaml"
    candidates = (
        ("sales_order_detail", "sales_order", "order_no", "查询订单 RD12345678"),
        ("express_order_detail", "express_order", "express_no", "查询运单 EP12345678"),
        ("express_by_sales_order", "express_by_order", "order_no", "订单 RD12345678 的物流"),
        ("express_by_driver", "express_by_driver", "driver_name", "查询司机张三的运单"),
    )
    example_path.write_text(
        yaml.safe_dump(
            {
                "databases": {"synthetic_db": {}},
                "governed_query": {
                    "catalog": [
                        {
                            "id": query_id,
                            "query_type": query_type,
                            "db_slot": "synthetic_db",
                            "required_slots": [parameter],
                            "result_fields": ["ORDERNUM"],
                            "sql": f"SELECT ORDERNUM FROM SYNTHETIC_ORDERS WHERE LOOKUP_KEY = :{parameter}",
                        }
                        for query_id, query_type, parameter, _ in candidates
                    ]
                },
            }
        ),
        encoding="utf-8",
    )
    local_path.write_text("governed_query:\n  catalog: []\n", encoding="utf-8")
    monkeypatch.setattr(app_config, "_EXAMPLE_CONFIG", example_path)
    monkeypatch.setattr(app_config, "_DOTENV", tmp_path / "missing.env")
    assert len(build_query_catalog(load_app_config(tmp_path / "missing-local.yaml")).all()) == 4

    config = load_app_config(local_path)
    catalog = build_query_catalog(config)
    assert config.governed_query.catalog == [] and catalog.all() == []
    assert database_query_source_bindings(catalog) == {}

    class ForbiddenSqlExecutor:
        def execute(self, _query):
            raise AssertionError("an excluded catalog candidate must never execute SQL")

    class RecordingAuditSink(NullSink):
        def __init__(self):
            self.records = []

        def record_audit(self, record):
            self.records.append(record)

    sink = RecordingAuditSink()
    service = DbService(
        ForbiddenSqlExecutor(),
        catalog=catalog,
        driver_waybill_lookup_enabled=True,
        observability_sink=sink,
    )
    for _, _, _, query in candidates:
        result = service.query(query)
        assert result.rows == [] and result.warnings == ["query_not_registered"]
    assert len(sink.records) == 4
    assert all(record.outcome == "denied" for record in sink.records)


def test_answer_budget_config_blocks_are_directly_readable(monkeypatch) -> None:
    monkeypatch.delenv("V2_CONFIG_FILE", raising=False)
    get_app_config.cache_clear()

    try:
        config = get_app_config()
        assert config.context["max_context_tokens"] == 16000
        assert config.generation["hard_max_tokens"] == 16384
        assert config.working_memory["max_effective_turns"] == 5
        assert config.query_policy["single_fact"]["candidate_k"] == 15
        assert config.query_policy["analysis"]["max_output_tokens"] == 8192
        assert config.answer_strategy["map_reduce_enabled"] is False
    finally:
        get_app_config.cache_clear()


def test_example_and_local_query_policy_keys_match() -> None:
    root = Path(__file__).resolve().parents[4]
    documents = []
    for path in application_config_surfaces(root):
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert isinstance(document, dict)
        documents.append(document)

    for document in documents:
        assert set(document["query_policy"]) == _QUERY_POLICY_KEYS
        for block in ("context", "generation", "working_memory", "query_policy", "answer_strategy"):
            assert document[block] == documents[0][block]


def test_resource_authorization_v2_flag_defaults_off_and_configuration_surfaces_match(
    monkeypatch,
) -> None:
    root = Path(__file__).resolve().parents[4]
    monkeypatch.delenv("FF_V2_RESOURCE_AUTHORIZATION_V2", raising=False)
    monkeypatch.delenv("FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE", raising=False)
    assert FeatureFlags(_env_file=None).resource_authorization_v2 is False
    monkeypatch.setenv("FF_V2_RESOURCE_AUTHORIZATION_V2", "true")
    assert FeatureFlags(_env_file=None).resource_authorization_v2 is True

    assert "FF_V2_RESOURCE_AUTHORIZATION_V2=false" in (root / ".env.example").read_text(
        encoding="utf-8"
    )
    example = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )
    local = yaml.safe_load(
        (configuration_surface_path(root, "apps/api/config/application.local.yaml")).read_text(
            encoding="utf-8"
        )
    )
    assert example["feature_flags"]["resource_authorization_v2"] is False
    assert local["feature_flags"]["resource_authorization_v2"] is True


def test_settings_flags_are_cached_per_settings_instance() -> None:
    settings = Settings(_env_file=None)

    assert settings.flags is settings.flags
