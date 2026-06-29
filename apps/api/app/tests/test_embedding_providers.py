"""Embedding provider wiring tests."""

from app.infrastructure.embedding.providers import FallbackEmbeddingProvider


def test_fallback_embedding_provider_uses_local_when_primary_fails():
    provider = FallbackEmbeddingProvider(_FailingProvider(), _LocalProvider())

    assert provider.embed_query("query") == [1.0, 0.0]
    assert provider.embed_documents(["doc"]) == [[1.0, 0.0]]


class _FailingProvider:
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        raise RuntimeError("cloud unavailable")

    def embed_query(self, text: str) -> list[float]:
        raise RuntimeError("cloud unavailable")


class _LocalProvider:
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _text in texts]

    def embed_query(self, text: str) -> list[float]:
        return [1.0, 0.0]
