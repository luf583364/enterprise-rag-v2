"""Build embedding providers from Settings."""

from __future__ import annotations

from app.core.config import Settings
from app.infrastructure.embedding.base import EmbeddingProvider
from app.infrastructure.embedding.providers import (
    FallbackEmbeddingProvider,
    SentenceTransformerConfig,
    SentenceTransformerEmbeddingProvider,
    ZhipuEmbeddingConfig,
    ZhipuEmbeddingProvider,
)
from app.infrastructure.v1_config import env_or_v1, load_v1_section


def build_embedding_provider(settings: Settings) -> EmbeddingProvider | None:
    """Return cloud-primary/local-fallback provider when configured.

    Missing config returns ``None`` so dev/tests can keep using the deterministic
    lexical store. Production should set at least ``embedding_zhipu_api_key``;
    ``embedding_local_model_name`` enables the local fallback.
    """

    if settings.app_env == "test":
        return None
    v1_config = load_v1_section("embedding.yaml", "embedding")
    primary = _build_zhipu(settings, v1_config)
    fallback = _build_local(settings, v1_config)
    if primary and fallback:
        return FallbackEmbeddingProvider(primary, fallback)
    return primary or fallback


def _build_zhipu(settings: Settings, v1_config: dict) -> EmbeddingProvider | None:
    api_key_env = str(v1_config.get("api_key_env") or "EMBEDDING_API_KEY")
    api_key = settings.embedding_zhipu_api_key.strip() or env_or_v1(
        api_key_env, str(v1_config.get("api_key") or "")
    )
    if not api_key:
        return None
    return ZhipuEmbeddingProvider(
        ZhipuEmbeddingConfig(
            api_key=api_key,
            model=str(v1_config.get("model") or settings.embedding_zhipu_model),
            base_url=str(v1_config.get("base_url") or settings.embedding_zhipu_base_url),
            timeout_seconds=int(v1_config.get("timeout") or settings.embedding_timeout_seconds),
            batch_size=int(v1_config.get("batch_size") or settings.embedding_batch_size),
        )
    )


def _build_local(settings: Settings, v1_config: dict) -> EmbeddingProvider | None:
    model_name = (
        settings.embedding_local_model_name.strip()
        or str(v1_config.get("local_model_path") or "").strip()
    )
    if not model_name:
        return None
    return SentenceTransformerEmbeddingProvider(
        SentenceTransformerConfig(
            model_name=model_name,
            device=str(v1_config.get("device") or settings.embedding_local_device),
            normalize_embeddings=bool(
                v1_config.get("normalize_embeddings", settings.embedding_normalize)
            ),
            local_files_only=settings.embedding_local_files_only,
        )
    )
