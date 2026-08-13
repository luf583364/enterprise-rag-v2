"""Ingestion job + status machine (fix package 四, P2 dispatch item 2).

The status machine is deterministic and the *only* place a job's lifecycle is
defined — `uploaded → parsing → chunked → indexed → ready`, with `failed`
reachable from any working state. Illegal transitions raise instead of being
silently coerced (V1 G-row lesson: ingestion that half-fails should land in an
explicit terminal state, not an ambiguous one)."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum

from typing import Any

from pydantic import BaseModel, Field


class IngestionStatus(str, Enum):
    uploaded = "uploaded"
    parsing = "parsing"
    chunked = "chunked"
    indexed = "indexed"
    pending_activation = "pending_activation"
    ready = "ready"
    needs_ocr = "needs_ocr"
    failed = "failed"


# P1-1 progress contract: terminal states always reach 100 and working states
# expose visible intermediate steps for pollers and admin file tables.
INGESTION_STAGE_PROGRESS: dict[IngestionStatus, int] = {
    IngestionStatus.uploaded: 5,
    IngestionStatus.parsing: 25,
    IngestionStatus.chunked: 50,
    IngestionStatus.indexed: 80,
    IngestionStatus.pending_activation: 100,
    IngestionStatus.ready: 100,
    IngestionStatus.needs_ocr: 100,
    IngestionStatus.failed: 100,
}


def progress_for_status(status: IngestionStatus) -> int:
    return INGESTION_STAGE_PROGRESS[status]


# Single source of allowed forward transitions; `failed` is reachable from any
# non-terminal working state and is itself terminal.
_ALLOWED: dict[IngestionStatus, set[IngestionStatus]] = {
    IngestionStatus.uploaded: {IngestionStatus.parsing, IngestionStatus.failed},
    IngestionStatus.parsing: {IngestionStatus.chunked, IngestionStatus.failed},
    IngestionStatus.chunked: {IngestionStatus.indexed, IngestionStatus.failed},
    IngestionStatus.indexed: {
        IngestionStatus.pending_activation,
        IngestionStatus.ready,
        IngestionStatus.failed,
    },
    IngestionStatus.pending_activation: set(),
    IngestionStatus.ready: set(),
    IngestionStatus.needs_ocr: set(),
    IngestionStatus.failed: set(),
}

for _status in (IngestionStatus.uploaded, IngestionStatus.parsing, IngestionStatus.chunked):
    _ALLOWED[_status].add(IngestionStatus.needs_ocr)


def _now() -> datetime:
    return datetime.now(timezone.utc)


class IllegalTransition(ValueError):
    """Raised when a job is asked to move to a status the machine forbids."""


class IngestionJob(BaseModel):
    job_id: str
    kb_id: str
    file_id: str
    file_name: str
    content_type: str
    content_hash: str | None = None
    knowledge_metadata: dict[str, Any] = Field(default_factory=dict)
    status: IngestionStatus = IngestionStatus.uploaded
    enabled: bool = True
    error: str | None = None
    # P1-1 async pipeline (additive, mirrored in apps/web/src/types/admin.ts):
    # stage echoes the working status while progress walks 0→100; both stay at
    # their defaults on the synchronous path so existing consumers see no
    # behavioral change until async upload lands.
    stage: str | None = None
    progress: int = 0
    created_at: datetime = Field(default_factory=_now)
    updated_at: datetime = Field(default_factory=_now)

    def model_post_init(self, __context: object) -> None:
        if self.stage is None:
            self.stage = self.status.value
        if self.progress <= 0:
            self.progress = progress_for_status(self.status)

    def can_transition_to(self, target: IngestionStatus) -> bool:
        return target in _ALLOWED[self.status]

    def transition_to(self, target: IngestionStatus, *, error: str | None = None) -> None:
        if not self.can_transition_to(target):
            raise IllegalTransition(f"{self.status.value} → {target.value} not allowed")
        self.status = target
        self.stage = target.value
        self.progress = progress_for_status(target)
        self.error = (
            error if target in {IngestionStatus.failed, IngestionStatus.needs_ocr} else None
        )
        self.updated_at = _now()

    def fail(self, reason: str) -> None:
        """Convenience terminal failure from whichever working state we're in."""
        self.transition_to(IngestionStatus.failed, error=reason)

    def needs_ocr(self, reason: str) -> None:
        """Controlled terminal state for PDFs that require OCR."""
        self.transition_to(IngestionStatus.needs_ocr, error=reason)
