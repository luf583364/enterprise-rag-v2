"""Single source of configuration (cf. V1 config_loader, but typed via pydantic-settings).

Reads .env from the repo root. Feature flags default off; flip them per phase.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# repo root = enterprise-rag-v2/ (this file is apps/api/app/core/config.py)
_REPO_ROOT = Path(__file__).resolve().parents[4]


class FeatureFlags(BaseSettings):
    """V2 rollout flags. Old behavior is not removed until a flag's rollout completes."""

    model_config = SettingsConfigDict(
        env_prefix="FF_V2_", env_file=_REPO_ROOT / ".env", extra="ignore"
    )

    chat_api: bool = False
    context: bool = False
    table_facts: bool = False
    db: bool = False
    observability: bool = False
    ui: bool = False


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=_REPO_ROOT / ".env", extra="ignore")

    app_env: str = "dev"
    api_host: str = "127.0.0.1"
    api_port: int = 5100
    api_key: str = "change_me"
    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173"
    # Embedding defaults: owner decided cloud Zhipu/GLM primary, local ST fallback.
    embedding_zhipu_api_key: str = ""
    embedding_zhipu_model: str = "embedding-3"
    embedding_zhipu_base_url: str = "https://open.bigmodel.cn/api/paas/v4/embeddings"
    embedding_timeout_seconds: int = 60
    embedding_batch_size: int = 16
    embedding_local_model_name: str = ""
    embedding_local_device: str = "cpu"
    embedding_local_files_only: bool = True
    embedding_normalize: bool = True

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def flags(self) -> FeatureFlags:
        return FeatureFlags()


@lru_cache
def get_settings() -> Settings:
    return Settings()
