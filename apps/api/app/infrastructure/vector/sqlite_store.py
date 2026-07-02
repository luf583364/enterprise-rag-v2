"""SQLite-backed persistent VectorStore (P0-1 skeleton).

Contract owner: Claude (docs/decisions/p0_p4_alignment_plan.md §P0-1).
Implementation: Codex — replace NotImplementedError bodies, keep signatures.

Must be a drop-in for infrastructure.vector.memory_store.InMemoryVectorStore
behind the VectorStore protocol (infrastructure/vector/base.py). Behavior
contract, mirroring the in-memory store exactly:

- upsert: embed via the provider when present (batch embed_documents +
  ensure_embedding_count), idempotent on record id; without a provider store
  embedding_json=None and rely on the lexical fallback at query time.
- query: provider present → cosine over embedding_json rows (skip rows with
  no embedding); no provider → the same lexical overlap scoring as the
  in-memory store (reuse its _overlap_score semantics — extract, don't fork).
- `where` filters apply BEFORE scoring; the special-case `enabled: True`
  matches rows whose metadata lacks the key (see _matches in memory_store).
- delete_by_file / list_by_file key off metadata file_id (denormalized column).
- clear(None) wipes everything and returns the removed count.

Scale note: brute-force cosine in Python is the deliberate MVP choice —
protocol hides it; a Chroma/Qdrant swap later never touches callers. If the
corpus outgrows ~50k chunks, escalate in the phase report instead of
hand-rolling an index here.
"""

from __future__ import annotations

from typing import Any

from app.infrastructure.embedding.base import EmbeddingProvider
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.vector.base import ScoredRecord, VectorRecord, VectorStore


class SqliteVectorStore(VectorStore):
    def __init__(
        self, session_factory: SessionFactory, embedder: EmbeddingProvider | None = None
    ) -> None:
        self._sessions = session_factory
        self._embedder = embedder

    def upsert(self, collection: str, records: list[VectorRecord]) -> None:
        raise NotImplementedError("P0-1: Codex implements (see module docstring)")

    def query(
        self,
        collection: str,
        text: str,
        *,
        top_k: int = 5,
        where: dict[str, Any] | None = None,
    ) -> list[ScoredRecord]:
        raise NotImplementedError("P0-1: Codex implements")

    def delete_by_file(self, collection: str, file_id: str) -> int:
        raise NotImplementedError("P0-1: Codex implements")

    def count(self, collection: str) -> int:
        raise NotImplementedError("P0-1: Codex implements")

    def list_by_file(self, collection: str, file_id: str) -> list[VectorRecord]:
        raise NotImplementedError("P0-1: Codex implements")

    def collections(self) -> dict[str, int]:
        raise NotImplementedError("P0-1: Codex implements")

    def clear(self, collection: str | None = None) -> int:
        raise NotImplementedError("P0-1: Codex implements")
