"""Audited repair for stale ingestion rows that already have active evidence.

This module is deliberately outside the live query path.  It repairs the
historical persistence defect where synchronous ingestion wrote ``uploaded``
before processing, produced active vector records, but never wrote the
terminal job state back to a copy-on-write durable store.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.domain.ingestion.models import IngestionStatus

_WORKING = {
    IngestionStatus.uploaded.value,
    IngestionStatus.parsing.value,
    IngestionStatus.chunked.value,
    IngestionStatus.indexed.value,
}
_FAILED = {IngestionStatus.failed.value, IngestionStatus.needs_ocr.value}


class IngestionStatusRepair(BaseModel):
    model_config = ConfigDict(frozen=True)

    job_id: str
    file_id: str
    kb_id: str
    previous_status: str
    repaired_status: str = IngestionStatus.ready.value
    active_collection: str
    active_chunk_count: int
    latest_log_stage: str | None = None
    applied: bool = False


def reconcile_stale_ingestion_jobs(
    *,
    job_store: Any,
    vector_store: Any,
    index_registry: Any | None,
    default_collection: str,
    apply: bool = False,
    stale_after: timedelta = timedelta(minutes=10),
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> list[IngestionStatusRepair]:
    """Find or repair stale working jobs backed by active retrievable chunks.

    The rule is intentionally conservative: terminal/errored/recent jobs are
    untouched, and staging-only data never qualifies.  ``apply=False`` is a
    dry run.  Applied repairs append an ingest log when the store supports it.
    """

    now = _as_utc(clock())
    repairs: list[IngestionStatusRepair] = []
    for job in job_store.values():
        status = _status_value(job)
        if status not in _WORKING or getattr(job, "error", None):
            continue
        if now - _as_utc(job.updated_at) < stale_after:
            continue

        latest_log_stage = _latest_log_stage(job_store, job.job_id)
        if latest_log_stage in _FAILED:
            continue

        active_collection = _active_collection(
            index_registry=index_registry,
            kb_id=job.kb_id,
            default_collection=default_collection,
        )
        active_chunk_count = len(
            vector_store.list_by_file(active_collection, job.file_id, kb_id=job.kb_id)
        )
        if active_chunk_count <= 0:
            continue

        repair = IngestionStatusRepair(
            job_id=job.job_id,
            file_id=job.file_id,
            kb_id=job.kb_id,
            previous_status=status,
            active_collection=active_collection,
            active_chunk_count=active_chunk_count,
            latest_log_stage=latest_log_stage,
            applied=apply,
        )
        repairs.append(repair)
        if not apply:
            continue

        repaired = job.model_copy(
            update={
                "status": IngestionStatus.ready,
                "stage": IngestionStatus.ready.value,
                "progress": 100,
                "error": None,
                "updated_at": now,
            }
        )
        job_store[repaired.job_id] = repaired
        append_log = getattr(job_store, "append_log", None)
        if callable(append_log):
            append_log(
                repaired.job_id,
                IngestionStatus.ready.value,
                "reconciled stale persisted status: "
                f"{active_collection} contains {active_chunk_count} active chunks",
            )
    return repairs


def _active_collection(*, index_registry: Any | None, kb_id: str, default_collection: str) -> str:
    if index_registry is None:
        return default_collection
    return str(index_registry.active_collection(kb_id))


def _latest_log_stage(job_store: Any, job_id: str) -> str | None:
    reader = getattr(job_store, "read_logs", None)
    if not callable(reader):
        return None
    logs = list(reader(job_id))
    if not logs:
        return None
    return str(logs[-1].get("stage") or "").strip().lower() or None


def _status_value(job: Any) -> str:
    status = getattr(job, "status", "")
    return str(getattr(status, "value", status))


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
