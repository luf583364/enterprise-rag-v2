from pathlib import Path

from app.core.app_config import get_app_config, load_app_config


def test_example_config_has_two_database_slots_and_catalog():
    config = load_app_config()

    assert {"business_db_1", "business_db_2"} <= set(config.databases)
    assert config.databases["business_db_1"].enabled is False
    assert config.api["upload"]["max_size_mb"] == 50
    assert config.retrieval["retrieval_k"] == 10
    assert config.router_lora["router_lora_shadow"] is True
    assert config.governed_query.catalog
    assert all(item.db_slot in config.databases for item in config.governed_query.catalog)


def test_runtime_config_merges_example_and_expands_env(tmp_path: Path, monkeypatch):
    config_path = tmp_path / "application.local.yaml"
    config_path.write_text(
        """
databases:
  business_db_1:
    enabled: true
    host: ${TEST_DB_HOST}
    database: business
    user: readonly
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("TEST_DB_HOST", "127.0.0.1")
    monkeypatch.setenv("V2_CONFIG_FILE", str(config_path))
    get_app_config.cache_clear()

    try:
        config = get_app_config()
        assert config.databases["business_db_1"].enabled is True
        assert config.databases["business_db_1"].host == "127.0.0.1"
        assert "business_db_2" in config.databases
    finally:
        get_app_config.cache_clear()
