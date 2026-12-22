"""Admin KB-management routes (P4-C), gated by FF_V2_UI **and** require_api_key.

Skeleton: KB list/create/get + per-KB file list/detail + summary are wired to the
in-memory registry/jobs. File lifecycle (enable/disable/delete/download/reprocess)
and vector ops are implemented against the existing
FileStore / IngestionService / VectorStore. The route + DTO + auth surface is final.

Iron law #9/#10: results never leak absolute paths / internal ids beyond the DTO.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Iterable
from io import BytesIO
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse

from app.api.auth import require_api_key
from app.application.observability.outbox_worker import drain
from app.application.bootstrap.container import Container, get_container
from app.core.flags import require_flag
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.domain.ingestion.parsers.base import NeedsOcrError
from app.domain.knowledge_base.errors import KnowledgeBaseReleaseError
from app.domain.knowledge_base.documents import is_live_document_revision_binding
from app.domain.knowledge_base.registry import KnowledgeBase
from app.domain.knowledge_base.registry import DuplicateKnowledgeBase
from app.domain.identity.models import IdentityPrincipal
from app.domain.observability.models import AuditRecord
from app.infrastructure.storage.file_store import RevisionBlobNotFound
from app.infrastructure.persistence.sqlite_knowledge_base_purge import PurgeBlocked
from app.schemas.admin import (
    ActionResult,
    AdminChunk,
    AdminFile,
    AdminKb,
    AdminSummary,
    ArchiveAction,
    ArchivedKb,
    CollectionStat,
    CreateKbRequest,
    FileChunksResponse,
    PurgeArchivedFileRequest,
    PurgeKbRequest,
)

router = APIRouter(
    prefix="/api/admin",
    tags=["admin"],
    dependencies=[Depends(require_flag("ui")), Depends(require_api_key)],
)

_CHANGE_ERROR_STATUS: dict[str, int] = {
    "KNOWLEDGE_BASE_NOT_FOUND": 404,
    "KNOWLEDGE_BASE_DOCUMENT_NOT_FOUND": 404,
    "KNOWLEDGE_BASE_DOCUMENT_TOMBSTONED": 409,
    "KNOWLEDGE_BASE_BASELINE_REQUIRED": 409,
    "KNOWLEDGE_BASE_EMERGENCY_DISABLED": 503,
    "KNOWLEDGE_BASE_CONTENT_VERSION_CONFLICT": 409,
    "KNOWLEDGE_BASE_CHANGE_IDEMPOTENCY_CONFLICT": 409,
    "KNOWLEDGE_BASE_CHANGE_FAILED": 409,
    "KNOWLEDGE_BASE_CHANGE_TEMPORARY_FAILURE": 503,
}
_CHANGE_JOB_STATUSES = frozenset({"queued", "running", "succeeded", "failed", "cancelled"})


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


@router.get("/kb/archived", response_model=list[ArchivedKb])
def archived_kbs(container: Container = Depends(get_container)) -> list[ArchivedKb]:
    return [
        ArchivedKb(
            kb_id=kb.kb_id,
            name=kb.name,
            archived_at=kb.updated_at,
            row_version=kb.row_version,
            purging=purging,
        )
        for kb, purging in container.kb_registry.archived()
    ]


@router.post("/kb/{kb_id}/restore", response_model=ActionResult)
def restore_kb(
    kb_id: str,
    req: ArchiveAction,
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_api_key),
) -> ActionResult:
    if not container.kb_registry.restore(kb_id, req.row_version):
        raise HTTPException(status_code=409, detail="归档状态已变化，请刷新后重试。")
    _record_admin_audit(
        container,
        AuditRecord(
            request_id=uuid.uuid4().hex,
            actor_id=principal.user_id,
            db_slot="knowledge_base",
            query_id=kb_id,
            query_type="admin_kb_restore",
            outcome="ok",
            reason="admin_restore",
            row_count=1,
            latency_ms=0,
            release_id=container.release_id,
        ),
    )
    return ActionResult(detail="knowledge base restored", fields={"kb_id": kb_id})


@router.post("/kb/{kb_id}/files/{file_id}/purge", response_model=ActionResult)
def purge_archived_file(
    kb_id: str,
    file_id: str,
    req: PurgeArchivedFileRequest,
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_api_key),
) -> ActionResult:
    if not _release_pipeline_enabled(container) or container.knowledge_base_purge is None:
        raise HTTPException(status_code=409, detail="请先启用文件版本管理与持久化存储。")
    try:
        container.knowledge_base_purge.purge_file(
            kb_id,
            file_id,
            req.source_content_version_id,
            req.confirm_name,
            principal.user_id,
        )
    except PurgeBlocked as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except (OSError, RuntimeError, ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=503, detail="文件清理未完成，请检查存储与版本后重试。"
        ) from exc
    return ActionResult(detail="archived file purged", fields={"kb_id": kb_id, "file_id": file_id})


@router.post("/kb/{kb_id}/purge", response_model=ActionResult)
def purge_kb(
    kb_id: str,
    req: PurgeKbRequest,
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_api_key),
) -> ActionResult:
    if kb_id != req.confirm_kb_id:
        raise HTTPException(status_code=409, detail="输入的知识库 ID 不匹配。")
    if container.knowledge_base_purge is None:
        raise HTTPException(status_code=409, detail="彻底删除需要持久化存储和审计记录。")
    try:
        container.knowledge_base_purge.run(kb_id, req.row_version, principal.user_id)
    except PurgeBlocked as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except (OSError, RuntimeError, ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=503, detail="清理未完成，请检查存储和版本记录后重试。"
        ) from exc
    return ActionResult(detail="knowledge base purged", fields={"kb_id": kb_id})


@router.post("/kb/{kb_id}/archive", response_model=ActionResult)
@router.delete("/kb/{kb_id}", response_model=ActionResult)
def delete_kb(
    kb_id: str,
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_api_key),
) -> ActionResult:
    """Retire the registry entry without mutating any file or release artifact."""
    if not container.kb_registry.delete(kb_id):
        raise HTTPException(status_code=404, detail="kb not found")
    _record_admin_audit(
        container,
        AuditRecord(
            request_id=str(uuid.uuid4()),
            actor_id=principal.user_id,
            db_slot="knowledge_base",
            query_id=kb_id,
            query_type="admin_kb_archive",
            row_count=1,
            outcome="ok",
            reason="admin_archive",
            latency_ms=0,
            release_id=container.release_id,
        ),
    )
    return ActionResult(detail="knowledge base archived", fields={"kb_id": kb_id})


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
    response: Response,
    enabled: bool = True,
    kb_id: str | None = Query(default=None, min_length=1, max_length=64),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    container: Container = Depends(get_container),
) -> ActionResult:
    if _release_pipeline_enabled(container):
        key = _prepare_idempotency_key(idempotency_key)
        response.headers["Idempotency-Key"] = key
        return _set_file_enabled_release_change(
            container,
            file_id,
            key,
            enabled=enabled,
            requested_kb_id=kb_id,
        )
    job = _job_by_file(container, file_id)
    # The switch controls whether the existing derived records participate in
    # retrieval. It must not turn a reversible preference into a destructive
    # delete/re-ingest cycle; only DELETE /files/{file_id} removes artifacts.
    job.enabled = enabled
    container.file_store.set_enabled(job.kb_id, file_id, enabled)
    container.jobs[job.job_id] = job
    vectors_updated = sum(
        container.vector_store.set_file_enabled(collection, file_id, enabled, kb_id=job.kb_id)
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


@router.post("/kb/{kb_id}/files/{file_id}/archive", response_model=ActionResult)
def archive_file(
    kb_id: str,
    file_id: str,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    container: Container = Depends(get_container),
) -> ActionResult:
    if not _release_pipeline_enabled(container):
        raise HTTPException(status_code=409, detail="当前版本不支持文件归档。")
    key = _prepare_idempotency_key(idempotency_key)
    response.headers["Idempotency-Key"] = key
    return _delete_file_release_change(container, file_id, key, requested_kb_id=kb_id)


@router.delete("/files/{file_id}", response_model=ActionResult)
def delete_file(
    file_id: str,
    response: Response,
    kb_id: str | None = Query(default=None, min_length=1, max_length=64),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    container: Container = Depends(get_container),
) -> ActionResult:
    if _release_pipeline_enabled(container):
        key = _prepare_idempotency_key(idempotency_key)
        response.headers["Idempotency-Key"] = key
        return _delete_file_release_change(container, file_id, key, requested_kb_id=kb_id)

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
def download_file(
    file_id: str,
    kb_id: str | None = Query(default=None, min_length=1, max_length=64),
    container: Container = Depends(get_container),
) -> StreamingResponse:
    if _release_pipeline_enabled(container):
        scoped_kb_id = _require_release_read_scope(kb_id)
        item, revision = _current_release_document(container, scoped_kb_id, file_id)
        data = _read_release_revision(container, scoped_kb_id, revision)
        filename = quote(str(getattr(item, "display_name", file_id)), safe="")
        return StreamingResponse(
            BytesIO(data),
            media_type=str(getattr(revision, "media_type", None) or "application/octet-stream"),
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
        )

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
def reprocess_file(
    file_id: str,
    response: Response,
    kb_id: str | None = Query(default=None, min_length=1, max_length=64),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    container: Container = Depends(get_container),
) -> ActionResult:
    if _release_pipeline_enabled(container):
        key = _prepare_idempotency_key(idempotency_key)
        response.headers["Idempotency-Key"] = key
        return _reprocess_file_release_change(container, file_id, key, requested_kb_id=kb_id)

    job = _job_by_file(container, file_id)
    return _reprocess_legacy_job_action(container, job)


def _reprocess_legacy_job_action(container: Container, job: IngestionJob) -> ActionResult:
    result = _reprocess_job(container, job, enabled=job.enabled)
    if result.job.status not in {IngestionStatus.ready, IngestionStatus.pending_activation}:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "reprocess_failed",
                "message": "reprocessing failed; the previous queryable version was restored",
                "file_id": job.file_id,
                "failed_status": result.job.status.value,
                "reason": result.job.error or "reprocessing did not become queryable",
            },
        )
    return ActionResult(
        detail=f"reprocessed file {job.file_id}",
        fields={
            "status": result.job.status.value,
            "chunk_count": str(result.chunk_count),
            "fact_count": str(result.fact_count),
        },
    )


@router.get("/files/{file_id}/chunks", response_model=FileChunksResponse)
def file_chunks(
    file_id: str,
    response: Response,
    kb_id: str | None = Query(default=None, min_length=1, max_length=64),
    candidate_revision_id: str | None = Query(default=None, min_length=1, max_length=128),
    container: Container = Depends(get_container),
) -> FileChunksResponse:
    if _release_pipeline_enabled(container):
        scoped_kb_id = _require_release_read_scope(kb_id)
        if candidate_revision_id is not None:
            response.headers["Cache-Control"] = "no-store"
            return _candidate_file_chunks(container, scoped_kb_id, file_id, candidate_revision_id)
        return _release_file_chunks(container, scoped_kb_id, file_id)
    if candidate_revision_id is not None:
        raise _release_document_not_found()

    job = _job_by_file(container, file_id)
    records = _records_for_file(container, job)
    return FileChunksResponse(
        file_id=file_id,
        chunks=_admin_chunks(records),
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
    _reject_unsafe_release_operation(container)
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
        file_count=sum(job.kb_id in kb_ids for job in container.jobs.values()),
        collection_count=len(container.vector_store.collections()),
    )


def _job_by_file(container: Container, file_id: str) -> IngestionJob:
    for job in container.jobs.values():
        if job.file_id == file_id and container.kb_registry.get(job.kb_id) is not None:
            return job
    raise HTTPException(status_code=404, detail="file not found")


def _release_pipeline_enabled(container: Container) -> bool:
    value = getattr(container, "knowledge_base_release_pipeline_enabled", None)
    # A partially wired current container must fail closed rather than expose
    # the legacy destructive path while the release flag's state is unknown.
    return value is not False


def _reject_unsafe_release_operation(container: Container) -> None:
    if not _release_pipeline_enabled(container):
        return
    raise HTTPException(
        status_code=409,
        detail={
            "code": "KNOWLEDGE_BASE_RELEASE_PIPELINE_UNSUPPORTED_OPERATION",
            "message": "operation is unavailable while the release pipeline is enabled",
        },
    )


def _prepare_idempotency_key(value: str | None) -> str:
    if value is None:
        return uuid.uuid4().hex
    normalized = value.strip()
    has_control_character = any(ord(character) < 32 or ord(character) == 127 for character in value)
    if has_control_character or not normalized or len(normalized) > 256:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "INVALID_IDEMPOTENCY_KEY",
                "message": "Idempotency-Key must contain 1 to 256 characters",
            },
        )
    return normalized


def _require_release_read_scope(kb_id: str | None) -> str:
    if kb_id is not None:
        return kb_id
    raise HTTPException(
        status_code=422,
        detail={
            "code": "KNOWLEDGE_BASE_DOCUMENT_SCOPE_REQUIRED",
            "message": "kb_id is required for release-backed document operations",
        },
    )


def _current_release_document(
    container: Container,
    kb_id: str,
    file_id: str,
    *,
    error_headers: dict[str, str] | None = None,
) -> tuple[Any, Any]:
    store = getattr(container, "knowledge_base_change_store", None)
    if store is None:
        raise _release_document_unavailable(error_headers)
    try:
        head = store.inspect_head(kb_id)
        content_version = getattr(head, "content_version", None)
        if getattr(head, "kb_id", None) != kb_id or content_version is None:
            raise LookupError("knowledge base content version is unavailable")
        item = next(
            (value for value in content_version.manifest if value.document_id == file_id),
            None,
        )
        if item is None:
            raise _release_document_not_found(error_headers)
        document = store.get_document(kb_id, file_id)
        revision = store.get_revision(kb_id, item.revision_id)
        if getattr(
            content_version, "kb_id", None
        ) != kb_id or not is_live_document_revision_binding(
            kb_id=kb_id,
            item=item,
            document=document,
            revision=revision,
        ):
            raise ValueError("release document binding mismatch")
        return item, revision
    except HTTPException:
        raise
    except KnowledgeBaseReleaseError as exc:
        code = getattr(exc, "code", "")
        if code in {"KNOWLEDGE_BASE_NOT_FOUND", "KNOWLEDGE_BASE_DOCUMENT_NOT_FOUND"}:
            raise _release_document_not_found(error_headers) from None
        raise _release_document_unavailable(error_headers) from None
    except Exception:
        raise _release_document_unavailable(error_headers) from None


def _read_release_revision(
    container: Container,
    kb_id: str,
    revision: Any,
    *,
    error_headers: dict[str, str] | None = None,
) -> bytes:
    try:
        content = container.file_store.read_revision_blob(
            kb_id,
            revision.storage_ref,
            expected_content_hash=revision.content_hash,
        )
    except RevisionBlobNotFound:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "KNOWLEDGE_BASE_DOCUMENT_SOURCE_NOT_FOUND",
                "message": "original document source is unavailable",
            },
            headers=error_headers,
        ) from None
    except Exception:
        raise _release_document_unavailable(error_headers) from None
    if (
        len(content) != revision.byte_size
        or hashlib.sha256(content).hexdigest() != revision.content_hash
    ):
        raise _release_document_unavailable(error_headers)
    return content


def _release_file_chunks(
    container: Container,
    kb_id: str,
    file_id: str,
) -> FileChunksResponse:
    current_item, _revision = _current_release_document(container, kb_id, file_id)
    versions = getattr(container, "knowledge_base_version_store", None)
    artifacts = getattr(container, "knowledge_base_candidate_artifact_reader", None)
    if versions is None or artifacts is None:
        raise _release_document_unavailable()
    try:
        active_release = versions.get_active_release(kb_id)
        if active_release is None:
            raise _pending_release_document()
        active_content = versions.get_content_version(kb_id, active_release.content_version_id)
        active_item = (
            next(
                (value for value in active_content.manifest if value.document_id == file_id),
                None,
            )
            if active_content is not None
            else None
        )
        if (
            active_item is None
            or active_item.revision_id != current_item.revision_id
            or active_item.content_hash != current_item.content_hash
        ):
            raise _pending_release_document()
        inspection, backend_ref = artifacts.resolve_document_index_artifact(
            kb_id,
            active_release.document_index_version_id,
        )
        if (
            inspection.kb_id != kb_id
            or inspection.content_version_id != active_release.content_version_id
            or file_id not in inspection.document_ids
        ):
            raise ValueError("active document artifact binding mismatch")
        records = container.vector_store.list_by_file(backend_ref, file_id, kb_id=kb_id)
        expected = {
            "kb_id": kb_id,
            "document_id": file_id,
            "revision_id": active_item.revision_id,
            "revision_number": active_item.revision_number,
            "revision_content_hash": active_item.content_hash,
            "content_version_id": active_content.content_version_id,
            "content_manifest_hash": active_content.manifest_hash,
            "enabled": True,
        }
        if any(
            any(record.metadata.get(key) != value for key, value in expected.items())
            for record in records
        ):
            raise ValueError("active chunk binding mismatch")
    except HTTPException:
        raise
    except Exception:
        raise _release_document_unavailable() from None
    return FileChunksResponse(
        file_id=file_id,
        chunks=_admin_chunks(records),
        quality_stats={},
    )


def _candidate_file_chunks(
    container: Container,
    kb_id: str,
    file_id: str,
    revision_id: str,
) -> FileChunksResponse:
    item, revision = _current_release_document(container, kb_id, file_id)
    if item.revision_id != revision_id:
        raise _release_document_not_found()
    content = _read_release_revision(container, kb_id, revision)
    job = IngestionJob(
        job_id=revision_id,
        kb_id=kb_id,
        file_id=file_id,
        file_name=item.display_name,
        content_type=revision.media_type,
        content_hash=revision.content_hash,
    )
    try:
        evidence = container.ingestion_service.preview_chunks(
            job,
            content,
            local_parser_router=container.candidate_chunk_preview_parser,
        )
    except NeedsOcrError as exc:
        raise HTTPException(
            409,
            detail={
                "code": "KNOWLEDGE_BASE_CHUNK_PREVIEW_REQUIRES_OCR",
                "message": "文件需要完成 OCR 后才能查看切片。预览仅处理可在本地解析的内容。",
                "pages": exc.pages,
            },
        ) from None
    except Exception:
        raise HTTPException(
            422,
            detail={
                "code": "KNOWLEDGE_BASE_CHUNK_PREVIEW_FAILED",
                "message": "当前文件无法生成切片预览，请检查原文件后重试。",
            },
        ) from None
    current, _ = _current_release_document(container, kb_id, file_id)
    if current != item:
        raise _release_document_not_found()
    return FileChunksResponse(
        file_id=file_id,
        chunks=_admin_chunks(evidence.records, full_text=True),
        quality_stats=evidence.quality_stats,
    )


def _admin_chunks(records: Iterable[Any], *, full_text: bool = False) -> list[AdminChunk]:
    return [
        AdminChunk(
            chunk_id=record.id,
            text_preview=record.text if full_text else " ".join(record.text.split())[:240],
            chunk_type=str(record.metadata.get("chunk_type") or ""),
            page=record.metadata.get("page"),
            source_span=record.metadata.get("source_span"),
        )
        for record in records
    ]


def _pending_release_document() -> HTTPException:
    return HTTPException(
        status_code=409,
        detail={
            "code": "KNOWLEDGE_BASE_DOCUMENT_PENDING_ACTIVATION",
            "message": "document chunks are available after the candidate release is published",
        },
    )


def _release_document_not_found(headers: dict[str, str] | None = None) -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={
            "code": "KNOWLEDGE_BASE_DOCUMENT_NOT_FOUND",
            "message": "knowledge base document not found",
        },
        headers=headers,
    )


def _release_document_unavailable(headers: dict[str, str] | None = None) -> HTTPException:
    return HTTPException(
        status_code=503,
        detail={
            "code": "KNOWLEDGE_BASE_RELEASE_PIPELINE_UNAVAILABLE",
            "message": "knowledge base release pipeline unavailable",
        },
        headers=headers,
    )


def _delete_file_release_change(
    container: Container,
    file_id: str,
    idempotency_key: str,
    *,
    requested_kb_id: str | None = None,
) -> ActionResult:
    service, store = _require_change_dependencies(container, idempotency_key)
    kb_id = _resolve_document_kb(
        container,
        store,
        file_id,
        idempotency_key,
        requested_kb_id=requested_kb_id,
    )
    try:
        job = service.delete_document(
            kb_id,
            file_id,
            idempotency_key=idempotency_key,
        )
    except KnowledgeBaseReleaseError as exc:
        raise _safe_change_rejection(exc, idempotency_key) from None
    except Exception:
        raise _change_unavailable(idempotency_key) from None
    return _change_action_result(job, kb_id, file_id, idempotency_key)


def _reprocess_file_release_change(
    container: Container,
    file_id: str,
    idempotency_key: str,
    *,
    requested_kb_id: str | None = None,
) -> ActionResult:
    service, store = _require_change_dependencies(container, idempotency_key)
    kb_id = _resolve_document_kb(
        container,
        store,
        file_id,
        idempotency_key,
        requested_kb_id=requested_kb_id,
    )
    source_job = next(
        (job for job in container.jobs.values() if job.kb_id == kb_id and job.file_id == file_id),
        None,
    )
    if _is_unversioned_legacy_job(
        container,
        store,
        kb_id,
        file_id,
        source_job,
        idempotency_key=idempotency_key,
    ):
        assert source_job is not None
        return _reprocess_legacy_job_action(container, source_job)
    legacy_content = (
        container.file_store.read(kb_id, file_id)
        if requested_kb_id is None and source_job is not None
        else None
    )
    if legacy_content is not None and source_job is not None:
        content = legacy_content
        media_type = source_job.content_type or "application/octet-stream"
    else:
        _item, revision = _current_release_document(
            container,
            kb_id,
            file_id,
            error_headers={"Idempotency-Key": idempotency_key},
        )
        content = _read_release_revision(
            container,
            kb_id,
            revision,
            error_headers={"Idempotency-Key": idempotency_key},
        )
        media_type = str(getattr(revision, "media_type", None) or "application/octet-stream")
    content_hash = hashlib.sha256(content).hexdigest()
    try:
        job = service.replace_document(
            kb_id,
            file_id,
            idempotency_key=idempotency_key,
            content=content,
            media_type=media_type,
        )
    except KnowledgeBaseReleaseError as exc:
        raise _safe_change_rejection(exc, idempotency_key) from None
    except Exception:
        raise _change_unavailable(idempotency_key) from None
    return _change_action_result(
        job,
        kb_id,
        file_id,
        idempotency_key,
        expected_change_type="replace_document",
        expected_content_hash=content_hash,
        action="reprocess",
    )


def _is_unversioned_legacy_job(
    container: Container,
    store: Any,
    kb_id: str,
    file_id: str,
    source_job: IngestionJob | None,
    *,
    idempotency_key: str,
) -> bool:
    """Allow repairing an existing legacy row before the one-time baseline import.

    This is intentionally narrower than the normal release change path: it never
    creates a document or broadens scope, and it stops applying as soon as the
    document has versioned lineage or the knowledge base leaves legacy mode.
    """
    if source_job is None:
        return False
    knowledge_base = container.kb_registry.get(kb_id)
    if (
        knowledge_base is None
        or getattr(knowledge_base, "migration_state", None) != "legacy"
        or getattr(knowledge_base, "active_release_id", None) is not None
    ):
        return False
    try:
        document = store.get_document(kb_id, file_id)
    except Exception:
        raise _change_unavailable(idempotency_key) from None
    return document is None


def _set_file_enabled_release_change(
    container: Container,
    file_id: str,
    idempotency_key: str,
    *,
    enabled: bool,
    requested_kb_id: str | None = None,
) -> ActionResult:
    service, store = _require_change_dependencies(container, idempotency_key)
    kb_id = _resolve_document_kb(
        container,
        store,
        file_id,
        idempotency_key,
        requested_kb_id=requested_kb_id,
    )
    try:
        job = service.set_document_enabled(
            kb_id,
            file_id,
            idempotency_key=idempotency_key,
            enabled=enabled,
        )
    except KnowledgeBaseReleaseError as exc:
        raise _safe_change_rejection(exc, idempotency_key) from None
    except Exception:
        raise _change_unavailable(idempotency_key) from None
    return _change_action_result(
        job,
        kb_id,
        file_id,
        idempotency_key,
        expected_change_type="set_document_enabled",
        expected_enabled=enabled,
        action="enable" if enabled else "disable",
    )


def _require_change_dependencies(
    container: Container,
    idempotency_key: str,
) -> tuple[Any, Any]:
    service = getattr(container, "knowledge_base_change_service", None)
    store = getattr(container, "knowledge_base_change_store", None)
    if service is None or store is None:
        raise _change_unavailable(idempotency_key)
    return service, store


def _resolve_document_kb(
    container: Container,
    store: Any,
    file_id: str,
    idempotency_key: str,
    *,
    requested_kb_id: str | None = None,
) -> str:
    if requested_kb_id is not None:
        try:
            document = store.get_document(requested_kb_id, file_id)
            if document is not None and not _document_scope_matches(
                document,
                requested_kb_id,
                file_id,
            ):
                raise ValueError("version store returned a cross-scope document")
        except Exception:
            raise _change_unavailable(idempotency_key) from None
        has_legacy_match = any(
            job.kb_id == requested_kb_id and job.file_id == file_id
            for job in container.jobs.values()
        )
        if document is not None or has_legacy_match:
            return requested_kb_id
        raise _release_document_not_found({"Idempotency-Key": idempotency_key})

    try:
        persisted_matches: set[str] = set()
        for kb in container.kb_registry.list():
            document = store.get_document(kb.kb_id, file_id)
            if document is None:
                continue
            if not _document_scope_matches(document, kb.kb_id, file_id):
                raise ValueError("version store returned a cross-scope document")
            persisted_matches.add(kb.kb_id)
    except Exception:
        raise _change_unavailable(idempotency_key) from None

    legacy_matches = {job.kb_id for job in container.jobs.values() if job.file_id == file_id}
    matches = persisted_matches | legacy_matches
    if len(matches) > 1:
        raise _ambiguous_document_scope(idempotency_key)
    if matches:
        return next(iter(matches))
    raise _release_document_not_found({"Idempotency-Key": idempotency_key})


def _document_scope_matches(document: Any, kb_id: str, file_id: str) -> bool:
    return (
        getattr(document, "kb_id", None) == kb_id
        and getattr(document, "document_id", None) == file_id
    )


def _change_action_result(
    job: Any,
    kb_id: str,
    file_id: str,
    idempotency_key: str,
    *,
    expected_change_type: str = "delete_document",
    expected_content_hash: str | None = None,
    expected_enabled: bool | None = None,
    action: str = "delete",
) -> ActionResult:
    change_job_id = getattr(job, "change_job_id", None)
    content_version_id = getattr(job, "result_content_version_id", None)
    job_status = getattr(job, "status", None)
    change = getattr(job, "change", None)
    if (
        not isinstance(change_job_id, str)
        or not change_job_id
        or getattr(job, "kb_id", None) != kb_id
        or getattr(job, "idempotency_key", None) != idempotency_key
        or getattr(change, "change_type", None) != expected_change_type
        or getattr(change, "document_id", None) != file_id
        or (
            expected_enabled is not None
            and getattr(change, "enabled", None) is not expected_enabled
        )
        or (
            expected_content_hash is not None
            and getattr(change, "content_hash", None) != expected_content_hash
        )
        or job_status not in _CHANGE_JOB_STATUSES
        or (content_version_id is not None and not isinstance(content_version_id, str))
        or (job_status == "succeeded" and not content_version_id)
    ):
        raise _change_unavailable(idempotency_key)
    return ActionResult(
        ok=job_status not in {"failed", "cancelled"},
        detail=f"created {action} change for file {file_id}",
        fields={
            "change_job_id": change_job_id,
            "content_version_id": content_version_id or "",
            "status": job_status,
        },
    )


def _safe_change_rejection(
    exc: KnowledgeBaseReleaseError,
    idempotency_key: str,
) -> HTTPException:
    code = exc.code if exc.code in _CHANGE_ERROR_STATUS else "KNOWLEDGE_BASE_CHANGE_FAILED"
    return HTTPException(
        status_code=_CHANGE_ERROR_STATUS[code],
        detail={
            "code": code,
            "message": "knowledge base change rejected",
        },
        headers={"Idempotency-Key": idempotency_key},
    )


def _change_unavailable(idempotency_key: str) -> HTTPException:
    return _release_document_unavailable({"Idempotency-Key": idempotency_key})


def _ambiguous_document_scope(idempotency_key: str) -> HTTPException:
    return HTTPException(
        status_code=409,
        detail={
            "code": "KNOWLEDGE_BASE_DOCUMENT_SCOPE_AMBIGUOUS",
            "message": "document belongs to more than one knowledge base",
        },
        headers={"Idempotency-Key": idempotency_key},
    )


def _reprocess_job(container: Container, job: IngestionJob, *, enabled: bool):
    path = container.file_store.path_for_file(job.kb_id, job.file_id)
    if path is None:
        raise HTTPException(status_code=404, detail="raw file not found")
    content_hash = job.content_hash
    if not content_hash:
        try:
            content_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            raise HTTPException(status_code=404, detail="raw file not found") from None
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
        content_hash=content_hash,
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
        if container.vector_store.list_by_file(collection, job.file_id, kb_id=job.kb_id)
    ]


def _records_for_file(container: Container, job: IngestionJob):
    """Return one authoritative file view, preferring its latest staging copy."""
    collections = _collections_for_file(container, job)
    if not collections:
        return []
    return container.vector_store.list_by_file(collections[0], job.file_id, kb_id=job.kb_id)


def _delete_file_vectors(container: Container, job: IngestionJob) -> int:
    return sum(
        container.vector_store.delete_by_file(collection, job.file_id, kb_id=job.kb_id)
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
    _record_admin_audit(container, record)


def _record_admin_audit(container: Container, record: AuditRecord) -> None:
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
