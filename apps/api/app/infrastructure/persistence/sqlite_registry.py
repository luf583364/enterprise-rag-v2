"""SQLite-backed KB registry + ingestion-job/quality stores (P0-1 skeleton).

Contract owner: Claude (docs/decisions/p0_p4_alignment_plan.md §P0-1).
Implementation: Codex. Every method body below is a spec — replace the
NotImplementedError with the described behavior, keep the signature.

Design notes (from V1's proven knowledge_registry.db):
- KB and job rows are the durable source of truth; vectors are derived and
  rebuildable from raw files (iron law #8).
- `SqliteKnowledgeRegistry` is a drop-in for
  domain.knowledge_base.registry.InMemoryKnowledgeRegistry (same 4 methods,
  same DuplicateKnowledgeBase semantics).
- `SqliteIngestionJobStore` / `SqliteQualityStatsStore` are **dict-compatible**
  on purpose: api/documents.py and api/admin.py drive `container.jobs` and
  `container.file_quality_stats` purely through `[k]=v / .get / .values /
  .pop / len()`. Matching that interface means the container swap requires
  ZERO route changes — implement these five dunders/methods faithfully and
  every existing endpoint becomes durable for free.
"""

from __future__ import annotations

from typing import Any

from app.domain.ingestion.models import IngestionJob
from app.domain.knowledge_base.registry import KnowledgeBase
from app.infrastructure.persistence.db import SessionFactory


class SqliteKnowledgeRegistry:
    """Durable KB registry. Same protocol as InMemoryKnowledgeRegistry."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._sessions = session_factory

    def create(self, kb_id: str, name: str) -> KnowledgeBase:
        """Insert KnowledgeBaseRow (status=active, collection_name=f"kb_{kb_id}").
        Raise DuplicateKnowledgeBase when a non-deleted row exists; re-creating
        over a soft-deleted row reactivates it."""
        raise NotImplementedError("P0-1: Codex implements (see plan doc)")

    def get(self, kb_id: str) -> KnowledgeBase | None:
        """Return the KB when present and status != 'deleted', else None."""
        raise NotImplementedError("P0-1: Codex implements")

    def list(self) -> list[KnowledgeBase]:
        """All non-deleted KBs ordered by created_at."""
        raise NotImplementedError("P0-1: Codex implements")

    def delete(self, kb_id: str) -> bool:
        """Soft-delete (status='deleted'). False when absent/already deleted."""
        raise NotImplementedError("P0-1: Codex implements")


class SqliteIngestionJobStore:
    """Dict-compatible durable replacement for `container.jobs`."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._sessions = session_factory

    def __setitem__(self, job_id: str, job: IngestionJob) -> None:
        """Upsert IngestionJobRow by job_id (status enum → value, timestamps
        ISO). file_id uniqueness: replacing a file's job row on reprocess is
        an upsert keyed by job_id — old rows for the same file are removed."""
        raise NotImplementedError("P0-1: Codex implements")

    def get(self, job_id: str, default: IngestionJob | None = None) -> IngestionJob | None:
        raise NotImplementedError("P0-1: Codex implements")

    def values(self) -> list[IngestionJob]:
        """All jobs ordered by created_at (drives file lists + summary)."""
        raise NotImplementedError("P0-1: Codex implements")

    def pop(self, job_id: str, default: IngestionJob | None = None) -> IngestionJob | None:
        """Delete the row (and its ingest_logs), returning the job or default."""
        raise NotImplementedError("P0-1: Codex implements")

    def __len__(self) -> int:
        raise NotImplementedError("P0-1: Codex implements")

    def __contains__(self, job_id: str) -> bool:
        raise NotImplementedError("P0-1: Codex implements")

    # --- P1-1 async pipeline additions ---------------------------------------

    def append_log(self, job_id: str, stage: str, message: str) -> None:
        """Insert an IngestLogRow (ts=now ISO)."""
        raise NotImplementedError("P1-1: Codex implements")

    def read_logs(self, job_id: str, *, limit: int = 200) -> list[dict[str, str]]:
        """[{ts, stage, message}] oldest→newest for GET /api/documents/{id}/logs."""
        raise NotImplementedError("P1-1: Codex implements")


class SqliteQualityStatsStore:
    """Dict-compatible durable replacement for `container.file_quality_stats`
    (persists into IngestionJobRow.quality_stats_json keyed by file_id)."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._sessions = session_factory

    def __setitem__(self, file_id: str, stats: dict[str, int]) -> None:
        raise NotImplementedError("P0-1: Codex implements")

    def get(self, file_id: str, default: Any = None) -> dict[str, int] | Any:
        raise NotImplementedError("P0-1: Codex implements")

    def pop(self, file_id: str, default: Any = None) -> dict[str, int] | Any:
        raise NotImplementedError("P0-1: Codex implements")
