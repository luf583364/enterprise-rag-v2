from pathlib import Path

import yaml

from app.core.config_autofill import build_v1_compatible_defaults, merge_missing_config


def test_v1_autofill_builds_missing_v2_sections_without_copying_secrets(tmp_path: Path):
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    _write_yaml(
        config_dir / "api.yaml",
        {
            "api": {
                "host": "0.0.0.0",
                "port": 5000,
                "auth": {"api_key": "secret"},
                "upload": {
                    "allowed_extensions": [".pdf", ".doc", ".docx", ".xls", ".xlsx", ".txt"]
                },
            }
        },
    )
    _write_yaml(
        config_dir / "embedding.yaml",
        {
            "embedding": {
                "provider": "zhipu",
                "api_key_env": "EMBEDDING_API_KEY",
                "model": "embedding-3",
            }
        },
    )
    _write_yaml(
        config_dir / "llm.yaml",
        {
            "llm": {
                "provider": "glm",
                "fallback_provider": "ollama",
                "glm_api_key_env": "GLM_API_KEY",
                "glm_api_key": "secret",
            }
        },
    )
    _write_yaml(
        config_dir / "database.yaml",
        {
            "database": {
                "host": "127.0.0.1",
                "user": "root",
                "password": "secret",
                "database": "legacy",
                "port": 3307,
                "require_non_root": False,
            }
        },
    )

    defaults = build_v1_compatible_defaults(tmp_path)
    assert "router_lora" not in defaults

    assert defaults["app"]["port"] == 5000
    assert defaults["api"]["auth"]["api_key"] == "${API_KEY}"
    assert defaults["api"]["upload"]["allowed_extensions"] == [".pdf", ".docx", ".xlsx", ".txt"]
    assert defaults["embedding"]["zhipu"]["api_key"] == "${EMBEDDING_API_KEY}"
    assert defaults["llm"]["glm"]["api_key"] == "${GLM_API_KEY}"
    assert defaults["llm"]["glm"]["understanding_model"] == "glm-5.1"
    assert defaults["llm"]["glm"]["understanding_temperature"] == 0.0
    assert defaults["llm"]["glm"]["understanding_thinking_type"] == "disabled"
    assert defaults["databases"]["sales_db"]["driver"] == "oracle+oracledb"
    assert defaults["databases"]["sales_db"]["port"] == 1521
    assert defaults["databases"]["sales_db"]["user"] == "${SALES_DB_USER}"
    assert defaults["databases"]["sales_db"]["password"] == "${SALES_DB_PASSWORD}"
    assert defaults["databases"]["sales_db"]["service_name"] == "${SALES_DB_SERVICE_NAME}"
    assert defaults["databases"]["sales_db"]["require_non_root"] is True
    assert defaults["databases"]["express_db"]["user"] == "${EXPRESS_DB_USER}"


def test_merge_missing_config_does_not_override_owner_values():
    current = {"app": {"port": 5100}, "databases": {"business_db_1": {"enabled": True}}}
    defaults = {
        "app": {"port": 5000, "host": "0.0.0.0"},
        "databases": {"business_db_1": {"enabled": False, "port": 3306}},
    }

    merged = merge_missing_config(current, defaults)

    assert merged["app"]["port"] == 5100
    assert merged["app"]["host"] == "0.0.0.0"
    assert merged["databases"]["business_db_1"]["enabled"] is True
    assert merged["databases"]["business_db_1"]["port"] == 3306


def _write_yaml(path: Path, data: dict) -> None:
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
