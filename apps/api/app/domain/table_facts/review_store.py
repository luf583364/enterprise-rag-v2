"""Mapping review queue (TM-1).

Holds tables whose inferred mapping wasn't confident enough to auto-apply. Keyed
by signature_hash so a *table type* is queued once, not once per table — the
human confirms a new type a single time and the result is reused. The pending
item keeps enough to review without re-parsing (headers, title, sample preview,
reasons, the proposed candidate).
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from pydantic import BaseModel, Field

from app.domain.table_facts.models import TableInferenceResult


class PendingReview(BaseModel):
    signature_hash: str
    parser_family: str = "unknown"
    table_id: str
    decision: str
    result: TableInferenceResult
    sample_headers: list[str] = Field(default_factory=list)
    sample_title: str | None = None
    preview_html: str | None = None
    occurrences: int = 1


class ReviewStore(ABC):
    @abstractmethod
    def enqueue(self, item: PendingReview) -> None: ...

    @abstractmethod
    def list_pending(self) -> list[PendingReview]: ...

    @abstractmethod
    def get(self, signature_hash: str) -> PendingReview | None: ...

    @abstractmethod
    def resolve(self, signature_hash: str) -> PendingReview | None: ...


class InMemoryReviewStore(ReviewStore):
    def __init__(self) -> None:
        self._pending: dict[str, PendingReview] = {}

    def enqueue(self, item: PendingReview) -> None:
        existing = self._pending.get(item.signature_hash)
        if existing is not None:
            existing.occurrences += 1  # same shape seen again; don't re-queue
            return
        self._pending[item.signature_hash] = item

    def list_pending(self) -> list[PendingReview]:
        return list(self._pending.values())

    def get(self, signature_hash: str) -> PendingReview | None:
        return self._pending.get(signature_hash)

    def resolve(self, signature_hash: str) -> PendingReview | None:
        return self._pending.pop(signature_hash, None)
