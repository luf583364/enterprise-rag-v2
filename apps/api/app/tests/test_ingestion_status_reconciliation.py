from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.application.ingestion.ingestion_status_reconciliation import reconcile_stale_ingestion_jobs
from app.domain.ingestion.job_store import InMemoryIngestionJobStore
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.infrastructure.vector.base import VectorRecord
from app.infrastructure.vector.memory_store import InMemoryVectorStore


NOW = datetime(2026, 7, 22, 12, 0, tzinfo=UTC)


def _job(job_id: str, *, age_minutes: int, file_id: str | None = None) -> IngestionJob:
    updated_at = NOW - timedelta(minutes=age_minutes)
    return IngestionJob(
        job_id=job_id,
        kb_id="pdf",
        file_id=file_id or job_id,
        file_name=f"{job_id}.docx",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        status=IngestionStatus.uploaded,
        updated_at=updated_at,
        created_at=updated_at,
    )


def test_reconciliation_dry_run_does_not_mutate_stale_job() -> None:
    jobs = InMemoryIngestionJobStore()
    vectors = InMemoryVectorStore()
    jobs["stale"] = _job("stale", age_minutes=60)
    vectors.upsert(
        "kb_default",
        [
            VectorRecord(
                id="stale:1",
                text="retrievable evidence",
                metadata={"kb_id": "pdf", "file_id": "stale"},
            )
        ],
    )

    repairs = reconcile_stale_ingestion_jobs(
        job_store=jobs,
        vector_store=vectors,
        index_registry=None,
        default_collection="kb_default",
        clock=lambda: NOW,
    )

    assert [repair.file_id for repair in repairs] == ["stale"]
    assert repairs[0].applied is False
    assert jobs["stale"].status is IngestionStatus.uploaded


def test_reconciliation_applies_ready_state_and_appends_audit_log() -> None:
    jobs = InMemoryIngestionJobStore()
    vectors = InMemoryVectorStore()
    jobs["stale"] = _job("stale", age_minutes=60)
    vectors.upsert(
        "kb_default",
        [
            VectorRecord(
                id="stale:1",
                text="retrievable evidence",
                metadata={"kb_id": "pdf", "file_id": "stale"},
            )
        ],
    )

    repairs = reconcile_stale_ingestion_jobs(
        job_store=jobs,
        vector_store=vectors,
        index_registry=None,
        default_collection="kb_default",
        apply=True,
        clock=lambda: NOW,
    )

    assert repairs[0].applied is True
    assert jobs["stale"].status is IngestionStatus.ready
    assert jobs["stale"].stage == "ready"
    assert jobs["stale"].progress == 100
    assert jobs.read_logs("stale")[-1]["stage"] == "ready"
    assert "active chunks" in jobs.read_logs("stale")[-1]["message"]


def test_reconciliation_ignores_recent_missing_and_failed_jobs() -> None:
    jobs = InMemoryIngestionJobStore()
    vectors = InMemoryVectorStore()
    jobs["recent"] = _job("recent", age_minutes=2)
    jobs["missing"] = _job("missing", age_minutes=60)
    jobs["failed-log"] = _job("failed-log", age_minutes=60)
    jobs.append_log("failed-log", "failed", "ingestion failed")
    for file_id in ("recent", "failed-log"):
        vectors.upsert(
            "kb_default",
            [
                VectorRecord(
                    id=f"{file_id}:1",
                    text="retrievable evidence",
                    metadata={"kb_id": "pdf", "file_id": file_id},
                )
            ],
        )

    repairs = reconcile_stale_ingestion_jobs(
        job_store=jobs,
        vector_store=vectors,
        index_registry=None,
        default_collection="kb_default",
        apply=True,
        clock=lambda: NOW,
    )

    assert repairs == []
    assert all(job.status is IngestionStatus.uploaded for job in jobs.values())
