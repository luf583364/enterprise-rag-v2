"""Compatibility re-export of domain vector-store contracts for infrastructure adapters.

Canonical port definitions live in `app.domain.retrieval.vector_store_port`.
"""

from __future__ import annotations

from app.domain.retrieval.vector_store_port import (
    ScoredRecord,
    VectorCollectionArtifactInspection,
    VectorRecord,
    VectorRecordArtifactInspection,
    VectorStore,
    limit_identifier_candidates,
    term_candidates,
)

__all__ = [
    "ScoredRecord",
    "VectorCollectionArtifactInspection",
    "VectorRecord",
    "VectorRecordArtifactInspection",
    "VectorStore",
    "limit_identifier_candidates",
    "term_candidates",
]
