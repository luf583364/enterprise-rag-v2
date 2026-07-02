"""Document ingestion + table-fact read routes gated by FF_V2_TABLE_FACTS.

`GET .../table-facts?company=` is the D5 read path: it returns rows for exactly
that company, or an empty list (which the answer layer renders as "not found",
never a fabrication). Upload accepts multipart file bytes, validates them,
stores the raw source file, then ingests from the saved path.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.api import upload_security
from app.api.upload_security import UploadRejected
from app.application.container import Container, get_container
from app.core.flags import require_flag
from app.domain.ingestion.models import IngestionJob
from app.domain.table_facts.models import TableFact

router = APIRouter(tags=["documents"], dependencies=[Depends(require_flag("table_facts"))])


@router.post("/api/knowledge-bases/{kb_id}/documents", response_model=IngestionJob)
async def upload_document(
    kb_id: str,
    file: UploadFile = File(...),
    doc_company: str | None = Form(default=None),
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
    container.jobs[job.job_id] = job
    result = container.ingestion_service.ingest(job, path=str(path), doc_company=doc_company)
    if result.quality_stats is not None:
        container.file_quality_stats[file_id] = result.quality_stats
    return result.job


@router.get("/api/documents/{job_id}", response_model=IngestionJob)
def get_job(job_id: str, container: Container = Depends(get_container)) -> IngestionJob:
    job = container.jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"unknown job: {job_id}")
    return job


@router.get("/api/documents/{job_id}/logs")
def get_job_logs(job_id: str, container: Container = Depends(get_container)) -> list[dict]:
    """P1-1 (plan doc): per-stage ingest logs for the upload progress UI.
    Backed by SqliteIngestionJobStore.read_logs; the in-memory dict has no
    logs, so this stays 501 until the P1 gate flips. Codex: after the async
    pipeline lands, return [{ts, stage, message}] oldest→newest, 404 for an
    unknown job_id."""
    raise HTTPException(
        status_code=501,
        detail={"code": "not_implemented", "phase": "P1-1", "message": "P1-1 pending (plan doc)"},
    )


@router.get("/api/knowledge-bases/{kb_id}/table-facts", response_model=list[TableFact])
def query_table_facts(
    kb_id: str, company: str, container: Container = Depends(get_container)
) -> list[TableFact]:
    return container.table_fact_repo.query_by_company(kb_id, company)
