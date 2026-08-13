"""VectorStore abstraction (P2 dispatch item 4).

One interface so dev can run on an in-memory / Chroma store and prod can swap to
Qdrant without touching domain code. Records carry a `metadata` dict that always
includes the chunk metadata (kb_id/file_id/chunk_type/schema_version) so that
structured `where`-filtering can run *before* similarity — the C-row layering
fix: a `kb_id`/`chunk_type` filter outranks pure vector recall."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel, Field


class VectorRecord(BaseModel):
    id: str
    text: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class ScoredRecord(BaseModel):
    record: VectorRecord
    score: float


class VectorStore(ABC):
    @abstractmethod
    def upsert(self, collection: str, records: list[VectorRecord]) -> None: ...

    @abstractmethod
    def replace_by_file(
        self,
        collection: str,
        file_id: str,
        records: list[VectorRecord],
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

    @abstractmethod
    def query_identifiers(
        self,
        collection: str,
        text: str,
        *,
        top_k: int = 5,
        where: dict[str, Any] | None = None,
    ) -> list[ScoredRecord]:
        """Return exact generic identifier matches without provider semantics."""

    @abstractmethod
    def delete_by_file(self, collection: str, file_id: str) -> int: ...

    @abstractmethod
    def update_file_name(self, collection: str, file_id: str, file_name: str) -> int: ...

    @abstractmethod
    def set_file_enabled(self, collection: str, file_id: str, enabled: bool) -> int: ...

    @abstractmethod
    def count(self, collection: str) -> int: ...

    @abstractmethod
    def list_by_file(self, collection: str, file_id: str) -> list[VectorRecord]: ...

    @abstractmethod
    def collections(self) -> dict[str, int]: ...

    @abstractmethod
    def clear(self, collection: str | None = None) -> int: ...
