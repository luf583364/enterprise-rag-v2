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

from sqlalchemy import delete, func, select
from sqlalchemy.exc import OperationalError

from app.domain.retrieval.errors import RetrievalOperationalError
from app.infrastructure.embedding.base import EmbeddingProvider
from app.infrastructure.embedding.base import (
    EmbeddingError,
    cosine_similarity,
    ensure_embedding_count,
)
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import VectorRecordRow
from app.infrastructure.vector.base import (
    ScoredRecord,
    VectorCollectionArtifactInspection,
    VectorRecord,
    VectorRecordArtifactInspection,
    VectorStore,
)
from app.domain.retrieval.identifiers import identifier_match_fraction
from app.infrastructure.vector.memory_store import _matches, _overlap_score
from app.infrastructure.vector.memory_store import _validate_file_replacement


class SqliteVectorStore(VectorStore):
    def __init__(
        self, session_factory: SessionFactory, embedder: EmbeddingProvider | None = None
    ) -> None:
        self._sessions = session_factory
        self._embedder = embedder

    def upsert(self, collection: str, records: list[VectorRecord]) -> None:
        texts = [record.text for record in records]
        vectors = self._embedder.embed_documents(texts) if self._embedder and records else []
        if self._embedder and records:
            ensure_embedding_count(texts, vectors, provider="vector_store")

        with self._sessions() as session:
            for index, record in enumerate(records):
                record_kb_id = _kb_id(record.metadata)
                row = session.get(VectorRecordRow, (collection, record_kb_id, record.id))
                embedding = vectors[index] if vectors else None
                if row is None:
                    row = VectorRecordRow(
                        collection=collection,
                        kb_id=record_kb_id,
                        record_id=record.id,
                        file_id=_file_id(record.metadata),
                        text=record.text,
                        metadata_json=dict(record.metadata),
                        embedding_json=embedding,
                    )
                    session.add(row)
                else:
                    row.file_id = _file_id(record.metadata)
                    row.text = record.text
                    row.metadata_json = dict(record.metadata)
                    row.embedding_json = embedding
            session.commit()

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

        replacement_ids = [record.id for record in replacement]
        with self._sessions() as session:
            with session.begin():
                if replacement_ids:
                    collisions = session.scalars(
                        select(VectorRecordRow).where(
                            VectorRecordRow.collection == collection,
                            VectorRecordRow.kb_id == replacement_kb_id,
                            VectorRecordRow.record_id.in_(replacement_ids),
                            VectorRecordRow.file_id != file_id,
                        )
                    ).all()
                    if collisions:
                        raise ValueError(
                            f"record id {collisions[0].record_id!r} already belongs to another file"
                        )
                delete_statement = delete(VectorRecordRow).where(
                    VectorRecordRow.collection == collection,
                    VectorRecordRow.file_id == file_id,
                )
                if kb_id is not None or replacement:
                    delete_statement = delete_statement.where(
                        VectorRecordRow.kb_id == replacement_kb_id
                    )
                session.execute(delete_statement)
                for index, record in enumerate(replacement):
                    session.add(
                        VectorRecordRow(
                            collection=collection,
                            kb_id=replacement_kb_id,
                            record_id=record.id,
                            file_id=file_id,
                            text=record.text,
                            metadata_json=dict(record.metadata),
                            embedding_json=vectors[index] if vectors else None,
                        )
                    )
        return len(replacement)

    def query(
        self,
        collection: str,
        text: str,
        *,
        top_k: int = 5,
        where: dict[str, Any] | None = None,
    ) -> list[ScoredRecord]:
        if top_k <= 0:
            return []
        try:
            if self._embedder is not None:
                return self._query_by_embedding(collection, text, top_k=top_k, where=where)
            return self._query_by_lexical(collection, text, top_k=top_k, where=where)
        except EmbeddingError as exc:
            raise RetrievalOperationalError("RETRIEVAL_BACKEND_UNAVAILABLE") from exc
        except OperationalError as exc:
            raise RetrievalOperationalError("RETRIEVAL_READ_FAILURE") from exc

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
        try:
            with self._sessions() as session:
                statement = select(VectorRecordRow).where(
                    VectorRecordRow.collection == collection
                )
                statement = _scope_statement(statement, _where_kb_id(where))
                rows = session.scalars(
                    statement.order_by(VectorRecordRow.kb_id, VectorRecordRow.record_id)
                ).all()
        except OperationalError as exc:
            raise RetrievalOperationalError("RETRIEVAL_READ_FAILURE") from exc
        scored = [
            ScoredRecord(
                record=_to_record(row), score=1.0 + identifier_match_fraction(text, row.text)
            )
            for row in rows
            if _matches(row.metadata_json or {}, where)
            and identifier_match_fraction(text, row.text) > 0
        ]
        scored.sort(key=lambda item: (-item.score, item.record.id))
        return scored[:top_k]

    def delete_by_file(
        self, collection: str, file_id: str, *, kb_id: str | None = None
    ) -> int:
        with self._sessions() as session:
            statement = delete(VectorRecordRow).where(
                VectorRecordRow.collection == collection,
                VectorRecordRow.file_id == file_id,
            )
            result = session.execute(_scope_statement(statement, kb_id))
            session.commit()
            return int(result.rowcount or 0)

    def update_file_name(
        self,
        collection: str,
        file_id: str,
        file_name: str,
        *,
        kb_id: str | None = None,
    ) -> int:
        with self._sessions() as session:
            statement = select(VectorRecordRow).where(
                VectorRecordRow.collection == collection,
                VectorRecordRow.file_id == file_id,
            )
            rows = session.scalars(
                _scope_statement(statement, kb_id)
            ).all()
            for row in rows:
                metadata = dict(row.metadata_json or {})
                metadata["file_name"] = file_name
                row.metadata_json = metadata
            session.commit()
            return len(rows)

    def set_file_enabled(
        self,
        collection: str,
        file_id: str,
        enabled: bool,
        *,
        kb_id: str | None = None,
    ) -> int:
        with self._sessions() as session:
            statement = select(VectorRecordRow).where(
                VectorRecordRow.collection == collection,
                VectorRecordRow.file_id == file_id,
            )
            rows = session.scalars(
                _scope_statement(statement, kb_id)
            ).all()
            for row in rows:
                metadata = dict(row.metadata_json or {})
                metadata["enabled"] = enabled
                row.metadata_json = metadata
            session.commit()
            return len(rows)

    def count(self, collection: str) -> int:
        with self._sessions() as session:
            return int(
                session.scalar(
                    select(func.count())
                    .select_from(VectorRecordRow)
                    .where(VectorRecordRow.collection == collection)
                )
                or 0
            )

    def list_by_file(
        self, collection: str, file_id: str, *, kb_id: str | None = None
    ) -> list[VectorRecord]:
        with self._sessions() as session:
            statement = select(VectorRecordRow).where(
                VectorRecordRow.collection == collection,
                VectorRecordRow.file_id == file_id,
            )
            rows = session.scalars(
                _scope_statement(statement, kb_id).order_by(
                    VectorRecordRow.kb_id, VectorRecordRow.record_id
                )
            ).all()
            return [_to_record(row) for row in rows]

    def inspect_collection(self, collection: str) -> VectorCollectionArtifactInspection:
        with self._sessions() as session:
            rows = session.scalars(
                select(VectorRecordRow)
                .where(VectorRecordRow.collection == collection)
                .order_by(VectorRecordRow.kb_id, VectorRecordRow.record_id)
            ).all()
        return VectorCollectionArtifactInspection(
            backend_ref=collection,
            records=tuple(
                VectorRecordArtifactInspection.from_record(
                    _to_record(row),
                    embedded=row.embedding_json is not None,
                )
                for row in rows
            ),
        )

    def collections(self) -> dict[str, int]:
        with self._sessions() as session:
            rows = session.execute(
                select(VectorRecordRow.collection, func.count()).group_by(
                    VectorRecordRow.collection
                )
            ).all()
            return {str(collection): int(count) for collection, count in rows}

    def clear(self, collection: str | None = None) -> int:
        with self._sessions() as session:
            statement = delete(VectorRecordRow)
            if collection is not None:
                statement = statement.where(VectorRecordRow.collection == collection)
            result = session.execute(statement)
            session.commit()
            return int(result.rowcount or 0)

    def _query_by_lexical(
        self,
        collection: str,
        text: str,
        *,
        top_k: int,
        where: dict[str, Any] | None,
    ) -> list[ScoredRecord]:
        with self._sessions() as session:
            statement = select(VectorRecordRow).where(
                VectorRecordRow.collection == collection
            )
            statement = _scope_statement(statement, _where_kb_id(where))
            rows = session.scalars(
                statement.order_by(VectorRecordRow.kb_id, VectorRecordRow.record_id)
            ).all()
        scored = [
            ScoredRecord(record=_to_record(row), score=_overlap_score(text, row.text))
            for row in rows
            if _matches(row.metadata_json or {}, where)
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
        query_vector = self._embedder.embed_query(text) if self._embedder else []
        with self._sessions() as session:
            statement = select(VectorRecordRow).where(
                VectorRecordRow.collection == collection
            )
            statement = _scope_statement(statement, _where_kb_id(where))
            rows = session.scalars(
                statement.order_by(VectorRecordRow.kb_id, VectorRecordRow.record_id)
            ).all()
        scored = [
            ScoredRecord(
                record=_to_record(row),
                score=cosine_similarity(query_vector, row.embedding_json or []),
            )
            for row in rows
            if row.embedding_json is not None and _matches(row.metadata_json or {}, where)
        ]
        scored = [item for item in scored if item.score > 0]
        scored.sort(key=lambda item: item.score, reverse=True)
        return scored[:top_k]


def _file_id(metadata: dict[str, Any]) -> str | None:
    value = metadata.get("file_id")
    return str(value) if value is not None else None


def _kb_id(metadata: dict[str, Any]) -> str:
    value = metadata.get("kb_id")
    return str(value).strip() if value is not None else ""


def _replacement_kb_id(kb_id: str | None, records: list[VectorRecord]) -> str:
    normalized = str(kb_id).strip() if kb_id is not None else None
    record_kb_ids = {_kb_id(record.metadata) for record in records}
    if len(record_kb_ids) > 1:
        raise ValueError("replacement records must belong to one knowledge base")
    record_kb_id = next(iter(record_kb_ids), normalized or "")
    if normalized is not None and record_kb_id != normalized:
        raise ValueError("replacement records do not match the requested kb_id")
    return normalized if normalized is not None else record_kb_id


def _where_kb_id(where: dict[str, Any] | None) -> str | None:
    if not where or "kb_id" not in where:
        return None
    value = where.get("kb_id")
    return str(value).strip() if value is not None else ""


def _scope_statement(statement, kb_id: str | None):
    if kb_id is None:
        return statement
    return statement.where(VectorRecordRow.kb_id == kb_id)


def _to_record(row: VectorRecordRow) -> VectorRecord:
    metadata = dict(row.metadata_json or {})
    if _kb_id(metadata) != row.kb_id:
        raise ValueError("VECTOR_RECORD_KB_OWNERSHIP_MISMATCH")
    return VectorRecord(
        id=row.record_id,
        text=row.text,
        metadata=metadata,
    )
