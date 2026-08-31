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
from app.infrastructure.vector.base import (
    ScoredRecord,
    VectorCollectionArtifactInspection,
    VectorRecord,
    VectorRecordArtifactInspection,
    VectorStore,
)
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
        self._collections: dict[str, dict[tuple[str, str], VectorRecord]] = {}
        self._embeddings: dict[str, dict[tuple[str, str], list[float]]] = {}

    def upsert(self, collection: str, records: list[VectorRecord]) -> None:
        bucket = self._collections.setdefault(collection, {})
        texts = [record.text for record in records]
        vectors = self._embedder.embed_documents(texts) if self._embedder and records else []
        if self._embedder and records:
            ensure_embedding_count(texts, vectors, provider="vector_store")

        for record in records:
            bucket[_record_key(record)] = record  # idempotent within one KB

        if vectors:
            embedding_bucket = self._embeddings.setdefault(collection, {})
            for record, vector in zip(records, vectors, strict=True):
                embedding_bucket[_record_key(record)] = vector

    def replace_by_file(
        self,
        collection: str,
        file_id: str,
        records: list[VectorRecord],
        *,
        kb_id: str | None = None,
    ) -> int:
        replacement = [record.model_copy(deep=True) for record in records]
        _validate_file_replacement(file_id, replacement)
        replacement_kb_id = _replacement_kb_id(kb_id, replacement)
        texts = [record.text for record in replacement]
        vectors = self._embedder.embed_documents(texts) if self._embedder and replacement else []
        if self._embedder and replacement:
            ensure_embedding_count(texts, vectors, provider="vector_store")

        current_records = self._collections.get(collection, {})
        replacement_keys = {_record_key(record) for record in replacement}
        for record_key in replacement_keys:
            existing = current_records.get(record_key)
            if existing is not None and existing.metadata.get("file_id") != file_id:
                raise ValueError(f"record id {record_key[1]!r} already belongs to another file")

        next_records = {
            record_key: record
            for record_key, record in current_records.items()
            if not (
                record.metadata.get("file_id") == file_id
                and (
                    replacement_kb_id is None
                    or _metadata_kb_id(record.metadata) == replacement_kb_id
                )
            )
        }
        next_records.update({_record_key(record): record for record in replacement})

        current_embeddings = self._embeddings.get(collection, {})
        next_embeddings = {
            record_key: vector
            for record_key, vector in current_embeddings.items()
            if record_key in next_records and record_key not in replacement_keys
        }
        if vectors:
            next_embeddings.update(
                {
                    _record_key(record): vector
                    for record, vector in zip(replacement, vectors, strict=True)
                }
            )
        self._collections[collection] = next_records
        if next_embeddings:
            self._embeddings[collection] = next_embeddings
        else:
            self._embeddings.pop(collection, None)
        return len(replacement)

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

    def delete_by_file(self, collection: str, file_id: str, *, kb_id: str | None = None) -> int:
        bucket = self._collections.get(collection, {})
        embedding_bucket = self._embeddings.get(collection, {})
        to_drop = [
            key
            for key, record in bucket.items()
            if record.metadata.get("file_id") == file_id
            and (kb_id is None or _metadata_kb_id(record.metadata) == kb_id)
        ]
        for key in to_drop:
            del bucket[key]
            embedding_bucket.pop(key, None)
        return len(to_drop)

    def update_file_name(
        self,
        collection: str,
        file_id: str,
        file_name: str,
        *,
        kb_id: str | None = None,
    ) -> int:
        updated = 0
        for record in self._collections.get(collection, {}).values():
            if record.metadata.get("file_id") == file_id and (
                kb_id is None or _metadata_kb_id(record.metadata) == kb_id
            ):
                record.metadata["file_name"] = file_name
                updated += 1
        return updated

    def set_file_enabled(
        self,
        collection: str,
        file_id: str,
        enabled: bool,
        *,
        kb_id: str | None = None,
    ) -> int:
        updated = 0
        for record in self._collections.get(collection, {}).values():
            if record.metadata.get("file_id") == file_id and (
                kb_id is None or _metadata_kb_id(record.metadata) == kb_id
            ):
                record.metadata["enabled"] = enabled
                updated += 1
        return updated

    def count(self, collection: str) -> int:
        return len(self._collections.get(collection, {}))

    def list_by_file(
        self, collection: str, file_id: str, *, kb_id: str | None = None
    ) -> list[VectorRecord]:
        return sorted(
            [
                record
                for record in self._collections.get(collection, {}).values()
                if record.metadata.get("file_id") == file_id
                and (kb_id is None or _metadata_kb_id(record.metadata) == kb_id)
            ],
            key=lambda record: (_metadata_kb_id(record.metadata), record.id),
        )

    def inspect_collection(self, collection: str) -> VectorCollectionArtifactInspection:
        embeddings = self._embeddings.get(collection, {})
        records = tuple(
            VectorRecordArtifactInspection.from_record(
                record,
                embedded=_record_key(record) in embeddings,
            )
            for record in sorted(
                self._collections.get(collection, {}).values(),
                key=lambda item: (_metadata_kb_id(item.metadata), item.id),
            )
        )
        return VectorCollectionArtifactInspection(
            backend_ref=collection,
            records=records,
        )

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
                score=cosine_similarity(
                    query_vector, embedding_bucket.get(_record_key(record), [])
                ),
            )
            for record in bucket.values()
            if _matches(record.metadata, where) and _record_key(record) in embedding_bucket
        ]
        scored = [item for item in scored if item.score > 0]
        scored.sort(key=lambda item: item.score, reverse=True)
        return scored[:top_k]


def _validate_file_replacement(file_id: str, records: list[VectorRecord]) -> None:
    record_ids: set[str] = set()
    for record in records:
        if record.metadata.get("file_id") != file_id:
            raise ValueError("replacement records must belong to the requested file_id")
        if record.id in record_ids:
            raise ValueError(f"duplicate replacement record id: {record.id}")
        record_ids.add(record.id)


def _metadata_kb_id(metadata: dict[str, Any]) -> str:
    value = metadata.get("kb_id")
    return str(value).strip() if value is not None else ""


def _record_key(record: VectorRecord) -> tuple[str, str]:
    return (_metadata_kb_id(record.metadata), record.id)


def _replacement_kb_id(kb_id: str | None, records: list[VectorRecord]) -> str | None:
    normalized = str(kb_id).strip() if kb_id is not None else None
    record_kb_ids = {_metadata_kb_id(record.metadata) for record in records}
    if len(record_kb_ids) > 1:
        raise ValueError("replacement records must belong to one knowledge base")
    record_kb_id = next(iter(record_kb_ids), normalized)
    if normalized is not None and record_kb_id != normalized:
        raise ValueError("replacement records do not match the requested kb_id")
    return normalized if normalized is not None else record_kb_id
