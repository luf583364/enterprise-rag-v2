"""Admin KB-management routes (P4-C), gated by FF_V2_UI **and** require_api_key.

Skeleton: KB list/create/get + per-KB file list/detail + summary are wired to the
in-memory registry/jobs. File lifecycle (enable/disable/delete/download/reprocess)
and vector ops return 501 with a TODO — Codex implements them against the existing
FileStore / IngestionService / VectorStore. The route + DTO + auth surface is final.

Iron law #9/#10: results never leak absolute paths / internal ids beyond the DTO.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.auth import require_api_key
from app.application.container import Container, get_container
from app.core.flags import require_flag
from app.domain.knowledge_base.registry import DuplicateKnowledgeBase
from app.schemas.admin import (
    ActionResult,
    AdminFile,
    AdminKb,
    AdminSummary,
    CreateKbRequest,
)

router = APIRouter(
    prefix="/api/admin",
    tags=["admin"],
    dependencies=[Depends(require_flag("ui")), Depends(require_api_key)],
)


def _not_implemented(what: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail=f"not_implemented: {what} (P4-C TODO codex)",
    )


def _files_for_kb(container: Container, kb_id: str) -> list[AdminFile]:
    return [
        AdminFile(
            file_id=job.file_id,
            kb_id=job.kb_id,
            filename=job.file_name,
            content_type=job.content_type,
            status=job.status.value,
            error=job.error,
        )
        for job in container.jobs.values()
        if job.kb_id == kb_id
    ]


# ---- KB CRUD -------------------------------------------------------------


@router.get("/kb", response_model=list[AdminKb])
def list_kbs(container: Container = Depends(get_container)) -> list[AdminKb]:
    counts: dict[str, int] = {}
    for job in container.jobs.values():
        counts[job.kb_id] = counts.get(job.kb_id, 0) + 1
    return [
        AdminKb(kb_id=kb.kb_id, name=kb.name, file_count=counts.get(kb.kb_id, 0))
        for kb in container.kb_registry.list()
    ]


@router.post("/kb", response_model=AdminKb, status_code=status.HTTP_201_CREATED)
def create_kb(req: CreateKbRequest, container: Container = Depends(get_container)) -> AdminKb:
    try:
        kb = container.kb_registry.create(req.kb_id, req.name)
    except DuplicateKnowledgeBase as exc:
        raise HTTPException(status_code=409, detail=f"kb already exists: {exc}") from None
    return AdminKb(kb_id=kb.kb_id, name=kb.name, file_count=0)


@router.delete("/kb/{kb_id}", response_model=ActionResult)
def delete_kb(kb_id: str) -> ActionResult:
    # TODO(codex): registry.delete + cascade (vectors/jobs) behind a confirm.
    raise _not_implemented(f"delete kb {kb_id}")


# ---- Files (lifecycle) ---------------------------------------------------


@router.get("/kb/{kb_id}/files", response_model=list[AdminFile])
def list_files(kb_id: str, container: Container = Depends(get_container)) -> list[AdminFile]:
    if container.kb_registry.get(kb_id) is None:
        raise HTTPException(status_code=404, detail="kb not found")
    return _files_for_kb(container, kb_id)


@router.get("/files/{file_id}", response_model=AdminFile)
def get_file(file_id: str, container: Container = Depends(get_container)) -> AdminFile:
    for job in container.jobs.values():
        if job.file_id == file_id:
            return AdminFile(
                file_id=job.file_id,
                kb_id=job.kb_id,
                filename=job.file_name,
                content_type=job.content_type,
                status=job.status.value,
                error=job.error,
            )
    raise HTTPException(status_code=404, detail="file not found")


@router.post("/files/{file_id}/enable", response_model=ActionResult)
def enable_file(file_id: str, enabled: bool = True) -> ActionResult:
    # TODO(codex): persist enabled flag; disabled files excluded from retrieval.
    raise _not_implemented(f"set enabled={enabled} for file {file_id}")


@router.delete("/files/{file_id}", response_model=ActionResult)
def delete_file(file_id: str) -> ActionResult:
    # TODO(codex): FileStore delete + vector delete_by_file (idempotent).
    raise _not_implemented(f"delete file {file_id}")


@router.get("/files/{file_id}/download")
def download_file(file_id: str) -> None:
    # TODO(codex): stream raw bytes from FileStore (no absolute path in response).
    raise _not_implemented(f"download file {file_id}")


@router.post("/files/{file_id}/reprocess", response_model=ActionResult)
def reprocess_file(file_id: str) -> ActionResult:
    # TODO(codex): re-run IngestionService.ingest (delete-by-file then rebuild).
    raise _not_implemented(f"reprocess file {file_id}")


# ---- Vector / collections ------------------------------------------------


@router.get("/vector/collections")
def vector_collections() -> None:
    # TODO(codex): VectorStore collection stats (counts per kb collection).
    raise _not_implemented("vector collection stats")


@router.post("/vector/clear", response_model=ActionResult)
def vector_clear() -> ActionResult:
    # TODO(codex): clear/rebuild collection (ops action, audit it).
    raise _not_implemented("vector clear")


# ---- Summary -------------------------------------------------------------


@router.get("/summary", response_model=AdminSummary)
def summary(container: Container = Depends(get_container)) -> AdminSummary:
    kb_ids = {kb.kb_id for kb in container.kb_registry.list()}
    return AdminSummary(
        kb_count=len(kb_ids),
        file_count=len(container.jobs),
        collection_count=len(kb_ids),  # TODO(codex): real collection count from VectorStore
    )
