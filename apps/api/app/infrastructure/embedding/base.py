"""Embedding provider contract and vector helpers."""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Protocol, runtime_checkable


class EmbeddingError(RuntimeError):
    """Raised when an embedding provider cannot return valid vectors."""


PUBLISHED_EMBEDDING_FINGERPRINT_PREFIX = "model-access-embedding.v1:"


def ensure_embedding_space(current: str, stored: Iterable[str | None]) -> None:
    """Published spaces require exact provenance, including after flag rollback."""
    for fingerprint in stored:
        if (
            current.startswith(PUBLISHED_EMBEDDING_FINGERPRINT_PREFIX)
            or (fingerprint or "").startswith(PUBLISHED_EMBEDDING_FINGERPRINT_PREFIX)
        ) and current != fingerprint:
            raise EmbeddingError("MODEL_INDEX_INCOMPATIBLE")


@runtime_checkable
class EmbeddingProvider(Protocol):
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


def embedding_fingerprint(provider: EmbeddingProvider | None) -> str:
    """Return a stable, secret-free identity for vectors produced by a provider."""

    if provider is None:
        return ""
    value = getattr(provider, "fingerprint", "")
    return str(value or "").strip()


def cosine_similarity(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0.0 or right_norm == 0.0:
        return 0.0
    return dot / (left_norm * right_norm)


def ensure_embedding_count(
    texts: list[str], embeddings: list[list[float]], *, provider: str
) -> None:
    if len(embeddings) != len(texts):
        raise EmbeddingError(
            f"{provider} returned {len(embeddings)} embeddings for {len(texts)} texts"
        )
