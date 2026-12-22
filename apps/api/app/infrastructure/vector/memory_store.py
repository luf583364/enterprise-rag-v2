"""In-memory VectorStore for dev/tests.

When an embedding provider is configured this store ranks by cosine similarity
over real embedding vectors. Without one it keeps the deterministic lexical
fallback so tests/dev can run without cloud credentials or a local model.
Persistent Chroma/Qdrant stores land in the separate vector persistence task.
`where` filtering is applied before scoring so structured filters outrank
similarity.
"""

from __future__ import annotations

import time
from typing import Any

from app.infrastructure.embedding.base import (
    EmbeddingProvider,
    cosine_similarity,
    ensure_embedding_count,
    embedding_fingerprint,
    ensure_embedding_space,
)
from app.infrastructure.vector.base import (
    ScoredRecord,
    VectorCollectionArtifactInspection,
    VectorRecord,
    VectorRecordArtifactInspection,
    VectorStore,
    limit_identifier_candidates,
    term_candidates,
)
from app.domain.retrieval.metadata_filter import matches_vector_metadata as _matches
from app.domain.retrieval.identifiers import identifier_match_fraction
from app.domain.retrieval.lexical import lexical_scores, limit_recall_candidates
from app.domain.retrieval.request_context import (
    RetrievalRequestContext,
    normalize_retrieval_query,
)


class InMemoryVectorStore(VectorStore):
    def __init__(self, embedder: EmbeddingProvider | None = None) -> None:
        self._embedder = embedder
        self._collections: dict[str, dict[tuple[str, str], VectorRecord]] = {}
        self._embeddings: dict[str, dict[tuple[str, str], list[float]]] = {}
        self._embedding_fingerprints: dict[str, dict[tuple[str, str], str]] = {}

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
            spaces = self._embedding_fingerprints.setdefault(collection, {})
            fingerprint = embedding_fingerprint(self._embedder)
            for record, vector in zip(records, vectors, strict=True):
                embedding_bucket[_record_key(record)] = vector
                spaces[_record_key(record)] = fingerprint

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
        spaces = {
            key: value
            for key, value in self._embedding_fingerprints.get(collection, {}).items()
            if key in next_records and key not in replacement_keys
        }
        if vectors:
            fingerprint = embedding_fingerprint(self._embedder)
            spaces.update({_record_key(record): fingerprint for record in replacement})
        self._embedding_fingerprints[collection] = spaces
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

    def prepare_query(self, text: str) -> RetrievalRequestContext:
        normalized = normalize_retrieval_query(text)
        if self._embedder is None:
            return RetrievalRequestContext(normalized_query=normalized)
        started = time.monotonic()
        vector = tuple(float(value) for value in self._embedder.embed_query(text))
        return RetrievalRequestContext(
            normalized_query=normalized,
            query_vector=vector,
            embedding_fingerprint=embedding_fingerprint(self._embedder),
            embedding_call_count=1,
            embedding_latency_ms=max(0, int((time.monotonic() - started) * 1000)),
        )

    def query_prepared(
        self,
        collection: str,
        text: str,
        context: RetrievalRequestContext,
        *,
        top_k: int = 5,
        where: dict[str, Any] | None = None,
    ) -> list[ScoredRecord]:
        context.require_query(text)
        if context.query_vector is None:
            return self._query_by_lexical(collection, text, top_k=top_k, where=where)
        return self._query_by_embedding_vector(
            collection,
            context.query_vector,
            query="" if context.vector_only else text,
            embedding_space=context.embedding_fingerprint,
            top_k=top_k,
            where=where,
        )

    def query_terms(self, collection, query, terms, *, top_k, where):
        records = (
            record
            for record in self._collections.get(collection, {}).values()
            if _matches(record.metadata, where)
        )
        return term_candidates(records, query, terms, top_k)

    def query_identifiers(
        self,
        collection: str,
        text: str,
        *,
        top_k: int = 5,
        where: dict[str, Any] | None = None,
        diversify_sources: bool = False,
    ) -> list[ScoredRecord]:
        if top_k <= 0:
            return []
        scored = [
            ScoredRecord(record=record, score=1.0 + identifier_match_fraction(text, record.text))
            for record in self._collections.get(collection, {}).values()
            if _matches(record.metadata, where) and identifier_match_fraction(text, record.text) > 0
        ]
        scored.sort(key=lambda item: (-item.score, item.record.id))
        return limit_identifier_candidates(scored, top_k, diversify_sources=diversify_sources)

    def delete_by_file(self, collection: str, file_id: str, *, kb_id: str | None = None) -> int:
        bucket = self._collections.get(collection, {})
        embedding_bucket = self._embeddings.get(collection, {})
        spaces = self._embedding_fingerprints.get(collection, {})
        to_drop = [
            key
            for key, record in bucket.items()
            if record.metadata.get("file_id") == file_id
            and (kb_id is None or _metadata_kb_id(record.metadata) == kb_id)
        ]
        for key in to_drop:
            del bucket[key]
            embedding_bucket.pop(key, None)
            spaces.pop(key, None)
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
        self,
        collection: str,
        file_id: str,
        *,
        kb_id: str | None = None,
        limit: int | None = None,
    ) -> list[VectorRecord]:
        if limit is not None and limit < 1:
            raise ValueError("vector file read limit must be positive")
        return sorted(
            [
                record
                for record in self._collections.get(collection, {}).values()
                if record.metadata.get("file_id") == file_id
                and (kb_id is None or _metadata_kb_id(record.metadata) == kb_id)
            ],
            key=lambda record: (_metadata_kb_id(record.metadata), record.id),
        )[:limit]

    def list_by_ids(
        self, collection: str, record_ids: tuple[str, ...], *, kb_id: str
    ) -> list[VectorRecord]:
        records = self._collections.get(collection, {})
        return [
            records[(kb_id, record_id)] for record_id in record_ids if (kb_id, record_id) in records
        ]

    def inspect_collection(self, collection: str) -> VectorCollectionArtifactInspection:
        embeddings = self._embeddings.get(collection, {})
        records = tuple(
            VectorRecordArtifactInspection.from_record(
                record,
                embedded=_record_key(record) in embeddings,
                embedding_fingerprint=self._embedding_fingerprints.get(collection, {}).get(
                    _record_key(record)
                ),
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
            self._embedding_fingerprints.pop(collection, None)
            return count
        count = sum(len(records) for records in self._collections.values())
        self._collections.clear()
        self._embeddings.clear()
        self._embedding_fingerprints.clear()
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
        records = [record for record in bucket.values() if _matches(record.metadata, where)]
        scored = [
            ScoredRecord(record=record, score=score)
            for record, score in zip(
                records,
                lexical_scores(text, [record.text for record in records]),
                strict=True,
            )
        ]
        return limit_recall_candidates(scored, text, top_k)

    def _query_by_embedding(
        self,
        collection: str,
        text: str,
        *,
        top_k: int,
        where: dict[str, Any] | None,
    ) -> list[ScoredRecord]:
        records, embedding_bucket = self._embedding_inputs(collection, where=where)
        if not records:
            return []
        embedding_space = embedding_fingerprint(self._embedder)
        self._ensure_record_embedding_space(
            collection,
            records,
            embedding_space=embedding_space,
        )
        query_vector = tuple(self._embedder.embed_query(text)) if self._embedder else ()
        return _score_embedding_records(
            records, embedding_bucket, query_vector, query=text, top_k=top_k
        )

    def _query_by_embedding_vector(
        self,
        collection: str,
        query_vector: tuple[float, ...],
        *,
        query: str,
        embedding_space: str,
        top_k: int,
        where: dict[str, Any] | None,
    ) -> list[ScoredRecord]:
        records, embedding_bucket = self._embedding_inputs(collection, where=where)
        if not records:
            return []
        self._ensure_record_embedding_space(
            collection,
            records,
            embedding_space=embedding_space,
        )
        return _score_embedding_records(
            records, embedding_bucket, query_vector, query=query, top_k=top_k
        )

    def _embedding_inputs(
        self,
        collection: str,
        *,
        where: dict[str, Any] | None,
    ) -> tuple[list[VectorRecord], dict[tuple[str, str], list[float]]]:
        bucket = self._collections.get(collection, {})
        embedding_bucket = self._embeddings.get(collection, {})
        records = [
            record
            for record in bucket.values()
            if _matches(record.metadata, where) and _record_key(record) in embedding_bucket
        ]
        return records, embedding_bucket

    def _ensure_record_embedding_space(
        self,
        collection: str,
        records: list[VectorRecord],
        *,
        embedding_space: str,
    ) -> None:
        spaces = self._embedding_fingerprints.get(collection, {})
        ensure_embedding_space(
            embedding_space, (spaces.get(_record_key(record)) for record in records)
        )


def _score_embedding_records(
    records: list[VectorRecord],
    embedding_bucket: dict[tuple[str, str], list[float]],
    query_vector: tuple[float, ...],
    *,
    query: str,
    top_k: int,
) -> list[ScoredRecord]:
    scored = [
        ScoredRecord(
            record=record,
            score=cosine_similarity(query_vector, embedding_bucket.get(_record_key(record), [])),
        )
        for record in records
    ]
    return limit_recall_candidates(scored, query, top_k)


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
