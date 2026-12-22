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
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Response,
    UploadFile,
)

from app.api import upload_security
from app.api.auth import get_identity_service, optional_authenticated_or_api_key
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.access.identity_service import IdentityService
from app.api.upload_security import UploadRejected, UploadValidation
from app.application.bootstrap.container import Container, get_container
from app.core.config import get_settings
from app.core.flags import require_flag
from app.domain.identity.models import IdentityPrincipal, UserStatus
from app.domain.ingestion.models import IngestionJob, IngestionStatus, progress_for_status
from app.domain.knowledge_base.change_jobs import KnowledgeBaseChangeJob
from app.domain.knowledge_base.documents import DeletedKnowledgeBaseFile
from app.domain.knowledge_base.errors import KnowledgeBaseChangeError
from app.domain.knowledge_base.registry import KnowledgeBase
from app.domain.retrieval.metadata import ProductKnowledgeMetadata
from app.domain.table_facts.models import TableFact
from app.schemas.documents import DocumentWriteResponse, RenameFileRequest
from app.schemas.knowledge_base_releases import KnowledgeBaseChangeJobResponse

router = APIRouter(tags=["documents"], dependencies=[Depends(require_flag("table_facts"))])

_STAGE_MESSAGES: dict[IngestionStatus, str] = {
    IngestionStatus.uploaded: "file received, queued for processing",
    IngestionStatus.parsing: "parsing document",
    IngestionStatus.chunked: "chunking text and tables",
    IngestionStatus.indexed: "indexing vectors and table facts",
    IngestionStatus.pending_activation: "indexed and verified; waiting for index activation",
    IngestionStatus.ready: "ingestion complete",
    IngestionStatus.needs_ocr: "needs OCR — parsing could not extract text",
    IngestionStatus.failed: "ingestion failed",
}

_CHANGE_ERROR_STATUS: dict[str, int] = {
    "KNOWLEDGE_BASE_NOT_FOUND": 404,
    "KNOWLEDGE_BASE_DOCUMENT_NOT_FOUND": 404,
    "KNOWLEDGE_BASE_DOCUMENT_TOMBSTONED": 409,
    "KNOWLEDGE_BASE_BASELINE_REQUIRED": 409,
    "KNOWLEDGE_BASE_EMERGENCY_DISABLED": 503,
    "KNOWLEDGE_BASE_CONTENT_VERSION_CONFLICT": 409,
    "KNOWLEDGE_BASE_CHANGE_IDEMPOTENCY_CONFLICT": 409,
    "KNOWLEDGE_BASE_DUPLICATE_CONTENT": 409,
    "KNOWLEDGE_BASE_CHANGE_FAILED": 409,
    "KNOWLEDGE_BASE_CHANGE_TEMPORARY_FAILURE": 503,
}
_CHANGE_RESPONSE_MODEL = IngestionJob | DocumentWriteResponse


@router.get(
    "/api/knowledge-bases/{kb_id}/deleted-files", response_model=list[DeletedKnowledgeBaseFile]
)
def list_deleted_files(
    kb_id: str,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    container: Container = Depends(get_container),
    principal: IdentityPrincipal | None = Depends(optional_authenticated_or_api_key),
    identity_service: IdentityService = Depends(get_identity_service),
) -> tuple[DeletedKnowledgeBaseFile, ...]:
    _authorize_release_kb(container, kb_id, principal, identity_service.authorization.resolve)
    if not _release_pipeline_enabled(container):
        raise HTTPException(404, detail="versioned files unavailable")
    try:
        return _change_service(container, None).list_deleted_files(
            kb_id, offset=offset, limit=limit
        )
    except KnowledgeBaseChangeError:
        raise _change_unavailable(None) from None


@router.post(
    "/api/knowledge-bases/{kb_id}/files/{file_id}/restore",
    response_model=KnowledgeBaseChangeJobResponse,
)
def restore_file(
    kb_id: str,
    file_id: str,
    response: Response,
    source_content_version_id: str = Query(min_length=1, max_length=256),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    container: Container = Depends(get_container),
    principal: IdentityPrincipal | None = Depends(optional_authenticated_or_api_key),
    identity_service: IdentityService = Depends(get_identity_service),
) -> KnowledgeBaseChangeJobResponse:
    _authorize_release_kb(container, kb_id, principal, identity_service.authorization.resolve)
    if not _release_pipeline_enabled(container):
        raise HTTPException(404, detail="versioned files unavailable")
    key = _prepare_idempotency_key(idempotency_key)
    response.headers["Idempotency-Key"] = key
    service = _change_service(container, key)
    job = _invoke_change(
        lambda: service.restore_document(
            kb_id, file_id, source_content_version_id=source_content_version_id, idempotency_key=key
        ),
        key,
        kb_id=kb_id,
        change_type="restore_document",
        document_id=file_id,
    )
    if job.status != "succeeded":
        raise _change_job_failure(job)
    return KnowledgeBaseChangeJobResponse.from_domain(job)


@router.post(
    "/api/knowledge-bases/{kb_id}/documents",
    response_model=_CHANGE_RESPONSE_MODEL,
)
async def upload_document(
    kb_id: str,
    background_tasks: BackgroundTasks,
    response: Response,
    file: UploadFile = File(...),
    doc_company: str | None = Form(default=None),
    knowledge_metadata_json: str | None = Form(default=None),
    async_mode: bool = Form(default=False),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    container: Container = Depends(get_container),
    principal: IdentityPrincipal | None = Depends(optional_authenticated_or_api_key),
    identity_service: IdentityService = Depends(get_identity_service),
) -> IngestionJob | DocumentWriteResponse:
    release_enabled = _release_pipeline_enabled(container)
    if release_enabled:
        _authorize_release_kb(container, kb_id, principal, identity_service.authorization.resolve)
    elif container.kb_registry.get(kb_id) is None:
        raise HTTPException(status_code=404, detail=f"unknown kb: {kb_id}")

    if release_enabled:
        key = _prepare_idempotency_key(idempotency_key)
        response.headers["Idempotency-Key"] = key
        _reject_release_pipeline_metadata(
            doc_company=doc_company,
            knowledge_metadata_json=knowledge_metadata_json,
            idempotency_key=key,
        )
        service = _change_service(container, key)
        content = await file.read(upload_security.MAX_UPLOAD_BYTES + 1)
        validation = _validate_upload(file, content)
        content_hash = _sha256(content)
        change_job = _invoke_change(
            lambda: service.add_document(
                kb_id,
                idempotency_key=key,
                content=content,
                display_name=validation.file_name,
                media_type=validation.content_type,
            ),
            key,
            kb_id=kb_id,
            change_type="add_document",
            content_hash=content_hash,
            display_name=validation.file_name,
        )
        return _successful_change_projection(
            change_job,
            file_name=validation.file_name,
            content_type=validation.content_type,
            content_hash=content_hash,
        )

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
    knowledge_metadata = _knowledge_metadata(knowledge_metadata_json)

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
        knowledge_metadata=knowledge_metadata,
    )

    return _start_ingest(container, job, str(path), doc_company, async_mode, background_tasks)


@router.patch(
    "/api/knowledge-bases/{kb_id}/files/{file_id}",
    response_model=_CHANGE_RESPONSE_MODEL,
)
def rename_file(
    kb_id: str,
    file_id: str,
    request: RenameFileRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    container: Container = Depends(get_container),
    principal: IdentityPrincipal | None = Depends(optional_authenticated_or_api_key),
    identity_service: IdentityService = Depends(get_identity_service),
) -> IngestionJob | DocumentWriteResponse:
    if _release_pipeline_enabled(container):
        _authorize_release_kb(container, kb_id, principal, identity_service.authorization.resolve)
        key = _prepare_idempotency_key(idempotency_key)
        response.headers["Idempotency-Key"] = key
        service = _change_service(container, key)
        change_job = _invoke_change(
            lambda: service.rename_document(
                kb_id,
                file_id,
                idempotency_key=key,
                display_name=request.file_name,
            ),
            key,
            kb_id=kb_id,
            change_type="rename_document",
            document_id=file_id,
            display_name=request.file_name,
        )
        current = _job_by_file(container, kb_id, file_id)
        return _successful_change_projection(
            change_job,
            file_name=request.file_name,
            content_type=current.content_type if current is not None else "",
            content_hash=current.content_hash if current is not None else None,
            knowledge_metadata=(current.knowledge_metadata if current is not None else None),
            enabled=current.enabled if current is not None else True,
        )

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
    container.vector_store.update_file_name(collection, file_id, request.file_name, kb_id=kb_id)
    return updated


@router.post(
    "/api/knowledge-bases/{kb_id}/files/{file_id}/replace",
    response_model=_CHANGE_RESPONSE_MODEL,
)
async def replace_file(
    kb_id: str,
    file_id: str,
    background_tasks: BackgroundTasks,
    response: Response,
    file: UploadFile = File(...),
    doc_company: str | None = Form(default=None),
    knowledge_metadata_json: str | None = Form(default=None),
    async_mode: bool = Form(default=False),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    container: Container = Depends(get_container),
    principal: IdentityPrincipal | None = Depends(optional_authenticated_or_api_key),
    identity_service: IdentityService = Depends(get_identity_service),
) -> IngestionJob | DocumentWriteResponse:
    if _release_pipeline_enabled(container):
        _authorize_release_kb(container, kb_id, principal, identity_service.authorization.resolve)
        key = _prepare_idempotency_key(idempotency_key)
        response.headers["Idempotency-Key"] = key
        _reject_release_pipeline_metadata(
            doc_company=doc_company,
            knowledge_metadata_json=knowledge_metadata_json,
            idempotency_key=key,
        )
        service = _change_service(container, key)
        content = await file.read(upload_security.MAX_UPLOAD_BYTES + 1)
        validation = _validate_upload(file, content)
        content_hash = _sha256(content)
        change_job = _invoke_change(
            lambda: service.replace_document(
                kb_id,
                file_id,
                idempotency_key=key,
                content=content,
                media_type=validation.content_type,
            ),
            key,
            kb_id=kb_id,
            change_type="replace_document",
            document_id=file_id,
            content_hash=content_hash,
        )
        current = _job_by_file(container, kb_id, file_id)
        return _successful_change_projection(
            change_job,
            file_name=current.file_name if current is not None else validation.file_name,
            content_type=validation.content_type,
            content_hash=content_hash,
            knowledge_metadata=(current.knowledge_metadata if current is not None else None),
            enabled=current.enabled if current is not None else True,
        )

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

    ingestion_collection = container.ingestion_service.collection_for_kb(kb_id)
    query_collection = str(container.collection_for_kb(kb_id))
    if ingestion_collection != query_collection:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "replacement_requires_active_index_rebuild",
                "message": (
                    "this knowledge base writes to a staging index; replace the file "
                    "through an active index rebuild so raw evidence and citations activate together"
                ),
                "file_id": file_id,
            },
        )

    knowledge_metadata = (
        _knowledge_metadata(knowledge_metadata_json)
        if knowledge_metadata_json is not None
        else dict(current.knowledge_metadata)
    )

    enabled = current.enabled
    old_path = container.file_store.path_for_file(kb_id, file_id)
    old_content = container.file_store.read(kb_id, file_id)
    old_suffix = old_path.suffix if old_path is not None else ""
    old_quality = container.file_quality_stats.get(file_id)
    if old_content is None:
        raise HTTPException(status_code=409, detail="existing raw file is unavailable")
    path = container.file_store.save(kb_id, file_id, content, suffix=validation.suffix)
    container.file_store.set_enabled(kb_id, file_id, enabled)

    job = IngestionJob(
        job_id=current.job_id,
        kb_id=kb_id,
        file_id=file_id,
        file_name=current.file_name,
        content_type=validation.content_type,
        content_hash=content_hash,
        knowledge_metadata=knowledge_metadata,
        enabled=enabled,
        created_at=current.created_at,
    )
    if async_mode:
        # Replacement rollback must finish before the response can claim a new
        # version. Keep replacement synchronous; ordinary new uploads still
        # retain the existing async mode.
        async_mode = False
    result = _start_ingest(container, job, str(path), doc_company, async_mode, background_tasks)
    if result.status not in {IngestionStatus.ready, IngestionStatus.pending_activation}:
        # Operate on the exact candidate path. ``FileStore.delete`` resolves
        # the first matching suffix and is therefore ambiguous while old and
        # replacement files coexist during a cross-suffix transaction.
        path.unlink(missing_ok=True)
        container.file_store.save(kb_id, file_id, old_content, suffix=old_suffix)
        container.file_store.set_enabled(kb_id, file_id, enabled)
        container.jobs[current.job_id] = current
        if old_quality is not None:
            container.file_quality_stats[file_id] = old_quality
        else:
            container.file_quality_stats.pop(file_id, None)
        raise HTTPException(
            status_code=409,
            detail={
                "code": "replacement_ingestion_failed",
                "message": "replacement was rejected; the previous file version was restored",
                "file_id": file_id,
                "failed_status": result.status.value,
                "reason": result.error or "replacement ingestion did not become queryable",
            },
        )
    if old_suffix and old_suffix != validation.suffix:
        old_path.unlink(missing_ok=True)
    return result


def _release_pipeline_enabled(container: Container) -> bool:
    value = getattr(container, "knowledge_base_release_pipeline_enabled", None)
    if isinstance(value, bool):
        return value
    return get_settings().flags.knowledge_base_release_pipeline


def _require_release_principal(
    principal: IdentityPrincipal | None,
) -> IdentityPrincipal:
    if principal is None:
        raise HTTPException(status_code=401, detail="authentication required")
    return principal


def _authorize_release_kb(
    container: Container,
    kb_id: str,
    principal: IdentityPrincipal | None,
    resolve_authorization: Callable[[IdentityPrincipal], AuthorizationContext],
    *,
    required_capability: str = "knowledge.kb.manage",
) -> KnowledgeBase:
    authenticated = _require_release_principal(principal)
    try:
        candidate = container.kb_registry.get(kb_id)
        if candidate is None:
            raise HTTPException(status_code=404, detail=f"unknown kb: {kb_id}")
        if not isinstance(candidate, KnowledgeBase):
            raise TypeError("invalid knowledge-base registry result")
        knowledge_base = KnowledgeBase.model_validate(
            candidate.model_dump(mode="python", warnings="error")
        )
        if knowledge_base.kb_id != kb_id:
            raise ValueError("knowledge-base registry scope mismatch")
    except HTTPException:
        raise
    except Exception:
        raise _change_unavailable(None) from None

    authorization = resolve_authorization(authenticated)
    if authorization.user_status is not UserStatus.ACTIVE or not authorization.has_capability(
        required_capability
    ):
        raise HTTPException(status_code=403, detail="knowledge base access denied")
    if authorization.has_capability("system.platform.manage"):
        return knowledge_base
    if (
        knowledge_base.owner_actor_id is None
        or knowledge_base.owner_actor_id != authenticated.user_id
    ):
        raise HTTPException(status_code=403, detail="knowledge base access denied")
    return knowledge_base


def _prepare_idempotency_key(value: str | None) -> str:
    if value is None:
        return uuid.uuid4().hex
    if any(ord(character) < 0x20 or ord(character) == 0x7F for character in value):
        raise _invalid_idempotency_key()
    normalized = value.strip()
    if not normalized or len(normalized) > 256:
        raise _invalid_idempotency_key()
    return normalized


def _invalid_idempotency_key() -> HTTPException:
    return HTTPException(
        status_code=422,
        detail={
            "code": "INVALID_IDEMPOTENCY_KEY",
            "message": "Idempotency-Key must contain 1 to 256 printable characters",
        },
    )


def _reject_release_pipeline_metadata(
    *,
    doc_company: str | None,
    knowledge_metadata_json: str | None,
    idempotency_key: str,
) -> None:
    if doc_company is None and knowledge_metadata_json is None:
        return
    raise HTTPException(
        status_code=409,
        detail={
            "code": "KNOWLEDGE_BASE_RELEASE_PIPELINE_UNSUPPORTED_INPUT",
            "message": "release-pipeline writes do not support legacy document metadata",
        },
        headers={"Idempotency-Key": idempotency_key},
    )


def _change_service(container: Container, idempotency_key: str | None) -> Any:
    service = getattr(container, "knowledge_base_change_service", None)
    if service is None:
        raise _change_unavailable(idempotency_key)
    return service


def _validate_upload(file: UploadFile, content: bytes) -> UploadValidation:
    try:
        return upload_security.validate_upload(file.filename, file.content_type, content)
    except UploadRejected as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from None


def _invoke_change(
    operation: Callable[[], KnowledgeBaseChangeJob],
    idempotency_key: str,
    *,
    kb_id: str,
    change_type: str,
    document_id: str | None = None,
    content_hash: str | None = None,
    display_name: str | None = None,
) -> KnowledgeBaseChangeJob:
    try:
        job = _revalidate_change_job(operation())
        change = job.change
        invalid_result = (
            job.kb_id != kb_id
            or job.idempotency_key != idempotency_key
            or change.change_type != change_type
            or (document_id is not None and change.document_id != document_id)
            or (content_hash is not None and getattr(change, "content_hash", None) != content_hash)
            or (display_name is not None and getattr(change, "display_name", None) != display_name)
        )
        if invalid_result:
            raise ValueError("knowledge-base change result does not match request")
    except KnowledgeBaseChangeError as exc:
        status_code = _CHANGE_ERROR_STATUS.get(exc.code)
        if status_code is None:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "KNOWLEDGE_BASE_CHANGE_REJECTED",
                    "message": "knowledge base change rejected",
                },
                headers={"Idempotency-Key": idempotency_key},
            ) from None
        raise HTTPException(
            status_code=status_code,
            detail={
                "code": exc.code,
                "message": "knowledge base change rejected",
            },
            headers={"Idempotency-Key": idempotency_key},
        ) from None
    except Exception:
        raise _change_unavailable(idempotency_key) from None
    return job


def _revalidate_change_job(candidate: object) -> KnowledgeBaseChangeJob:
    if not isinstance(candidate, KnowledgeBaseChangeJob):
        raise TypeError("invalid knowledge-base change job")
    return KnowledgeBaseChangeJob.model_validate(
        candidate.model_dump(mode="python", warnings="error")
    )


def _successful_change_projection(
    job: KnowledgeBaseChangeJob,
    *,
    file_name: str,
    content_type: str,
    content_hash: str | None,
    knowledge_metadata: dict[str, Any] | None = None,
    enabled: bool = True,
) -> DocumentWriteResponse:
    if job.status != "succeeded" or job.result_content_version_id is None:
        raise _change_job_failure(job)
    return _change_projection(
        job,
        file_name=file_name,
        content_type=content_type,
        content_hash=content_hash,
        knowledge_metadata=knowledge_metadata,
        enabled=enabled,
    )


def _change_projection(
    job: KnowledgeBaseChangeJob,
    *,
    file_name: str | None = None,
    content_type: str = "",
    content_hash: str | None = None,
    knowledge_metadata: dict[str, Any] | None = None,
    enabled: bool = True,
) -> DocumentWriteResponse:
    change = job.change
    document_id = change.document_id
    resolved_name = file_name
    if resolved_name is None:
        candidate_name = getattr(change, "display_name", None)
        resolved_name = candidate_name if isinstance(candidate_name, str) else document_id
    if content_hash is None:
        candidate_hash = getattr(change, "content_hash", None)
        content_hash = candidate_hash if isinstance(candidate_hash, str) else None

    if job.status == "succeeded":
        status = IngestionStatus.pending_activation
        error = None
    elif job.status in {"failed", "cancelled"}:
        status = IngestionStatus.failed
        error = _safe_change_job_code(job)
    else:
        status = IngestionStatus.uploaded
        error = None

    return DocumentWriteResponse(
        job_id=job.change_job_id,
        kb_id=job.kb_id,
        file_id=document_id,
        file_name=resolved_name,
        content_type=content_type,
        content_hash=content_hash,
        knowledge_metadata=knowledge_metadata or {},
        status=status,
        enabled=enabled,
        error=error,
        stage=status.value,
        progress=progress_for_status(status),
        created_at=job.created_at,
        updated_at=job.updated_at,
        change_job_id=job.change_job_id,
        content_version_id=job.result_content_version_id,
        idempotency_key=job.idempotency_key,
    )


def _change_job_failure(job: KnowledgeBaseChangeJob) -> HTTPException:
    safe_code = _safe_change_job_code(job)
    status_code = _CHANGE_ERROR_STATUS.get(safe_code, 503)
    if job.status in {"queued", "running"}:
        safe_code = "KNOWLEDGE_BASE_CHANGE_PENDING"
        status_code = 503
    elif job.status == "cancelled":
        safe_code = "KNOWLEDGE_BASE_CHANGE_CANCELLED"
        status_code = 409
    return HTTPException(
        status_code=status_code,
        detail={
            "code": safe_code,
            "message": "knowledge base change did not produce a candidate version",
        },
        headers={"Idempotency-Key": job.idempotency_key},
    )


def _safe_change_job_code(job: KnowledgeBaseChangeJob) -> str:
    if job.error is not None and job.error.code in _CHANGE_ERROR_STATUS:
        return job.error.code
    return "KNOWLEDGE_BASE_CHANGE_FAILED"


def _change_unavailable(idempotency_key: str | None) -> HTTPException:
    return HTTPException(
        status_code=503,
        detail={
            "code": "KNOWLEDGE_BASE_RELEASE_PIPELINE_UNAVAILABLE",
            "message": "knowledge base change unavailable",
        },
        headers=({"Idempotency-Key": idempotency_key} if idempotency_key is not None else None),
    )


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


@router.get(
    "/api/documents/{job_id}",
    response_model=_CHANGE_RESPONSE_MODEL,
    response_model_exclude={"idempotency_key"},
)
def get_job(
    job_id: str,
    container: Container = Depends(get_container),
    principal: IdentityPrincipal | None = Depends(optional_authenticated_or_api_key),
    identity_service: IdentityService = Depends(get_identity_service),
) -> IngestionJob | DocumentWriteResponse:
    release_enabled = _release_pipeline_enabled(container)
    if release_enabled:
        _require_release_principal(principal)

    job = container.jobs.get(job_id)
    change_job = _candidate_change_job(container, job_id) if release_enabled else None
    if job is not None and change_job is not None:
        raise _ambiguous_change_job_scope()
    if job is not None:
        if release_enabled:
            _authorize_release_kb(
                container, job.kb_id, principal, identity_service.authorization.resolve
            )
        return job
    if change_job is not None:
        _authorize_release_kb(
            container, change_job.kb_id, principal, identity_service.authorization.resolve
        )
        current = _job_by_file(container, change_job.kb_id, change_job.change.document_id)
        return _change_projection(
            change_job,
            file_name=current.file_name if current is not None else None,
            content_type=current.content_type if current is not None else "",
            content_hash=current.content_hash if current is not None else None,
            knowledge_metadata=(current.knowledge_metadata if current is not None else None),
            enabled=current.enabled if current is not None else True,
        )
    raise HTTPException(status_code=404, detail=f"unknown job: {job_id}")


@router.get("/api/documents/{job_id}/logs")
def get_job_logs(
    job_id: str,
    container: Container = Depends(get_container),
    principal: IdentityPrincipal | None = Depends(optional_authenticated_or_api_key),
    identity_service: IdentityService = Depends(get_identity_service),
) -> list[dict]:
    """P1-1: per-stage ingest logs for the upload progress UI, oldest→newest.
    404 for an unknown job_id."""
    release_enabled = _release_pipeline_enabled(container)
    if release_enabled:
        _require_release_principal(principal)

    legacy_job = container.jobs.get(job_id)
    change_job = _candidate_change_job(container, job_id) if release_enabled else None
    if legacy_job is not None and change_job is not None:
        raise _ambiguous_change_job_scope()
    if legacy_job is not None:
        if release_enabled:
            _authorize_release_kb(
                container, legacy_job.kb_id, principal, identity_service.authorization.resolve
            )
        return container.jobs.read_logs(job_id)
    if change_job is not None:
        _authorize_release_kb(
            container, change_job.kb_id, principal, identity_service.authorization.resolve
        )
        projection = _change_projection(change_job)
        message = "knowledge base change candidate pending activation"
        if projection.status == IngestionStatus.failed:
            message = "knowledge base change failed"
        elif projection.status == IngestionStatus.uploaded:
            message = "knowledge base change is processing"
        return [
            {
                "ts": change_job.updated_at.isoformat(),
                "stage": projection.stage,
                "message": message,
            }
        ]
    raise HTTPException(status_code=404, detail=f"unknown job: {job_id}")


def _candidate_change_job(
    container: Container, change_job_id: str
) -> KnowledgeBaseChangeJob | None:
    store = getattr(container, "knowledge_base_change_store", None)
    get_candidate = getattr(store, "get", None)
    if not callable(get_candidate):
        raise _change_unavailable(None)

    try:
        knowledge_bases: list[KnowledgeBase] = []
        seen_kb_ids: set[str] = set()
        for candidate in container.kb_registry.list():
            if not isinstance(candidate, KnowledgeBase):
                raise TypeError("invalid knowledge-base registry result")
            knowledge_base = KnowledgeBase.model_validate(
                candidate.model_dump(mode="python", warnings="error")
            )
            if knowledge_base.kb_id in seen_kb_ids:
                raise ValueError("duplicate knowledge-base registry scope")
            seen_kb_ids.add(knowledge_base.kb_id)
            knowledge_bases.append(knowledge_base)

        matches: list[KnowledgeBaseChangeJob] = []
        for knowledge_base in knowledge_bases:
            candidate = get_candidate(knowledge_base.kb_id, change_job_id)
            if candidate is None:
                continue
            job = _revalidate_change_job(candidate)
            if job.kb_id != knowledge_base.kb_id or job.change_job_id != change_job_id:
                raise ValueError("knowledge-base change job scope mismatch")
            matches.append(job)
    except Exception:
        raise _change_unavailable(None) from None

    if len(matches) > 1:
        raise _ambiguous_change_job_scope()
    return matches[0] if matches else None


def _ambiguous_change_job_scope() -> HTTPException:
    return HTTPException(
        status_code=409,
        detail={
            "code": "KNOWLEDGE_BASE_CHANGE_JOB_SCOPE_AMBIGUOUS",
            "message": "knowledge base change job scope is ambiguous",
        },
    )


@router.get("/api/knowledge-bases/{kb_id}/table-facts", response_model=list[TableFact])
def query_table_facts(
    kb_id: str,
    company: str,
    container: Container = Depends(get_container),
    principal: IdentityPrincipal | None = Depends(optional_authenticated_or_api_key),
    identity_service: IdentityService = Depends(get_identity_service),
) -> list[TableFact]:
    if _release_pipeline_enabled(container):
        _authorize_release_kb(
            container,
            kb_id,
            principal,
            identity_service.authorization.resolve,
            required_capability="knowledge.query.execute",
        )
    return [
        fact
        for fact in container.table_fact_repo.query_by_company(kb_id, company)
        if fact.kb_id == kb_id and _document_available(container, kb_id, fact.file_id)
    ]


def _document_available(container: Container, kb_id: str, file_id: str) -> bool:
    runtime_check = getattr(container, "document_available", None)
    if _release_pipeline_enabled(container):
        if not callable(runtime_check):
            return False
        try:
            return runtime_check(kb_id, file_id) is True
        except Exception:
            return False

    if runtime_check is not None:
        if not callable(runtime_check):
            return False
        try:
            return runtime_check(kb_id, file_id) is True
        except Exception:
            return False
    return container.file_store.is_enabled(kb_id, file_id)
