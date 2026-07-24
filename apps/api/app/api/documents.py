"""Document ingestion + table-fact read routes gated by FF_V2_TABLE_FACTS.

`GET .../table-facts?company=` is the D5 read path: it returns rows for exactly
that company, or an empty list (which the answer layer renders as "not found",
never a fabrication). Upload accepts multipart file bytes, validates them,
stores the raw source file, then ingests from the saved path.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile

from app.api import upload_security
from app.api.upload_security import UploadRejected
from app.application.container import Container, get_container
from app.core.flags import require_flag
from app.domain.ingestion.models import IngestionJob, IngestionStatus, progress_for_status
from app.domain.retrieval.metadata import ProductKnowledgeMetadata
from app.domain.table_facts.models import TableFact
from app.schemas.documents import RenameFileRequest

router = APIRouter(tags=["documents"], dependencies=[Depends(require_flag("table_facts"))])

_STAGE_MESSAGES: dict[IngestionStatus, str] = {
    IngestionStatus.uploaded: "file received, queued for processing",
    IngestionStatus.parsing: "parsing document",
    IngestionStatus.chunked: "chunking text and tables",
    IngestionStatus.indexed: "indexing vectors and table facts",
    IngestionStatus.ready: "ingestion complete",
    IngestionStatus.needs_ocr: "needs OCR — parsing could not extract text",
    IngestionStatus.failed: "ingestion failed",
}


@router.post("/api/knowledge-bases/{kb_id}/documents", response_model=IngestionJob)
async def upload_document(
    kb_id: str,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    doc_company: str | None = Form(default=None),
    knowledge_metadata_json: str | None = Form(default=None),
    async_mode: bool = Form(default=False),
    container: Container = Depends(get_container),
) -> IngestionJob:
    if container.kb_registry.get(kb_id) is None:
        raise HTTPException(status_code=404, detail=f"unknown kb: {kb_id}")

    content = await file.read(upload_security.MAX_UPLOAD_BYTES + 1)
    try:
        validation = upload_security.validate_upload(file.filename, file.content_type, content)
    except UploadRejected as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from None

    content_hash = _sha256(content)
    duplicate = container.jobs.find_by_content_hash(kb_id, content_hash)
    if duplicate is not None:
        raise _duplicate_content(duplicate)

    file_id = uuid.uuid4().hex
    path = container.file_store.save(kb_id, file_id, content, suffix=validation.suffix)
    container.file_store.set_enabled(kb_id, file_id, True)
    job = IngestionJob(
        job_id=uuid.uuid4().hex,
        kb_id=kb_id,
        file_id=file_id,
        file_name=validation.file_name,
        content_type=validation.content_type,
        content_hash=content_hash,
        knowledge_metadata=_knowledge_metadata(knowledge_metadata_json),
    )

    return _start_ingest(container, job, str(path), doc_company, async_mode, background_tasks)


@router.patch("/api/knowledge-bases/{kb_id}/files/{file_id}", response_model=IngestionJob)
def rename_file(
    kb_id: str,
    file_id: str,
    request: RenameFileRequest,
    container: Container = Depends(get_container),
) -> IngestionJob:
    job = _job_by_file(container, kb_id, file_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"unknown file: {file_id}")

    updated = job.model_copy(
        update={
            "file_name": request.file_name,
            "updated_at": datetime.now(timezone.utc),
        }
    )
    container.jobs[updated.job_id] = updated
    collection = container.ingestion_service.collection_for_kb(kb_id)
    container.vector_store.update_file_name(collection, file_id, request.file_name)
    return updated


@router.post(
    "/api/knowledge-bases/{kb_id}/files/{file_id}/replace",
    response_model=IngestionJob,
)
async def replace_file(
    kb_id: str,
    file_id: str,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    doc_company: str | None = Form(default=None),
    knowledge_metadata_json: str | None = Form(default=None),
    async_mode: bool = Form(default=False),
    container: Container = Depends(get_container),
) -> IngestionJob:
    current = _job_by_file(container, kb_id, file_id)
    if current is None:
        raise HTTPException(status_code=404, detail=f"unknown file: {file_id}")

    content = await file.read(upload_security.MAX_UPLOAD_BYTES + 1)
    try:
        validation = upload_security.validate_upload(file.filename, file.content_type, content)
    except UploadRejected as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from None

    content_hash = _sha256(content)
    if current.content_hash == content_hash:
        raise _duplicate_content(current, message="内容与现有文件一致，无需替换")

    collection = container.ingestion_service.collection_for_kb(kb_id)
    container.vector_store.delete_by_file(collection, file_id)
    container.table_fact_repo.delete_by_file(file_id)
    container.file_quality_stats.pop(file_id, None)
    enabled = current.enabled
    container.file_store.delete(kb_id, file_id)
    path = container.file_store.save(kb_id, file_id, content, suffix=validation.suffix)
    container.file_store.set_enabled(kb_id, file_id, enabled)

    job = IngestionJob(
        job_id=current.job_id,
        kb_id=kb_id,
        file_id=file_id,
        file_name=current.file_name,
        content_type=validation.content_type,
        content_hash=content_hash,
        knowledge_metadata=(
            _knowledge_metadata(knowledge_metadata_json)
            if knowledge_metadata_json is not None
            else dict(current.knowledge_metadata)
        ),
        enabled=enabled,
        created_at=current.created_at,
    )
    return _start_ingest(container, job, str(path), doc_company, async_mode, background_tasks)


def _start_ingest(
    container: Container,
    job: IngestionJob,
    path: str,
    doc_company: str | None,
    async_mode: bool,
    background_tasks: BackgroundTasks,
) -> IngestionJob:
    if async_mode:
        # Return immediately with the pre-pipeline job; BackgroundTasks runs
        # ingest() after the response is sent (P1-1 plan doc). The frontend
        # polls GET .../documents/{job_id} until status is terminal.
        job.stage = job.status.value
        job.progress = progress_for_status(job.status)
        container.jobs[job.job_id] = job
        container.jobs.append_log(job.job_id, job.status.value, _STAGE_MESSAGES[job.status])
        background_tasks.add_task(_run_async_ingest, container, job, path, doc_company)
        return job

    container.jobs[job.job_id] = job
    result = container.ingestion_service.ingest(job, path=path, doc_company=doc_company)
    # Durable stores materialize a detached copy on ``__setitem__``.  The
    # ingestion service mutates its job argument, so the terminal state must
    # be written explicitly after a synchronous run instead of relying on the
    # in-memory dict behaviour.
    container.jobs[result.job.job_id] = result.job
    if result.quality_stats is not None:
        container.file_quality_stats[job.file_id] = result.quality_stats
    return result.job


def _run_async_ingest(
    container: Container, job: IngestionJob, path: str, doc_company: str | None
) -> None:
    def _report(current: IngestionJob) -> None:
        current.stage = current.status.value
        current.progress = progress_for_status(current.status)
        container.jobs[current.job_id] = current
        container.jobs.append_log(
            current.job_id,
            current.status.value,
            _STAGE_MESSAGES.get(current.status, current.status.value),
        )

    result = container.ingestion_service.ingest(
        job, path=path, doc_company=doc_company, on_stage=_report
    )
    # Keep the final write as a defensive invariant even though ``on_stage``
    # normally persisted the terminal transition already.
    container.jobs[result.job.job_id] = result.job
    if result.quality_stats is not None:
        container.file_quality_stats[job.file_id] = result.quality_stats


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _knowledge_metadata(value: str | None) -> dict:
    if value is None or not value.strip():
        return {}
    try:
        payload = json.loads(value)
        if not isinstance(payload, dict):
            raise ValueError("knowledge metadata must be a JSON object")
        return ProductKnowledgeMetadata.model_validate(payload).model_dump(mode="json")
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "invalid_product_knowledge_metadata",
                "message": str(exc),
            },
        ) from None


def _duplicate_content(existing: IngestionJob, *, message: str | None = None) -> HTTPException:
    return HTTPException(
        status_code=409,
        detail={
            "code": "duplicate_content",
            "message": message or f"该内容已存在于文件 {existing.file_name}",
            "existing_file_id": existing.file_id,
            "existing_file_name": existing.file_name,
        },
    )


def _job_by_file(container: Container, kb_id: str, file_id: str) -> IngestionJob | None:
    for job in container.jobs.values():
        if job.kb_id == kb_id and job.file_id == file_id:
            return job
    return None


@router.get("/api/documents/{job_id}", response_model=IngestionJob)
def get_job(job_id: str, container: Container = Depends(get_container)) -> IngestionJob:
    job = container.jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"unknown job: {job_id}")
    return job


@router.get("/api/documents/{job_id}/logs")
def get_job_logs(job_id: str, container: Container = Depends(get_container)) -> list[dict]:
    """P1-1: per-stage ingest logs for the upload progress UI, oldest→newest.
    404 for an unknown job_id."""
    if job_id not in container.jobs:
        raise HTTPException(status_code=404, detail=f"unknown job: {job_id}")
    return container.jobs.read_logs(job_id)


@router.get("/api/knowledge-bases/{kb_id}/table-facts", response_model=list[TableFact])
def query_table_facts(
    kb_id: str, company: str, container: Container = Depends(get_container)
) -> list[TableFact]:
    return [
        fact
        for fact in container.table_fact_repo.query_by_company(kb_id, company)
        if container.file_store.is_enabled(fact.kb_id, fact.file_id)
    ]
