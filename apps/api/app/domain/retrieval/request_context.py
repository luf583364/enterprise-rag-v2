"""Immutable request-scoped inputs shared by bounded KB recall calls."""

from __future__ import annotations

from dataclasses import dataclass


def normalize_retrieval_query(query: str) -> str:
    return " ".join(query.split())


@dataclass(frozen=True, slots=True)
class RetrievalRequestContext:
    """One query vector and its safe telemetry, never process-global state."""

    normalized_query: str
    query_vector: tuple[float, ...] | None = None
    embedding_fingerprint: str = ""
    embedding_call_count: int = 0
    embedding_latency_ms: int = 0
    vector_only: bool = False
    diversify_identifier_sources: bool = False

    def __post_init__(self) -> None:
        if not self.normalized_query:
            raise ValueError("retrieval query is required")
        if self.embedding_call_count not in {0, 1}:
            raise ValueError("request-scoped embedding call count must be zero or one")
        if self.embedding_latency_ms < 0:
            raise ValueError("embedding latency must be non-negative")
        if self.query_vector is None:
            if self.embedding_call_count or self.embedding_fingerprint or self.vector_only:
                raise ValueError("embedding metadata requires a prepared query vector")
        elif not self.query_vector or not self.embedding_fingerprint:
            raise ValueError("prepared query vector requires an embedding fingerprint")

    def require_query(self, query: str) -> None:
        if normalize_retrieval_query(query) != self.normalized_query:
            raise ValueError("retrieval request context query mismatch")
