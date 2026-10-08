from contextlib import contextmanager

import pytest
from sqlalchemy.exc import OperationalError

from app.domain.retrieval.errors import RetrievalOperationalError
from app.infrastructure.embedding.base import EmbeddingError
from app.infrastructure.vector.sqlite_store import SqliteVectorStore


@contextmanager
def _broken_read_session():
    raise OperationalError("SELECT", {}, RuntimeError("database temporarily unavailable"))
    yield  # pragma: no cover


def test_sqlite_vector_read_failure_maps_to_allowlisted_operational_error() -> None:
    store = SqliteVectorStore(_broken_read_session)

    with pytest.raises(RetrievalOperationalError) as captured:
        store.query("collection-v1", "policy")

    assert captured.value.code == "RETRIEVAL_READ_FAILURE"
    assert "database temporarily unavailable" not in str(captured.value)


class _UnavailableEmbeddingProvider:
    def embed_documents(self, _texts: list[str]) -> list[list[float]]:
        raise AssertionError("query path must not embed documents")

    def embed_query(self, _text: str) -> list[float]:
        raise EmbeddingError("provider-secret")


def test_database_failure_precedes_embedding_and_maps_to_read_error() -> None:
    store = SqliteVectorStore(_broken_read_session, _UnavailableEmbeddingProvider())

    with pytest.raises(RetrievalOperationalError) as captured:
        store.query("collection-v1", "policy")

    assert captured.value.code == "RETRIEVAL_READ_FAILURE"
    assert "provider-secret" not in str(captured.value)
