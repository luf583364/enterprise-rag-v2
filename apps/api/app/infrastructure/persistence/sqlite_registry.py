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

from datetime import datetime, timezone
from typing import Any

from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.domain.knowledge_base.registry import (
    DuplicateKnowledgeBase,
    KnowledgeBase,
    KnowledgeBaseClassificationStatus,
)
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import IngestLogRow, IngestionJobRow, KnowledgeBaseRow
from sqlalchemy import delete, func, select, update


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class SqliteKnowledgeRegistry:
    """Durable KB registry. Same protocol as InMemoryKnowledgeRegistry."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._sessions = session_factory

    def create(
        self,
        kb_id: str,
        name: str,
        *,
        owner_actor_id: str | None = None,
        owner_display_name: str | None = None,
    ) -> KnowledgeBase:
        """Deleted IDs remain reserved for their original files, versions and grants."""
        with self._sessions() as session:
            if session.get(KnowledgeBaseRow, kb_id) is not None:
                raise DuplicateKnowledgeBase(kb_id)
            now = _now_iso()
            row = KnowledgeBaseRow(
                kb_id=kb_id,
                name=name,
                owner_actor_id=owner_actor_id,
                owner_display_name=owner_display_name,
                collection_name=f"kb_{kb_id}",
                status="active",
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            session.commit()
            return _to_kb(row)

    def get(self, kb_id: str) -> KnowledgeBase | None:
        """Only active entries are visible to callers."""
        with self._sessions() as session:
            row = session.get(KnowledgeBaseRow, kb_id)
            if row is None or row.status != "active":
                return None
            return _to_kb(row)

    def list(self) -> list[KnowledgeBase]:
        """All active KBs ordered by created_at."""
        with self._sessions() as session:
            rows = session.scalars(
                select(KnowledgeBaseRow)
                .where(KnowledgeBaseRow.status == "active")
                .order_by(KnowledgeBaseRow.created_at, KnowledgeBaseRow.kb_id)
            ).all()
            return [_to_kb(row) for row in rows]

    def archived(self) -> list[tuple[KnowledgeBase, bool]]:
        with self._sessions() as session:
            rows = session.scalars(
                select(KnowledgeBaseRow)
                .where(KnowledgeBaseRow.status.in_(("archived", "purging")))
                .order_by(KnowledgeBaseRow.updated_at.desc(), KnowledgeBaseRow.kb_id)
            )
            return [(_to_kb(row), row.status == "purging") for row in rows]

    def delete(self, kb_id: str) -> bool:
        return self._transition(kb_id, "active", "archived")

    def restore(self, kb_id: str, version: int) -> bool:
        return self._transition(kb_id, "archived", "active", version)

    def _transition(self, kb_id: str, before: str, after: str, version: int | None = None) -> bool:
        statement = update(KnowledgeBaseRow).where(
            KnowledgeBaseRow.kb_id == kb_id, KnowledgeBaseRow.status == before
        )
        if version is not None:
            statement = statement.where(KnowledgeBaseRow.row_version == version)
        with self._sessions() as session:
            result = session.execute(
                statement.values(
                    status=after,
                    row_version=KnowledgeBaseRow.row_version + 1,
                    updated_at=_now_iso(),
                )
            )
            session.commit()
            return result.rowcount == 1


class SqliteIngestionJobStore:
    """Dict-compatible durable replacement for `container.jobs`."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._sessions = session_factory

    def __setitem__(self, job_id: str, job: IngestionJob) -> None:
        """Upsert IngestionJobRow by job_id (status enum → value, timestamps
        ISO). file_id uniqueness: replacing a file's job row on reprocess is
        an upsert keyed by job_id — old rows for the same file are removed."""
        with self._sessions() as session:
            old_rows = session.scalars(
                select(IngestionJobRow).where(
                    IngestionJobRow.file_id == job.file_id,
                    IngestionJobRow.job_id != job_id,
                )
            ).all()
            for old in old_rows:
                session.execute(delete(IngestLogRow).where(IngestLogRow.job_id == old.job_id))
                session.delete(old)

            row = session.get(IngestionJobRow, job_id)
            if row is None:
                row = IngestionJobRow(job_id=job_id)
                session.add(row)
            _write_job(row, job)
            session.commit()

    def get(self, job_id: str, default: IngestionJob | None = None) -> IngestionJob | None:
        with self._sessions() as session:
            row = session.get(IngestionJobRow, job_id)
            return _to_job(row) if row is not None else default

    def values(self) -> list[IngestionJob]:
        """All jobs ordered by created_at (drives file lists + summary)."""
        with self._sessions() as session:
            rows = session.scalars(
                select(IngestionJobRow).order_by(IngestionJobRow.created_at, IngestionJobRow.job_id)
            ).all()
            return [_to_job(row) for row in rows]

    def pop(self, job_id: str, default: IngestionJob | None = None) -> IngestionJob | None:
        """Delete the row (and its ingest_logs), returning the job or default."""
        with self._sessions() as session:
            row = session.get(IngestionJobRow, job_id)
            if row is None:
                return default
            job = _to_job(row)
            session.execute(delete(IngestLogRow).where(IngestLogRow.job_id == job_id))
            session.delete(row)
            session.commit()
            return job

    def __len__(self) -> int:
        with self._sessions() as session:
            return int(session.scalar(select(func.count()).select_from(IngestionJobRow)) or 0)

    def __contains__(self, job_id: str) -> bool:
        return self.get(job_id) is not None

    # --- P1-1 async pipeline additions ---------------------------------------

    def append_log(self, job_id: str, stage: str, message: str) -> None:
        """Insert an IngestLogRow (ts=now ISO)."""
        with self._sessions() as session:
            session.add(IngestLogRow(job_id=job_id, ts=_now_iso(), stage=stage, message=message))
            session.commit()

    def read_logs(self, job_id: str, *, limit: int = 200) -> list[dict[str, str]]:
        """[{ts, stage, message}] oldest→newest for GET /api/documents/{id}/logs."""
        with self._sessions() as session:
            rows = session.scalars(
                select(IngestLogRow)
                .where(IngestLogRow.job_id == job_id)
                .order_by(IngestLogRow.id)
                .limit(limit)
            ).all()
            return [{"ts": row.ts, "stage": row.stage, "message": row.message} for row in rows]

    def find_by_content_hash(self, kb_id: str, content_hash: str) -> IngestionJob | None:
        with self._sessions() as session:
            row = session.scalars(
                select(IngestionJobRow)
                .where(
                    IngestionJobRow.kb_id == kb_id,
                    IngestionJobRow.content_hash == content_hash,
                    IngestionJobRow.status != IngestionStatus.failed.value,
                )
                .order_by(IngestionJobRow.created_at, IngestionJobRow.job_id)
            ).first()
            return _to_job(row) if row is not None else None


class SqliteQualityStatsStore:
    """Dict-compatible durable replacement for `container.file_quality_stats`
    (persists into IngestionJobRow.quality_stats_json keyed by file_id)."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._sessions = session_factory

    def __setitem__(self, file_id: str, stats: dict[str, int]) -> None:
        with self._sessions() as session:
            row = _get_job_by_file_id(session, file_id)
            if row is None:
                return
            row.quality_stats_json = dict(stats)
            session.commit()

    def get(self, file_id: str, default: Any = None) -> dict[str, int] | Any:
        with self._sessions() as session:
            row = _get_job_by_file_id(session, file_id)
            if row is None or row.quality_stats_json is None:
                return default
            return dict(row.quality_stats_json)

    def pop(self, file_id: str, default: Any = None) -> dict[str, int] | Any:
        with self._sessions() as session:
            row = _get_job_by_file_id(session, file_id)
            if row is None or row.quality_stats_json is None:
                return default
            stats = dict(row.quality_stats_json)
            row.quality_stats_json = None
            session.commit()
            return stats


def _to_kb(row: KnowledgeBaseRow) -> KnowledgeBase:
    created_at = row.created_at or None
    return KnowledgeBase(
        kb_id=row.kb_id,
        name=row.name,
        owner_actor_id=row.owner_actor_id,
        owner_display_name=row.owner_display_name,
        collection_name=row.collection_name,
        created_at=created_at,
        updated_at=row.updated_at or created_at,
        active_release_id=row.active_release_id,
        row_version=row.row_version,
        emergency_disabled=row.emergency_disabled,
        migration_state=row.migration_state,
        owner_department_id=row.owner_department_id,
        classification_status=KnowledgeBaseClassificationStatus(row.classification_status),
        governance_revision=row.governance_revision,
    )


def _to_job(row: IngestionJobRow) -> IngestionJob:
    return IngestionJob(
        job_id=row.job_id,
        kb_id=row.kb_id,
        file_id=row.file_id,
        file_name=row.file_name,
        content_type=row.content_type,
        content_hash=row.content_hash,
        knowledge_metadata=row.knowledge_metadata_json or {},
        status=row.status,
        enabled=row.enabled,
        error=row.error,
        stage=row.stage,
        progress=row.progress,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _write_job(row: IngestionJobRow, job: IngestionJob) -> None:
    row.kb_id = job.kb_id
    row.file_id = job.file_id
    row.file_name = job.file_name
    row.content_type = job.content_type
    row.content_hash = job.content_hash
    row.knowledge_metadata_json = dict(job.knowledge_metadata)
    row.status = job.status.value
    row.enabled = job.enabled
    row.stage = job.stage
    row.progress = job.progress
    row.error = job.error
    row.created_at = job.created_at.isoformat()
    row.updated_at = job.updated_at.isoformat()


def _get_job_by_file_id(session: Any, file_id: str) -> IngestionJobRow | None:
    return session.scalars(
        select(IngestionJobRow).where(IngestionJobRow.file_id == file_id)
    ).first()
