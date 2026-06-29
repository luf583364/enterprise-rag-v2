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


def build_embedding_provider(settings: Settings) -> EmbeddingProvider | None:
    """Return cloud-primary/local-fallback provider when configured.

    Missing config returns ``None`` so dev/tests can keep using the deterministic
    lexical store. Production should set at least ``embedding_zhipu_api_key``;
    ``embedding_local_model_name`` enables the local fallback.
    """

    primary = _build_zhipu(settings)
    fallback = _build_local(settings)
    if primary and fallback:
        return FallbackEmbeddingProvider(primary, fallback)
    return primary or fallback


def _build_zhipu(settings: Settings) -> EmbeddingProvider | None:
    api_key = settings.embedding_zhipu_api_key.strip()
    if not api_key:
        return None
    return ZhipuEmbeddingProvider(
        ZhipuEmbeddingConfig(
            api_key=api_key,
            model=settings.embedding_zhipu_model,
            base_url=settings.embedding_zhipu_base_url,
            timeout_seconds=settings.embedding_timeout_seconds,
            batch_size=settings.embedding_batch_size,
        )
    )


def _build_local(settings: Settings) -> EmbeddingProvider | None:
    model_name = settings.embedding_local_model_name.strip()
    if not model_name:
        return None
    return SentenceTransformerEmbeddingProvider(
        SentenceTransformerConfig(
            model_name=model_name,
            device=settings.embedding_local_device,
            normalize_embeddings=settings.embedding_normalize,
            local_files_only=settings.embedding_local_files_only,
        )
    )
