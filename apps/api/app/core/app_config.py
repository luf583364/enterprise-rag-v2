"""Unified application configuration loaded from YAML.

The committed example is safe and contains no secrets. Runtime can provide
`apps/api/config/application.local.yaml` or point `V2_CONFIG_FILE` to an
externally managed config file.
"""

from __future__ import annotations

import hashlib
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr

_REPO_ROOT = Path(__file__).resolve().parents[4]
_API_CONFIG_DIR = _REPO_ROOT / "apps" / "api" / "config"
_EXAMPLE_CONFIG = _API_CONFIG_DIR / "application.example.yaml"
_LOCAL_CONFIG = _API_CONFIG_DIR / "application.local.yaml"
_DOTENV = _REPO_ROOT / ".env"
_ENV_PATTERN = re.compile(r"\$\{([A-Z0-9_]+)\}")


class DatabaseSlotConfig(BaseModel):
    enabled: bool = False
    driver: Literal["mysql+pymysql", "oracle+oracledb"] = "mysql+pymysql"
    host: str = ""
    port: int = 3306
    database: str = ""
    service_name: str = ""
    sid: str = ""
    dsn: str = ""
    user: str = ""
    password: str = ""
    charset: str = "utf8mb4"
    pool_size: int = 5
    query_timeout: int = 60
    connect_timeout: int = 5
    read_timeout: int = 30
    write_timeout: int = 30
    require_non_root: bool = True
    readonly: bool = True
    oracle_client_lib_dir: str = ""

    @property
    def is_complete(self) -> bool:
        if self.driver == "oracle+oracledb":
            return bool(
                self.user
                and (self.dsn or (self.host and (self.service_name or self.sid or self.database)))
            )
        return bool(self.host and self.user and self.database)


class QueryCatalogItemConfig(BaseModel):
    id: str
    query_type: str
    db_slot: str
    description: str = ""
    required_slots: list[str] = Field(default_factory=list)
    optional_slots: list[str] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=list)
    max_rows: int = 20
    sql: str
    result_fields: list[str] = Field(default_factory=list)
    sensitive_fields: list[str] = Field(default_factory=list)
    row_filters: dict[str, str] = Field(default_factory=dict)
    role_fields: dict[str, list[str]] = Field(default_factory=dict)
    presentation_title: str = ""
    field_labels: dict[str, str] = Field(default_factory=dict)
    field_formats: dict[str, Literal["text", "date", "datetime", "decimal_2"]] = Field(
        default_factory=dict
    )


class GovernedQueryConfig(BaseModel):
    default_role: str = "system"
    catalog: list[QueryCatalogItemConfig] = Field(default_factory=list)


class GoalRegistryConfig(BaseModel):
    """Location of the customer-agnostic semantic Goal registry."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    registry_path: str = "config/goal_registry.example.yaml"


class AppConfig(BaseModel):
    _source_file_hashes: dict[str, str] = PrivateAttr(default_factory=dict)
    version: int = 1
    app: dict[str, Any] = Field(default_factory=dict)
    api: dict[str, Any] = Field(default_factory=dict)
    feature_flags: dict[str, bool | Literal["legacy", "shadow", "enforce"]] = Field(
        default_factory=dict
    )
    persistence: dict[str, Any] = Field(default_factory=dict)
    analytics: dict[str, Any] = Field(default_factory=dict)
    workspace_routing: dict[str, Any] = Field(default_factory=dict)
    embedding: dict[str, Any] = Field(default_factory=dict)
    llm: dict[str, Any] = Field(default_factory=dict)
    retrieval: dict[str, Any] = Field(default_factory=dict)
    vectorstore: dict[str, Any] = Field(default_factory=dict)
    knowledge_admin: dict[str, Any] = Field(default_factory=dict)
    intent: dict[str, Any] = Field(default_factory=dict)
    docs: dict[str, Any] = Field(default_factory=dict)
    context: dict[str, Any] = Field(default_factory=dict)
    generation: dict[str, Any] = Field(default_factory=dict)
    working_memory: dict[str, Any] = Field(default_factory=dict)
    query_policy: dict[str, Any] = Field(default_factory=dict)
    answer_strategy: dict[str, Any] = Field(default_factory=dict)
    execution_evidence_shadow: dict[str, Any] = Field(default_factory=dict)
    agent_run: dict[str, Any] = Field(default_factory=dict)
    goal_registry: GoalRegistryConfig = Field(default_factory=GoalRegistryConfig)
    databases: dict[str, DatabaseSlotConfig] = Field(default_factory=dict)
    enum_labels: dict[str, dict[str, str]] = Field(default_factory=dict)
    governed_query: GovernedQueryConfig = Field(default_factory=GovernedQueryConfig)


def load_app_config(path: Path | str | None = None) -> AppConfig:
    source_hashes: dict[str, str] = {}
    data = _read_yaml(_EXAMPLE_CONFIG, source_hashes)
    override = Path(path) if path else _runtime_config_path()
    if override and override.exists():
        data = _deep_merge(data, _read_yaml(override, source_hashes))
    config = AppConfig.model_validate(_expand_env(data, _env_values()))
    config._source_file_hashes = source_hashes
    return config


@lru_cache
def get_app_config() -> AppConfig:
    return load_app_config()


def _runtime_config_path() -> Path | None:
    explicit = os.getenv("V2_CONFIG_FILE", "").strip()
    if explicit:
        return Path(explicit)
    return _LOCAL_CONFIG if _LOCAL_CONFIG.exists() else None


def _read_yaml(path: Path, source_hashes: dict[str, str]) -> dict[str, Any]:
    if not path.exists():
        return {}
    content = path.read_bytes()
    data = yaml.safe_load(content.decode("utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"config root must be a mapping: {path}")
    source_hashes[str(path.resolve())] = hashlib.sha256(content).hexdigest()
    return data


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _env_values() -> dict[str, str]:
    values = {
        key: str(value)
        for key, value in dotenv_values(_DOTENV).items()
        if key and value is not None
    }
    values.update(os.environ)
    return values


def _expand_env(value: Any, env: dict[str, str]) -> Any:
    if isinstance(value, dict):
        return {key: _expand_env(item, env) for key, item in value.items()}
    if isinstance(value, list):
        return [_expand_env(item, env) for item in value]
    if isinstance(value, str):
        return _ENV_PATTERN.sub(lambda match: env.get(match.group(1), ""), value)
    return value
