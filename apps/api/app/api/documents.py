"""Document ingestion + table-fact read routes (P2 dispatch item 2),
gated by FF_V2_TABLE_FACTS.

`GET .../table-facts?company=` is the D5 read path: it returns rows for exactly
that company, or an empty list (which the answer layer renders as "not found",
never a fabrication — TF02/TF08). Upload runs the ingestion state machine; until
real parsers land (dispatch item 3 + human item 1) an upload lands the job in
`failed` at the parse step, which is the honest current state."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.application.container import Container, get_container
from app.core.flags import require_flag
from app.domain.ingestion.models import IngestionJob
from app.domain.table_facts.models import TableFact

router = APIRouter(tags=["documents"], dependencies=[Depends(require_flag("table_facts"))])


class UploadRequest(BaseModel):
    file_name: str
    content_type: str
    # P2: bytes-less placeholder. The real upload accepts multipart; here we just
    # register a job so the state machine + status route are exercisable.
    doc_company: str | None = None


@router.post("/api/knowledge-bases/{kb_id}/documents", response_model=IngestionJob)
def upload_document(
    kb_id: str, req: UploadRequest, container: Container = Depends(get_container)
) -> IngestionJob:
    if container.kb_registry.get(kb_id) is None:
        raise HTTPException(status_code=404, detail=f"unknown kb: {kb_id}")
    file_id = uuid.uuid4().hex
    job = IngestionJob(
        job_id=uuid.uuid4().hex,
        kb_id=kb_id,
        file_id=file_id,
        file_name=req.file_name,
        content_type=req.content_type,
    )
    container.jobs[job.job_id] = job
    result = container.ingestion_service.ingest(job, path="", doc_company=req.doc_company)
    return result.job


@router.get("/api/documents/{job_id}", response_model=IngestionJob)
def get_job(job_id: str, container: Container = Depends(get_container)) -> IngestionJob:
    job = container.jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"unknown job: {job_id}")
    return job


@router.get("/api/knowledge-bases/{kb_id}/table-facts", response_model=list[TableFact])
def query_table_facts(
    kb_id: str, company: str, container: Container = Depends(get_container)
) -> list[TableFact]:
    return container.table_fact_repo.query_by_company(kb_id, company)
