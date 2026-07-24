"""In-memory VectorStore for dev/tests.

When an embedding provider is configured this store ranks by cosine similarity
over real embedding vectors. Without one it keeps the deterministic lexical
fallback so tests/dev can run without cloud credentials or a local model.
Persistent Chroma/Qdrant stores land in the separate vector persistence task.
`where` filtering is applied before scoring so structured filters outrank
similarity.
"""

from __future__ import annotations

from typing import Any

from app.infrastructure.embedding.base import (
    EmbeddingProvider,
    cosine_similarity,
    ensure_embedding_count,
)
from app.infrastructure.vector.base import ScoredRecord, VectorRecord, VectorStore
from app.domain.retrieval.document_date import matches_document_date_range
from app.domain.retrieval.identifiers import identifier_match_fraction


def _tokens(text: str) -> set[str]:
    return {t for t in text.lower().split() if t}


def _overlap_score(query: str, text: str) -> float:
    q, t = _tokens(query), _tokens(text)
    if not q or not t:
        # fall back to substring containment for CJK / unspaced text
        return 1.0 if query and query in text else 0.0
    score = len(q & t) / len(q)
    if score == 0.0 and query and query in text:
        return 1.0
    if score == 0.0 and any(qt in tt or tt in qt for qt in q for tt in t):
        return 1.0 / len(q)
    return score


def _matches(metadata: dict[str, Any], where: dict[str, Any] | None) -> bool:
    if not where:
        return True
    for key, value in where.items():
        if key == "document_date_range":
            if not matches_document_date_range(metadata, value):
                return False
            continue
        if key == "enabled" and value is True and key not in metadata:
            continue
        if metadata.get(key) != value:
            return False
    return True


class InMemoryVectorStore(VectorStore):
    def __init__(self, embedder: EmbeddingProvider | None = None) -> None:
        self._embedder = embedder
        self._collections: dict[str, dict[str, VectorRecord]] = {}
        self._embeddings: dict[str, dict[str, list[float]]] = {}

    def upsert(self, collection: str, records: list[VectorRecord]) -> None:
        bucket = self._collections.setdefault(collection, {})
        texts = [record.text for record in records]
        vectors = self._embedder.embed_documents(texts) if self._embedder and records else []
        if self._embedder and records:
            ensure_embedding_count(texts, vectors, provider="vector_store")

        for record in records:
            bucket[record.id] = record  # idempotent on re-index

        if vectors:
            embedding_bucket = self._embeddings.setdefault(collection, {})
            for record, vector in zip(records, vectors, strict=True):
                embedding_bucket[record.id] = vector

    def query(
        self,
        collection: str,
        text: str,
        *,
        top_k: int = 5,
        where: dict[str, Any] | None = None,
    ) -> list[ScoredRecord]:
        if self._embedder is not None:
            return self._query_by_embedding(collection, text, top_k=top_k, where=where)
        return self._query_by_lexical(collection, text, top_k=top_k, where=where)

    def query_identifiers(
        self,
        collection: str,
        text: str,
        *,
        top_k: int = 5,
        where: dict[str, Any] | None = None,
    ) -> list[ScoredRecord]:
        if top_k <= 0:
            return []
        scored = [
            ScoredRecord(record=record, score=1.0 + identifier_match_fraction(text, record.text))
            for record in self._collections.get(collection, {}).values()
            if _matches(record.metadata, where) and identifier_match_fraction(text, record.text) > 0
        ]
        scored.sort(key=lambda item: (-item.score, item.record.id))
        return scored[:top_k]

    def delete_by_file(self, collection: str, file_id: str) -> int:
        bucket = self._collections.get(collection, {})
        embedding_bucket = self._embeddings.get(collection, {})
        to_drop = [
            rid for rid, record in bucket.items() if record.metadata.get("file_id") == file_id
        ]
        for rid in to_drop:
            del bucket[rid]
            embedding_bucket.pop(rid, None)
        return len(to_drop)

    def update_file_name(self, collection: str, file_id: str, file_name: str) -> int:
        updated = 0
        for record in self._collections.get(collection, {}).values():
            if record.metadata.get("file_id") == file_id:
                record.metadata["file_name"] = file_name
                updated += 1
        return updated

    def set_file_enabled(self, collection: str, file_id: str, enabled: bool) -> int:
        updated = 0
        for record in self._collections.get(collection, {}).values():
            if record.metadata.get("file_id") == file_id:
                record.metadata["enabled"] = enabled
                updated += 1
        return updated

    def count(self, collection: str) -> int:
        return len(self._collections.get(collection, {}))

    def list_by_file(self, collection: str, file_id: str) -> list[VectorRecord]:
        return [
            record
            for record in self._collections.get(collection, {}).values()
            if record.metadata.get("file_id") == file_id
        ]

    def collections(self) -> dict[str, int]:
        return {name: len(records) for name, records in self._collections.items()}

    def clear(self, collection: str | None = None) -> int:
        if collection:
            count = len(self._collections.get(collection, {}))
            self._collections.pop(collection, None)
            self._embeddings.pop(collection, None)
            return count
        count = sum(len(records) for records in self._collections.values())
        self._collections.clear()
        self._embeddings.clear()
        return count

    def _query_by_lexical(
        self,
        collection: str,
        text: str,
        *,
        top_k: int,
        where: dict[str, Any] | None,
    ) -> list[ScoredRecord]:
        bucket = self._collections.get(collection, {})
        scored = [
            ScoredRecord(record=record, score=_overlap_score(text, record.text))
            for record in bucket.values()
            if _matches(record.metadata, where)
        ]
        scored = [item for item in scored if item.score > 0]
        scored.sort(key=lambda item: item.score, reverse=True)
        return scored[:top_k]

    def _query_by_embedding(
        self,
        collection: str,
        text: str,
        *,
        top_k: int,
        where: dict[str, Any] | None,
    ) -> list[ScoredRecord]:
        bucket = self._collections.get(collection, {})
        embedding_bucket = self._embeddings.get(collection, {})
        query_vector = self._embedder.embed_query(text) if self._embedder else []
        scored = [
            ScoredRecord(
                record=record,
                score=cosine_similarity(query_vector, embedding_bucket.get(record.id, [])),
            )
            for record in bucket.values()
            if _matches(record.metadata, where) and record.id in embedding_bucket
        ]
        scored = [item for item in scored if item.score > 0]
        scored.sort(key=lambda item: item.score, reverse=True)
        return scored[:top_k]
