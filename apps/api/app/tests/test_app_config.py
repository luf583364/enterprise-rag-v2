from pathlib import Path

import yaml

from app.core import app_config
from app.core.app_config import get_app_config, load_app_config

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
    assert config.router_lora["router_lora_shadow"] is True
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
    config_dir = Path(__file__).resolve().parents[2] / "config"
    documents = []
    for name in ("application.example.yaml", "application.local.yaml"):
        document = yaml.safe_load((config_dir / name).read_text(encoding="utf-8"))
        assert isinstance(document, dict)
        documents.append(document)

    assert set(documents[0]["query_policy"]) == _QUERY_POLICY_KEYS
    assert set(documents[1]["query_policy"]) == _QUERY_POLICY_KEYS
    assert set(documents[0]["query_policy"]) == set(documents[1]["query_policy"])
    for block in ("context", "generation", "working_memory", "query_policy", "answer_strategy"):
        assert documents[0][block] == documents[1][block]
