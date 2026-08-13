"""Admin KB-management routes (P4-C), gated by FF_V2_UI **and** require_api_key.

Skeleton: KB list/create/get + per-KB file list/detail + summary are wired to the
in-memory registry/jobs. File lifecycle (enable/disable/delete/download/reprocess)
and vector ops are implemented against the existing
FileStore / IngestionService / VectorStore. The route + DTO + auth surface is final.

Iron law #9/#10: results never leak absolute paths / internal ids beyond the DTO.
"""

from __future__ import annotations

import uuid
from io import BytesIO
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse

from app.api.auth import require_api_key
from app.application.outbox_worker import drain
from app.application.container import Container, get_container
from app.core.flags import require_flag
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.domain.knowledge_base.registry import KnowledgeBase
from app.domain.knowledge_base.registry import DuplicateKnowledgeBase
from app.domain.identity.models import IdentityPrincipal
from app.domain.observability.models import AuditRecord
from app.schemas.admin import (
    ActionResult,
    AdminChunk,
    AdminFile,
    AdminKb,
    AdminSummary,
    CollectionStat,
    CreateKbRequest,
    FileChunksResponse,
)

router = APIRouter(
    prefix="/api/admin",
    tags=["admin"],
    dependencies=[Depends(require_flag("ui")), Depends(require_api_key)],
)


def _files_for_kb(container: Container, kb_id: str) -> list[AdminFile]:
    return [_admin_file(container, job) for job in container.jobs.values() if job.kb_id == kb_id]


def _admin_kb(
    container: Container, kb: KnowledgeBase, counts: dict[str, int] | None = None
) -> AdminKb:
    created_at = kb.created_at or _first_job_created_at(container, kb.kb_id)
    updated_at = kb.updated_at or created_at
    return AdminKb(
        kb_id=kb.kb_id,
        name=kb.name,
        owner_actor_id=kb.owner_actor_id,
        owner_display_name=kb.owner_display_name,
        file_count=(counts or {}).get(kb.kb_id, 0),
        created_at=created_at,
        updated_at=updated_at,
    )


def _admin_file(container: Container, job: IngestionJob) -> AdminFile:
    enabled = container.file_store.is_enabled(job.kb_id, job.file_id, default=job.enabled)
    job.enabled = enabled
    chunk_count = len(_records_for_file(container, job))
    return AdminFile(
        file_id=job.file_id,
        kb_id=job.kb_id,
        filename=job.file_name,
        content_type=job.content_type,
        size_bytes=container.file_store.size_bytes(job.kb_id, job.file_id),
        status=job.status.value,
        enabled=enabled,
        error=job.error,
        chunk_count=chunk_count,
        stage=job.stage,
        progress=job.progress,
        uploaded_at=job.created_at,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


# ---- KB CRUD -------------------------------------------------------------


@router.get("/kb", response_model=list[AdminKb])
def list_kbs(container: Container = Depends(get_container)) -> list[AdminKb]:
    counts: dict[str, int] = {}
    for job in container.jobs.values():
        counts[job.kb_id] = counts.get(job.kb_id, 0) + 1
    return [_admin_kb(container, kb, counts) for kb in container.kb_registry.list()]


@router.post("/kb", response_model=AdminKb, status_code=status.HTTP_201_CREATED)
def create_kb(
    req: CreateKbRequest,
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_api_key),
) -> AdminKb:
    try:
        kb = container.kb_registry.create(
            req.kb_id,
            req.name,
            owner_actor_id=principal.user_id,
            owner_display_name=principal.display_name or principal.username,
        )
    except DuplicateKnowledgeBase as exc:
        raise HTTPException(status_code=409, detail=f"kb already exists: {exc}") from None
    return _admin_kb(container, kb)


@router.delete("/kb/{kb_id}", response_model=ActionResult)
def delete_kb(kb_id: str, container: Container = Depends(get_container)) -> ActionResult:
    if container.kb_registry.get(kb_id) is None:
        raise HTTPException(status_code=404, detail="kb not found")
    jobs = [job for job in container.jobs.values() if job.kb_id == kb_id]
    vector_deleted = 0
    facts_deleted = 0
    raw_deleted = 0
    for job in jobs:
        vector_deleted += _delete_file_vectors(container, job)
        facts_deleted += container.table_fact_repo.delete_by_file(job.file_id)
        raw_deleted += int(container.file_store.delete(job.kb_id, job.file_id))
        container.file_quality_stats.pop(job.file_id, None)
        container.jobs.pop(job.job_id, None)
    raw_deleted += container.file_store.delete_kb(kb_id)
    container.kb_registry.delete(kb_id)
    return ActionResult(
        detail=f"deleted kb {kb_id}",
        fields={
            "jobs_deleted": str(len(jobs)),
            "vectors_deleted": str(vector_deleted),
            "facts_deleted": str(facts_deleted),
            "raw_files_deleted": str(raw_deleted),
        },
    )


# ---- Files (lifecycle) ---------------------------------------------------


@router.get("/kb/{kb_id}/files", response_model=list[AdminFile])
def list_files(kb_id: str, container: Container = Depends(get_container)) -> list[AdminFile]:
    if container.kb_registry.get(kb_id) is None:
        raise HTTPException(status_code=404, detail="kb not found")
    return _files_for_kb(container, kb_id)


@router.get("/files/{file_id}", response_model=AdminFile)
def get_file(file_id: str, container: Container = Depends(get_container)) -> AdminFile:
    return _admin_file(container, _job_by_file(container, file_id))


@router.post("/files/{file_id}/enable", response_model=ActionResult)
def enable_file(
    file_id: str,
    enabled: bool = True,
    container: Container = Depends(get_container),
) -> ActionResult:
    job = _job_by_file(container, file_id)
    # The switch controls whether the existing derived records participate in
    # retrieval. It must not turn a reversible preference into a destructive
    # delete/re-ingest cycle; only DELETE /files/{file_id} removes artifacts.
    job.enabled = enabled
    container.file_store.set_enabled(job.kb_id, file_id, enabled)
    container.jobs[job.job_id] = job
    vectors_updated = sum(
        container.vector_store.set_file_enabled(collection, file_id, enabled)
        for collection in _collections_for_file(container, job)
    )
    return ActionResult(
        detail=f"{'enabled' if enabled else 'disabled'} file {file_id}",
        fields={
            "enabled": str(enabled).lower(),
            "vectors_updated": str(vectors_updated),
            "status": job.status.value,
            "progress": str(job.progress),
        },
    )


@router.delete("/files/{file_id}", response_model=ActionResult)
def delete_file(file_id: str, container: Container = Depends(get_container)) -> ActionResult:
    job = _job_by_file(container, file_id)
    vectors_deleted = _delete_file_vectors(container, job)
    facts_deleted = container.table_fact_repo.delete_by_file(file_id)
    raw_deleted = container.file_store.delete(job.kb_id, file_id)
    container.file_quality_stats.pop(file_id, None)
    container.jobs.pop(job.job_id, None)
    return ActionResult(
        detail=f"deleted file {file_id}",
        fields={
            "vectors_deleted": str(vectors_deleted),
            "facts_deleted": str(facts_deleted),
            "raw_deleted": str(raw_deleted).lower(),
        },
    )


@router.get("/files/{file_id}/download")
def download_file(file_id: str, container: Container = Depends(get_container)) -> StreamingResponse:
    job = _job_by_file(container, file_id)
    data = container.file_store.read(job.kb_id, file_id)
    if data is None:
        raise HTTPException(status_code=404, detail="raw file not found")
    filename = quote(job.file_name, safe="")
    return StreamingResponse(
        BytesIO(data),
        media_type=job.content_type or "application/octet-stream",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )


@router.post("/files/{file_id}/reprocess", response_model=ActionResult)
def reprocess_file(file_id: str, container: Container = Depends(get_container)) -> ActionResult:
    job = _job_by_file(container, file_id)
    result = _reprocess_job(container, job, enabled=job.enabled)
    if result.job.status not in {IngestionStatus.ready, IngestionStatus.pending_activation}:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "reprocess_failed",
                "message": "reprocessing failed; the previous queryable version was restored",
                "file_id": file_id,
                "failed_status": result.job.status.value,
                "reason": result.job.error or "reprocessing did not become queryable",
            },
        )
    return ActionResult(
        detail=f"reprocessed file {file_id}",
        fields={
            "status": result.job.status.value,
            "chunk_count": str(result.chunk_count),
            "fact_count": str(result.fact_count),
        },
    )


@router.get("/files/{file_id}/chunks", response_model=FileChunksResponse)
def file_chunks(file_id: str, container: Container = Depends(get_container)) -> FileChunksResponse:
    _job_by_file(container, file_id)
    job = _job_by_file(container, file_id)
    records = _records_for_file(container, job)
    return FileChunksResponse(
        file_id=file_id,
        chunks=[
            AdminChunk(
                chunk_id=record.id,
                text_preview=" ".join(record.text.split())[:240],
                chunk_type=str(record.metadata.get("chunk_type") or ""),
                page=record.metadata.get("page"),
                source_span=record.metadata.get("source_span"),
            )
            for record in records
        ],
        quality_stats=container.file_quality_stats.get(file_id, {}),
    )


# ---- Vector / collections ------------------------------------------------


@router.get("/vector/collections", response_model=list[CollectionStat])
def vector_collections(container: Container = Depends(get_container)) -> list[CollectionStat]:
    return [
        CollectionStat(collection=collection, vector_count=count)
        for collection, count in sorted(container.vector_store.collections().items())
    ]


@router.post("/vector/clear", response_model=ActionResult)
def vector_clear(
    collection: str | None = Query(default=None),
    container: Container = Depends(get_container),
) -> ActionResult:
    deleted = container.vector_store.clear(collection)
    _record_vector_clear_audit(container, deleted, collection)
    return ActionResult(
        detail="cleared vector collection" if collection else "cleared all vector collections",
        fields={"collection": collection or "*", "vectors_deleted": str(deleted)},
    )


# ---- Summary -------------------------------------------------------------


@router.get("/summary", response_model=AdminSummary)
def summary(container: Container = Depends(get_container)) -> AdminSummary:
    kb_ids = {kb.kb_id for kb in container.kb_registry.list()}
    return AdminSummary(
        kb_count=len(kb_ids),
        file_count=len(container.jobs),
        collection_count=len(container.vector_store.collections()),
    )


def _job_by_file(container: Container, file_id: str) -> IngestionJob:
    for job in container.jobs.values():
        if job.file_id == file_id:
            return job
    raise HTTPException(status_code=404, detail="file not found")


def _reprocess_job(container: Container, job: IngestionJob, *, enabled: bool):
    path = container.file_store.path_for_file(job.kb_id, job.file_id)
    if path is None:
        raise HTTPException(status_code=404, detail="raw file not found")
    previous = job.model_copy(deep=True)
    previous_quality = container.file_quality_stats.get(job.file_id)
    previous_raw_enabled = container.file_store.is_enabled(
        job.kb_id,
        job.file_id,
        default=job.enabled,
    )
    fresh = IngestionJob(
        job_id=job.job_id,
        kb_id=job.kb_id,
        file_id=job.file_id,
        file_name=job.file_name,
        content_type=job.content_type,
        content_hash=job.content_hash,
        knowledge_metadata=dict(job.knowledge_metadata),
        enabled=enabled,
        created_at=job.created_at,
    )
    container.file_store.set_enabled(job.kb_id, job.file_id, enabled)
    container.jobs[job.job_id] = fresh
    result = container.ingestion_service.ingest(fresh, path=str(path))
    # SQLite job stores persist a detached value.  Reprocessing mutates
    # ``fresh`` in the ingestion service, so explicitly commit the returned
    # terminal state instead of leaving the durable row at uploaded/5%.
    if result.job.status in {IngestionStatus.ready, IngestionStatus.pending_activation}:
        container.jobs[result.job.job_id] = result.job
        if result.quality_stats is not None:
            container.file_quality_stats[job.file_id] = result.quality_stats
        return result

    # The publisher has already restored vectors/table facts. Restore the API
    # state snapshot as the same transaction boundary so callers never see a
    # failed replacement masquerading as the previous ready job.
    container.jobs[previous.job_id] = previous
    container.file_store.set_enabled(job.kb_id, job.file_id, previous_raw_enabled)
    if previous_quality is not None:
        container.file_quality_stats[job.file_id] = previous_quality
    else:
        container.file_quality_stats.pop(job.file_id, None)
    return result


def _collection_for_kb(container: Container, kb_id: str | None) -> str:
    resolver = getattr(container, "collection_for_kb", None)
    if resolver is not None:
        return str(resolver(kb_id))
    return container.collection


def _ingestion_collection_for_kb(container: Container, kb_id: str | None) -> str:
    """The collection that receives direct file ingestion (normally staging)."""
    service = getattr(container, "ingestion_service", None)
    resolver = getattr(service, "collection_for_kb", None)
    if callable(resolver):
        return str(resolver(kb_id))
    return _collection_for_kb(container, kb_id)


def _collections_for_file(container: Container, job: IngestionJob) -> list[str]:
    """All known collections containing this file, staging first.

    Direct uploads land in a KB staging collection while completed index
    versions live in the active collection. Management operations must inspect
    both, otherwise a ready upload renders with zero chunks and lifecycle
    actions leave stale vector records behind.
    """
    candidates = dict.fromkeys(
        (
            _ingestion_collection_for_kb(container, job.kb_id),
            _collection_for_kb(container, job.kb_id),
        )
    )
    return [
        collection
        for collection in candidates
        if container.vector_store.list_by_file(collection, job.file_id)
    ]


def _records_for_file(container: Container, job: IngestionJob):
    """Return one authoritative file view, preferring its latest staging copy."""
    collections = _collections_for_file(container, job)
    if not collections:
        return []
    return container.vector_store.list_by_file(collections[0], job.file_id)


def _delete_file_vectors(container: Container, job: IngestionJob) -> int:
    return sum(
        container.vector_store.delete_by_file(collection, job.file_id)
        for collection in _collections_for_file(container, job)
    )


def _first_job_created_at(container: Container, kb_id: str):
    created_at = [job.created_at for job in container.jobs.values() if job.kb_id == kb_id]
    return min(created_at) if created_at else None


def _record_vector_clear_audit(container: Container, deleted: int, collection: str | None) -> None:
    record = AuditRecord(
        request_id=str(uuid.uuid4()),
        db_slot="vector",
        query_id="vector_clear",
        query_type="admin_vector_clear",
        slot_keys=["collection"] if collection else [],
        row_count=deleted,
        outcome="ok",
        reason="admin_clear",
        latency_ms=0,
        release_id=container.release_id,
    )
    outbox = getattr(container, "outbox", None)
    if outbox is not None:
        try:
            outbox.enqueue("audit", record.model_dump(mode="json"))
            drain(outbox, container.observability_sink, batch=10)
        except Exception:
            return None
        return None
    try:
        container.observability_sink.record_audit(record)
    except Exception:
        return None
