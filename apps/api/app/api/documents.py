"""Document ingestion + table-fact read routes gated by FF_V2_TABLE_FACTS.

`GET .../table-facts?company=` is the D5 read path: it returns rows for exactly
that company, or an empty list (which the answer layer renders as "not found",
never a fabrication). Upload accepts multipart file bytes, validates them,
stores the raw source file, then ingests from the saved path.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile

from app.api import upload_security
from app.api.upload_security import UploadRejected
from app.application.container import Container, get_container
from app.core.flags import require_flag
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.domain.table_facts.models import TableFact

router = APIRouter(tags=["documents"], dependencies=[Depends(require_flag("table_facts"))])

# P1-1: progress a poller can trust to reach 100 on every terminal state
# (ready/failed/needs_ocr), not just the happy path.
_STAGE_PROGRESS: dict[IngestionStatus, int] = {
    IngestionStatus.uploaded: 5,
    IngestionStatus.parsing: 25,
    IngestionStatus.chunked: 50,
    IngestionStatus.indexed: 80,
    IngestionStatus.ready: 100,
    IngestionStatus.needs_ocr: 100,
    IngestionStatus.failed: 100,
}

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

    file_id = uuid.uuid4().hex
    path = container.file_store.save(kb_id, file_id, content, suffix=validation.suffix)
    container.file_store.set_enabled(kb_id, file_id, True)
    job = IngestionJob(
        job_id=uuid.uuid4().hex,
        kb_id=kb_id,
        file_id=file_id,
        file_name=validation.file_name,
        content_type=validation.content_type,
    )

    if async_mode:
        # Return immediately with the pre-pipeline job; BackgroundTasks runs
        # ingest() after the response is sent (P1-1 plan doc). The frontend
        # polls GET .../documents/{job_id} until status is terminal.
        job.stage = job.status.value
        job.progress = _STAGE_PROGRESS[job.status]
        container.jobs[job.job_id] = job
        container.jobs.append_log(job.job_id, job.status.value, _STAGE_MESSAGES[job.status])
        background_tasks.add_task(_run_async_ingest, container, job, str(path), doc_company)
        return job

    container.jobs[job.job_id] = job
    result = container.ingestion_service.ingest(job, path=str(path), doc_company=doc_company)
    if result.quality_stats is not None:
        container.file_quality_stats[file_id] = result.quality_stats
    return result.job


def _run_async_ingest(
    container: Container, job: IngestionJob, path: str, doc_company: str | None
) -> None:
    def _report(current: IngestionJob) -> None:
        current.stage = current.status.value
        current.progress = _STAGE_PROGRESS.get(current.status, current.progress)
        container.jobs[current.job_id] = current
        container.jobs.append_log(
            current.job_id,
            current.status.value,
            _STAGE_MESSAGES.get(current.status, current.status.value),
        )

    result = container.ingestion_service.ingest(
        job, path=path, doc_company=doc_company, on_stage=_report
    )
    if result.quality_stats is not None:
        container.file_quality_stats[job.file_id] = result.quality_stats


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
    return container.table_fact_repo.query_by_company(kb_id, company)
