"""In-memory VectorStore for dev/tests (P2 dispatch item 4).

Deterministic lexical-overlap scoring — NO embeddings, NO Chroma/Qdrant. This
exists so the ingestion/retrieval plumbing is testable without the heavy vector
backends (and without re-introducing the V1 chromadb version-mixing footgun).
Real `ChromaStore` / `QdrantStore` implementing the same `VectorStore` interface
land with the real ingestion run; swapping them in must not require any domain
change. `where` filtering is applied *before* scoring (structured filter
outranks similarity)."""

from __future__ import annotations

from typing import Any

from app.infrastructure.vector.base import ScoredRecord, VectorRecord, VectorStore


def _tokens(text: str) -> set[str]:
    return {t for t in text.lower().split() if t}


def _overlap_score(query: str, text: str) -> float:
    q, t = _tokens(query), _tokens(text)
    if not q or not t:
        # fall back to substring containment for CJK / unspaced text
        return 1.0 if query and query in text else 0.0
    return len(q & t) / len(q)


def _matches(metadata: dict[str, Any], where: dict[str, Any] | None) -> bool:
    if not where:
        return True
    return all(metadata.get(k) == v for k, v in where.items())


class InMemoryVectorStore(VectorStore):
    def __init__(self) -> None:
        self._collections: dict[str, dict[str, VectorRecord]] = {}

    def upsert(self, collection: str, records: list[VectorRecord]) -> None:
        bucket = self._collections.setdefault(collection, {})
        for record in records:
            bucket[record.id] = record  # idempotent on re-index

    def query(
        self,
        collection: str,
        text: str,
        *,
        top_k: int = 5,
        where: dict[str, Any] | None = None,
    ) -> list[ScoredRecord]:
        bucket = self._collections.get(collection, {})
        scored = [
            ScoredRecord(record=r, score=_overlap_score(text, r.text))
            for r in bucket.values()
            if _matches(r.metadata, where)
        ]
        scored = [s for s in scored if s.score > 0]
        scored.sort(key=lambda s: s.score, reverse=True)
        return scored[:top_k]

    def delete_by_file(self, collection: str, file_id: str) -> int:
        bucket = self._collections.get(collection, {})
        to_drop = [rid for rid, r in bucket.items() if r.metadata.get("file_id") == file_id]
        for rid in to_drop:
            del bucket[rid]
        return len(to_drop)

    def count(self, collection: str) -> int:
        return len(self._collections.get(collection, {}))
