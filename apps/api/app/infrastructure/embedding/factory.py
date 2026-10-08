"""Build embedding providers from the unified V2 application config."""

from __future__ import annotations

from app.core.app_config import AppConfig, get_app_config
from app.core.config import Settings
from app.infrastructure.embedding.base import EmbeddingProvider
from app.infrastructure.llm.model_runtime_scope import PurposeEmbeddingProxy
from app.infrastructure.embedding.providers import (
    FallbackEmbeddingProvider,
    SentenceTransformerConfig,
    SentenceTransformerEmbeddingProvider,
    ZhipuEmbeddingConfig,
    ZhipuEmbeddingProvider,
)


def build_embedding_provider(
    settings: Settings, app_config: AppConfig | None = None
) -> EmbeddingProvider | None:
    legacy = _build_legacy_provider(settings, app_config)
    if settings.flags.network_modes_v1:
        return PurposeEmbeddingProxy(legacy)
    return legacy


def _build_legacy_provider(
    settings: Settings, app_config: AppConfig | None = None
) -> EmbeddingProvider | None:
    """Return cloud-primary/local-fallback provider when configured."""

    if settings.app_env == "test":
        return None
    cfg = (app_config or get_app_config()).embedding
    provider_order = [str(item).lower() for item in cfg.get("provider_order", [])]
    primary = _build_zhipu(cfg.get("zhipu", {})) if "zhipu" in provider_order else None
    fallback = (
        _build_local(cfg.get("sentence_transformer", {}))
        if "sentence_transformer" in provider_order
        else None
    )
    allow_fallback = bool(cfg.get("allow_fallback", True))
    if not allow_fallback:
        if provider_order and provider_order[0] == "zhipu":
            return primary
        if provider_order and provider_order[0] == "sentence_transformer":
            return fallback
    if primary and fallback and allow_fallback:
        return FallbackEmbeddingProvider(primary, fallback)
    return primary or fallback


def _build_zhipu(cfg: dict) -> EmbeddingProvider | None:
    api_key = str(cfg.get("api_key") or "").strip()
    if not api_key:
        return None
    return ZhipuEmbeddingProvider(
        ZhipuEmbeddingConfig(
            api_key=api_key,
            model=str(cfg.get("model") or "embedding-3"),
            base_url=str(cfg.get("base_url") or "https://open.bigmodel.cn/api/paas/v4/embeddings"),
            timeout_seconds=int(cfg.get("timeout_seconds") or 60),
            batch_size=int(cfg.get("batch_size") or 16),
        )
    )


def _build_local(cfg: dict) -> EmbeddingProvider | None:
    model_name = str(cfg.get("model_name") or "").strip()
    if not model_name:
        return None
    return SentenceTransformerEmbeddingProvider(
        SentenceTransformerConfig(
            model_name=model_name,
            device=str(cfg.get("device") or "cpu"),
            normalize_embeddings=bool(cfg.get("normalize", True)),
            local_files_only=bool(cfg.get("local_files_only", True)),
        )
    )
