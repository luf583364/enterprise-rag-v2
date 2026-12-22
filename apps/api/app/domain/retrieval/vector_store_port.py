"""Domain port and value contracts for vector retrieval and artifact inspection.

Kept in `app.domain.retrieval` so chunking, retrieval planning, table rendering,
and quality rules depend only on domain contracts rather than `app.infrastructure`.
`app.infrastructure.vector.base` re-exports these symbols for compatibility.
"""

from __future__ import annotations

import hashlib
import json
from abc import ABC, abstractmethod
from collections.abc import Iterable
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.retrieval.business_terms import (
    mask_distinct_terms,
    matches_term,
    qualifier_pairs,
    query_qualifiers,
    question_qualifiers,
)
from app.domain.retrieval.request_context import RetrievalRequestContext


class VectorRecord(BaseModel):
    id: str
    text: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class ScoredRecord(BaseModel):
    record: VectorRecord
    score: float


def limit_identifier_candidates(
    ranked: list[ScoredRecord], top_k: int, *, diversify_sources: bool
) -> list[ScoredRecord]:
    if not diversify_sources or len(ranked) <= top_k:
        return ranked[:top_k]

    # Preserve an exact match from each source before one file fills the preview window.
    first_by_source: dict[str, ScoredRecord] = {}
    second_by_source: dict[str, ScoredRecord] = {}
    remaining = []
    for match in ranked:
        source = str(match.record.metadata.get("file_id") or "")
        if source not in first_by_source:
            first_by_source[source] = match
        elif (
            source not in second_by_source
            and match.record.metadata.get("table_id")
            and match.record.metadata.get("table_id")
            != first_by_source[source].record.metadata.get("table_id")
        ):
            second_by_source[source] = match
        else:
            remaining.append(match)
    return [*first_by_source.values(), *second_by_source.values(), *remaining][:top_k]


def term_candidates(
    records: Iterable[VectorRecord], query: str, terms: tuple[str, ...], top_k: int
) -> list[ScoredRecord]:
    qualifiers = query_qualifiers(query, terms).casefold()
    pairs = qualifier_pairs(qualifiers)
    matched = {}
    scored = []
    for record in records:
        text = mask_distinct_terms(record.text, record.metadata.get("kb_id", "")).casefold()
        if matches_term(text, terms):
            heading = text.partition("\n")[0]
            matched[record.id] = {pair for pair in pairs if pair in text}
            overlap = len(matched[record.id]) / max(1, len(pairs))
            score = overlap + (0.1 if matches_term(heading, terms) else 0.0)
            scored.append(ScoredRecord(record=record, score=score))
    scored.sort(key=lambda hit: (-hit.score, hit.record.id))
    # Keep the best overall term hit. Use remaining slots for explicit
    # questions whose qualifiers it missed, without changing any scores.
    parts = question_qualifiers(qualifiers)
    if len(parts) > 1 and top_k > 1 and len(scored) > 1:
        selected = [scored[0]]
        covered = matched[scored[0].record.id].copy()
        while len(selected) < min(top_k, len(parts)):

            def gain(hit: ScoredRecord) -> float:
                extra = matched[hit.record.id] - covered
                return max(len(extra & part) / max(1, len(part)) for part in parts)

            best = max(scored, key=gain)
            if not gain(best):
                break
            selected.append(best)
            covered.update(matched[best.record.id])
        chosen = {hit.record.id for hit in selected}
        scored = selected + [hit for hit in scored if hit.record.id not in chosen]
    return scored[:top_k]


class VectorRecordArtifactInspection(BaseModel):
    """Server-internal immutable projection for candidate artifact validation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    record_id: str
    kb_id: str | None = None
    document_id: str | None = None
    revision_id: str | None = None
    revision_number: int | None = None
    revision_content_hash: str | None = None
    content_version_id: str | None = None
    content_manifest_hash: str | None = None
    enabled: bool | None = None
    embedded: bool
    embedding_fingerprint: str | None = Field(default=None, max_length=256)
    record_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def from_record(
        cls,
        record: VectorRecord,
        *,
        embedded: bool,
        embedding_fingerprint: str | None = None,
    ) -> "VectorRecordArtifactInspection":
        metadata = dict(record.metadata)
        encoded = json.dumps(
            {
                "id": record.id,
                "text": record.text,
                "metadata": metadata,
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return cls(
            record_id=record.id,
            kb_id=_optional_string(metadata.get("kb_id")),
            document_id=_optional_string(metadata.get("document_id", metadata.get("file_id"))),
            revision_id=_optional_string(metadata.get("revision_id")),
            revision_number=_optional_int(metadata.get("revision_number")),
            revision_content_hash=_optional_string(metadata.get("revision_content_hash")),
            content_version_id=_optional_string(metadata.get("content_version_id")),
            content_manifest_hash=_optional_string(metadata.get("content_manifest_hash")),
            enabled=metadata.get("enabled") if isinstance(metadata.get("enabled"), bool) else None,
            embedded=embedded,
            embedding_fingerprint=embedding_fingerprint,
            record_hash=hashlib.sha256(encoded).hexdigest(),
        )


class VectorCollectionArtifactInspection(BaseModel):
    """Server-only backend binding plus canonical per-record build facts."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    backend_ref: str = Field(min_length=1, max_length=1024)
    records: tuple[VectorRecordArtifactInspection, ...] = ()

    @model_validator(mode="after")
    def _records_are_canonical(self) -> "VectorCollectionArtifactInspection":
        record_keys = tuple((record.kb_id or "", record.record_id) for record in self.records)
        if record_keys != tuple(sorted(set(record_keys))):
            raise ValueError("artifact records must be sorted and unique by kb_id and record_id")
        return self

    @property
    def record_count(self) -> int:
        return len(self.records)

    @property
    def embedded_record_count(self) -> int:
        return sum(record.embedded for record in self.records)


class VectorStore(ABC):
    @abstractmethod
    def upsert(self, collection: str, records: list[VectorRecord]) -> None: ...

    @abstractmethod
    def replace_by_file(
        self,
        collection: str,
        file_id: str,
        records: list[VectorRecord],
        *,
        kb_id: str | None = None,
    ) -> int:
        """Atomically replace one file's records after preparing all embeddings."""

    @abstractmethod
    def query(
        self,
        collection: str,
        text: str,
        *,
        top_k: int = 5,
        where: dict[str, Any] | None = None,
    ) -> list[ScoredRecord]: ...

    def prepare_query(self, text: str) -> RetrievalRequestContext:
        """Prepare an optional query vector once; legacy stores stay compatible."""

        from app.domain.retrieval.request_context import normalize_retrieval_query

        return RetrievalRequestContext(normalized_query=normalize_retrieval_query(text))

    def query_prepared(
        self,
        collection: str,
        text: str,
        context: RetrievalRequestContext,
        *,
        top_k: int = 5,
        where: dict[str, Any] | None = None,
    ) -> list[ScoredRecord]:
        """Consume a prepared query when supported, otherwise use legacy query."""

        context.require_query(text)
        return self.query(collection, text, top_k=top_k, where=where)

    @abstractmethod
    def query_identifiers(
        self,
        collection: str,
        text: str,
        *,
        top_k: int = 5,
        where: dict[str, Any] | None = None,
        diversify_sources: bool = False,
    ) -> list[ScoredRecord]:
        """Return exact generic identifier matches without provider semantics."""

    def query_terms(
        self,
        collection: str,
        query: str,
        terms: tuple[str, ...],
        *,
        top_k: int,
        where: dict[str, Any],
    ) -> list[ScoredRecord]:
        """Legacy stores without term lookup keep their existing dense recall."""
        return []

    @abstractmethod
    def delete_by_file(self, collection: str, file_id: str, *, kb_id: str | None = None) -> int: ...

    @abstractmethod
    def update_file_name(
        self,
        collection: str,
        file_id: str,
        file_name: str,
        *,
        kb_id: str | None = None,
    ) -> int: ...

    @abstractmethod
    def set_file_enabled(
        self,
        collection: str,
        file_id: str,
        enabled: bool,
        *,
        kb_id: str | None = None,
    ) -> int: ...

    @abstractmethod
    def count(self, collection: str) -> int: ...

    @abstractmethod
    def list_by_file(
        self,
        collection: str,
        file_id: str,
        *,
        kb_id: str | None = None,
        limit: int | None = None,
    ) -> list[VectorRecord]: ...

    def list_by_ids(
        self, collection: str, record_ids: tuple[str, ...], *, kb_id: str
    ) -> list[VectorRecord]:
        return []

    @abstractmethod
    def inspect_collection(self, collection: str) -> VectorCollectionArtifactInspection:
        """Return server-only immutable facts for candidate artifact validation."""

    @abstractmethod
    def collections(self) -> dict[str, int]: ...

    @abstractmethod
    def clear(self, collection: str | None = None) -> int: ...


def _optional_string(value: object) -> str | None:
    return str(value) if value is not None else None


def _optional_int(value: object) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
