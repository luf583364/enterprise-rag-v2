"""Authenticated, KB-scoped operations API for ChangeJobs and Releases."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, Literal, TypeVar

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.api.auth import (
    get_authorization_context_or_api_key,
    require_authenticated_or_api_key,
)
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.knowledge_base.knowledge_base_operations_service import (
    CreateKnowledgeBaseProfileDraftRequest,
    CandidateTopicReviewRequest,
    KnowledgeBaseCandidateIndexBuildOperationRequest,
    KnowledgeBaseFirstReleaseProfile,
    KnowledgeBaseDocumentCatalog,
    KnowledgeBaseDocumentTopicSuggestions,
    KnowledgeBaseLegacyImportPreview,
    KnowledgeBaseLegacyImportResult,
    KnowledgeBaseProfileIndexBuildOperationRequest,
    KnowledgeBaseProfileVersionPublishRequest,
    KnowledgeBasePublishOperationRequest,
    PublishDocumentBusinessDateV1,
    PublishDocumentTopicsV1,
    KnowledgeBasePublishReadiness,
    KnowledgeBasePublishResult,
    KnowledgeBaseReleaseBuildOperationRequest,
    KnowledgeBaseOperationsService,
    KnowledgeBaseReleaseValidationResult,
)
from app.application.ingestion.index_rebuild_service import KnowledgeBaseCandidateIndexBuildResult
from app.application.knowledge_base.knowledge_base_profile_suggester import (
    KnowledgeBaseProfileSuggestion,
)
from app.domain.identity.models import IdentityPrincipal
from app.domain.ingestion.parsers.base import XlsxTableBoundaryReview
from app.domain.ingestion.parsers.text_parser import TEXT_DECODE_FAILED_MESSAGE
from app.domain.knowledge_base.errors import KnowledgeBaseOperationsError
from app.domain.knowledge_base.releases import (
    KnowledgeBaseActivationEvent,
    KnowledgeBaseProfileIndexVersion,
    KnowledgeBaseProfileVersion,
    KnowledgeBaseRelease,
)
from app.schemas.knowledge_base_releases import (
    BuildKnowledgeBaseCandidateIndexesBody,
    BuildKnowledgeBaseReleaseBody,
    ClaimChangeJobsRequest,
    CreateKnowledgeBaseProfileDraftBody,
    ImportLegacyKnowledgeBaseFilesBody,
    KnowledgeBaseChangeJobLeaseResponse,
    KnowledgeBaseChangeJobResponse,
    KnowledgeBaseProfileDraftResponse,
    PublishKnowledgeBaseBody,
    PublishKnowledgeBaseProfileVersionBody,
    RecoverChangeJobsRequest,
    ReleaseSwitchRequest,
    RetryChangeJobRequest,
)


router = APIRouter(
    prefix="/api/admin/knowledge-base-operations",
    tags=["kb-operations"],
    dependencies=[Depends(require_authenticated_or_api_key)],
)
_T = TypeVar("_T")


def get_knowledge_base_operations_service(request: Request) -> KnowledgeBaseOperationsService:
    """Production injection seam; Container/main owns rollout and construction."""

    candidate = getattr(request.app.state, "knowledge_base_operations_service", None)
    if candidate is None:
        provider = getattr(
            request.app.state,
            "knowledge_base_operations_service_provider",
            None,
        )
        if callable(provider):
            try:
                container = provider()
                candidate = getattr(container, "knowledge_base_operations_service", None)
            except Exception:
                raise _operation_http_error("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from None
            if isinstance(candidate, KnowledgeBaseOperationsService):
                request.app.state.knowledge_base_operations_service = candidate
    if not isinstance(candidate, KnowledgeBaseOperationsService):
        raise _operation_http_error("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
    return candidate


OperationsService = Annotated[
    KnowledgeBaseOperationsService,
    Depends(get_knowledge_base_operations_service),
]
Principal = Annotated[IdentityPrincipal, Depends(require_authenticated_or_api_key)]
Authorization = Annotated[
    AuthorizationContext,
    Depends(get_authorization_context_or_api_key),
]


@router.get("/jobs", response_model=list[KnowledgeBaseChangeJobResponse])
def list_change_jobs(
    service: OperationsService,
    principal: Principal,
    authorization: Authorization,
    kb_id: str | None = Query(default=None, min_length=1, max_length=64),
    job_status: Literal["queued", "running", "succeeded", "failed", "cancelled"] | None = Query(
        default=None, alias="status"
    ),
    limit: int = Query(default=100, ge=1, le=100),
) -> tuple[KnowledgeBaseChangeJobResponse, ...]:
    jobs = _invoke(
        lambda: service.list_change_jobs(
            actor_id=principal.user_id,
            role=authorization,
            kb_id=kb_id,
            status=job_status,
            limit=limit,
        )
    )
    return tuple(KnowledgeBaseChangeJobResponse.from_domain(job) for job in jobs)


@router.get("/jobs/{kb_id}/{change_job_id}", response_model=KnowledgeBaseChangeJobResponse)
def get_change_job(
    kb_id: str,
    change_job_id: str,
    service: OperationsService,
    principal: Principal,
    authorization: Authorization,
) -> KnowledgeBaseChangeJobResponse:
    job = _invoke(
        lambda: service.get_change_job(
            kb_id,
            change_job_id,
            actor_id=principal.user_id,
            role=authorization,
        )
    )
    return KnowledgeBaseChangeJobResponse.from_domain(job)


@router.post("/jobs/claim", response_model=list[KnowledgeBaseChangeJobLeaseResponse])
def claim_change_jobs(
    request: ClaimChangeJobsRequest,
    service: OperationsService,
    principal: Principal,
    authorization: Authorization,
) -> tuple[KnowledgeBaseChangeJobLeaseResponse, ...]:
    leases = _invoke(
        lambda: service.claim_change_jobs(
            kb_id=request.kb_id,
            worker_id=request.worker_id,
            limit=request.limit,
            actor_id=principal.user_id,
            role=authorization,
        )
    )
    return tuple(KnowledgeBaseChangeJobLeaseResponse.from_domain(lease) for lease in leases)


@router.post(
    "/jobs/{kb_id}/{change_job_id}/retry",
    response_model=KnowledgeBaseChangeJobResponse,
)
def retry_change_job(
    kb_id: str,
    change_job_id: str,
    request: RetryChangeJobRequest,
    service: OperationsService,
    principal: Principal,
    authorization: Authorization,
) -> KnowledgeBaseChangeJobResponse:
    job = _invoke(
        lambda: service.retry_change_job(
            kb_id,
            change_job_id,
            worker_id=request.worker_id,
            lease_id=request.lease_id,
            fencing_token=request.fencing_token,
            actor_id=principal.user_id,
            role=authorization,
        )
    )
    return KnowledgeBaseChangeJobResponse.from_domain(job)


@router.post(
    "/jobs/{kb_id}/{change_job_id}/cancel",
    response_model=KnowledgeBaseChangeJobResponse,
)
def cancel_change_job(
    kb_id: str,
    change_job_id: str,
    service: OperationsService,
    principal: Principal,
    authorization: Authorization,
) -> KnowledgeBaseChangeJobResponse:
    job = _invoke(
        lambda: service.cancel_change_job(
            kb_id,
            change_job_id,
            actor_id=principal.user_id,
            role=authorization,
        )
    )
    return KnowledgeBaseChangeJobResponse.from_domain(job)


@router.post("/jobs/recover", response_model=list[KnowledgeBaseChangeJobResponse])
def recover_change_jobs(
    request: RecoverChangeJobsRequest,
    service: OperationsService,
    principal: Principal,
    authorization: Authorization,
) -> tuple[KnowledgeBaseChangeJobResponse, ...]:
    jobs = _invoke(
        lambda: service.recover_expired_change_jobs(
            kb_id=request.kb_id,
            limit=request.limit,
            actor_id=principal.user_id,
            role=authorization,
        )
    )
    return tuple(KnowledgeBaseChangeJobResponse.from_domain(job) for job in jobs)


@router.get("/kb/{kb_id}/releases", response_model=list[KnowledgeBaseRelease])
def list_releases(
    kb_id: str,
    service: OperationsService,
    principal: Principal,
    authorization: Authorization,
    limit: int = Query(default=100, ge=1, le=100),
) -> tuple[KnowledgeBaseRelease, ...]:
    return _invoke(
        lambda: service.list_releases(
            kb_id,
            actor_id=principal.user_id,
            role=authorization,
            limit=limit,
        )
    )


@router.get(
    "/kb/{kb_id}/activation-events",
    response_model=list[KnowledgeBaseActivationEvent],
)
def list_activation_events(
    kb_id: str,
    service: OperationsService,
    principal: Principal,
    authorization: Authorization,
    limit: int = Query(default=100, ge=1, le=100),
) -> tuple[KnowledgeBaseActivationEvent, ...]:
    return _invoke(
        lambda: service.list_activation_events(
            kb_id,
            actor_id=principal.user_id,
            role=authorization,
            limit=limit,
        )
    )


@router.get(
    "/kb/{kb_id}/publish-readiness",
    response_model=KnowledgeBasePublishReadiness,
)
def get_publish_readiness(
    kb_id: str,
    service: OperationsService,
    principal: Principal,
    authorization: Authorization,
) -> KnowledgeBasePublishReadiness:
    return _invoke(
        lambda: service.get_publish_readiness(
            kb_id,
            actor_id=principal.user_id,
            role=authorization,
        )
    )


@router.get(
    "/kb/{kb_id}/profile-suggestion",
    response_model=KnowledgeBaseProfileSuggestion,
)
def get_profile_suggestion(
    kb_id: str,
    service: OperationsService,
    principal: Principal,
    authorization: Authorization,
) -> KnowledgeBaseProfileSuggestion:
    return _invoke(
        lambda: service.suggest_profile(
            kb_id,
            actor_id=principal.user_id,
            role=authorization,
        )
    )


@router.get(
    "/kb/{kb_id}/documents",
    response_model=KnowledgeBaseDocumentCatalog,
)
def get_document_catalog(
    kb_id: str,
    service: OperationsService,
    principal: Principal,
    authorization: Authorization,
) -> KnowledgeBaseDocumentCatalog:
    return _invoke(
        lambda: service.get_document_catalog(
            kb_id,
            actor_id=principal.user_id,
            role=authorization,
        )
    )


@router.get(
    "/kb/{kb_id}/legacy-import/preview",
    response_model=KnowledgeBaseLegacyImportPreview,
)
def get_legacy_import_preview(
    kb_id: str,
    service: OperationsService,
    principal: Principal,
    authorization: Authorization,
) -> KnowledgeBaseLegacyImportPreview:
    return _invoke(
        lambda: service.get_legacy_import_preview(
            kb_id,
            actor_id=principal.user_id,
            role=authorization,
        )
    )


@router.post(
    "/kb/{kb_id}/legacy-import",
    response_model=KnowledgeBaseLegacyImportResult,
)
def import_legacy_files(
    kb_id: str,
    request: ImportLegacyKnowledgeBaseFilesBody,
    service: OperationsService,
    principal: Principal,
    authorization: Authorization,
) -> KnowledgeBaseLegacyImportResult:
    return _invoke(
        lambda: service.import_legacy_files(
            kb_id,
            expected_plan_hash=request.expected_plan_hash,
            actor_id=principal.user_id,
            role=authorization,
        )
    )


@router.post(
    "/kb/{kb_id}/publish",
    response_model=KnowledgeBasePublishResult,
)
def publish_pending_content(
    kb_id: str,
    request: PublishKnowledgeBaseBody,
    service: OperationsService,
    principal: Principal,
    authorization: Authorization,
) -> KnowledgeBasePublishResult:
    profile = request.first_release_profile
    return _invoke(
        lambda: service.publish_pending_content(
            KnowledgeBasePublishOperationRequest(
                kb_id=kb_id,
                expected_active_release_id=request.expected_active_release_id,
                expected_row_version=request.expected_row_version,
                expected_content_version_id=request.expected_content_version_id,
                expected_content_manifest_hash=request.expected_content_manifest_hash,
                model_access_snapshot_id=request.model_access_snapshot_id,
                network_mode=request.network_mode,
                reason=request.reason,
                business_dates=tuple(
                    PublishDocumentBusinessDateV1(**item.model_dump())
                    for item in request.business_dates
                ),
                document_title=request.document_title,
                document_topics=tuple(
                    PublishDocumentTopicsV1(**item.model_dump()) for item in request.document_topics
                ),
                first_release_profile=(
                    KnowledgeBaseFirstReleaseProfile(**profile.model_dump())
                    if profile is not None
                    else None
                ),
            ),
            actor_id=principal.user_id,
            role=authorization,
            credential_kind=principal.credential_kind,
            auth_session_id=_auth_session_id(principal),
        )
    )


@router.post(
    "/kb/{kb_id}/profile-drafts",
    response_model=KnowledgeBaseProfileDraftResponse,
)
def create_profile_draft(
    kb_id: str,
    request: CreateKnowledgeBaseProfileDraftBody,
    service: OperationsService,
    principal: Principal,
    authorization: Authorization,
) -> KnowledgeBaseProfileDraftResponse:
    draft = _invoke(
        lambda: service.create_profile_draft(
            CreateKnowledgeBaseProfileDraftRequest(kb_id=kb_id, **request.model_dump()),
            actor_id=principal.user_id,
            role=authorization,
            credential_kind=principal.credential_kind,
            auth_session_id=_auth_session_id(principal),
        )
    )
    return KnowledgeBaseProfileDraftResponse.from_domain(draft)


@router.post(
    "/kb/{kb_id}/profile-versions/publish",
    response_model=KnowledgeBaseProfileVersion,
)
def publish_profile_version(
    kb_id: str,
    request: PublishKnowledgeBaseProfileVersionBody,
    service: OperationsService,
    principal: Principal,
    authorization: Authorization,
) -> KnowledgeBaseProfileVersion:
    return _invoke(
        lambda: service.publish_profile_version(
            KnowledgeBaseProfileVersionPublishRequest(
                kb_id=kb_id,
                profile_draft_id=request.profile_draft_id,
                expected_profile_draft_hash=request.expected_profile_draft_hash,
                confirmation="human_approved",
                expected_active_release_id=request.expected_active_release_id,
                expected_row_version=request.expected_row_version,
            ),
            actor_id=principal.user_id,
            role=authorization,
            credential_kind=principal.credential_kind,
            auth_session_id=_auth_session_id(principal),
        )
    )


@router.post(
    "/kb/{kb_id}/candidate-indexes/build",
    response_model=KnowledgeBaseCandidateIndexBuildResult,
)
def build_candidate_indexes(
    kb_id: str,
    request: BuildKnowledgeBaseCandidateIndexesBody,
    service: OperationsService,
    principal: Principal,
    authorization: Authorization,
) -> KnowledgeBaseCandidateIndexBuildResult:
    return _invoke(
        lambda: service.build_candidate_indexes(
            KnowledgeBaseCandidateIndexBuildOperationRequest(
                kb_id=kb_id,
                **request.model_dump(),
            ),
            actor_id=principal.user_id,
            role=authorization,
            credential_kind=principal.credential_kind,
            auth_session_id=_auth_session_id(principal),
        )
    )


class TopicSuggestionsBody(BuildKnowledgeBaseCandidateIndexesBody):
    review: CandidateTopicReviewRequest | None = None


@router.post(
    "/kb/{kb_id}/topic-suggestions",
    response_model=KnowledgeBaseDocumentTopicSuggestions,
)
def suggest_document_topics(
    kb_id: str,
    request: TopicSuggestionsBody,
    service: OperationsService,
    principal: Principal,
    authorization: Authorization,
    offset: Annotated[int, Query(ge=0, le=1000)] = 0,
) -> KnowledgeBaseDocumentTopicSuggestions:
    return _invoke(
        lambda: service.suggest_topics(
            KnowledgeBaseCandidateIndexBuildOperationRequest(
                kb_id=kb_id, **request.model_dump(exclude={"review"})
            ),
            review=request.review,
            offset=offset,
            actor_id=principal.user_id,
            role=authorization,
            credential_kind=principal.credential_kind,
            auth_session_id=_auth_session_id(principal),
        )
    )


@router.post(
    "/kb/{kb_id}/releases/build",
    response_model=KnowledgeBaseRelease,
)
def build_release_candidate(
    kb_id: str,
    request: BuildKnowledgeBaseReleaseBody,
    service: OperationsService,
    principal: Principal,
    authorization: Authorization,
) -> KnowledgeBaseRelease:
    return _invoke(
        lambda: service.build_release_candidate(
            KnowledgeBaseReleaseBuildOperationRequest(kb_id=kb_id, **request.model_dump()),
            actor_id=principal.user_id,
            role=authorization,
            credential_kind=principal.credential_kind,
            auth_session_id=_auth_session_id(principal),
        )
    )


@router.post(
    "/kb/{kb_id}/releases/{release_id}/validate",
    response_model=KnowledgeBaseReleaseValidationResult,
)
def validate_release(
    kb_id: str,
    release_id: str,
    service: OperationsService,
    principal: Principal,
    authorization: Authorization,
) -> KnowledgeBaseReleaseValidationResult:
    return _invoke(
        lambda: service.validate_release(
            kb_id,
            release_id,
            actor_id=principal.user_id,
            role=authorization,
        )
    )


@router.post(
    "/profile-indexes/build",
    response_model=KnowledgeBaseProfileIndexVersion,
)
def build_profile_index(
    request: KnowledgeBaseProfileIndexBuildOperationRequest,
    service: OperationsService,
    principal: Principal,
    authorization: Authorization,
) -> KnowledgeBaseProfileIndexVersion:
    return _invoke(
        lambda: service.build_profile_index(
            request,
            actor_id=principal.user_id,
            role=authorization,
            credential_kind=principal.credential_kind,
            auth_session_id=(
                principal.session_id if principal.credential_kind == "auth_session" else None
            ),
        )
    )


@router.post("/kb/{kb_id}/activate", response_model=KnowledgeBaseActivationEvent)
def activate_release(
    kb_id: str,
    request: ReleaseSwitchRequest,
    service: OperationsService,
    principal: Principal,
    authorization: Authorization,
) -> KnowledgeBaseActivationEvent:
    return _switch("activate", kb_id, request, service, principal, authorization)


@router.post("/kb/{kb_id}/rollback", response_model=KnowledgeBaseActivationEvent)
def rollback_release(
    kb_id: str,
    request: ReleaseSwitchRequest,
    service: OperationsService,
    principal: Principal,
    authorization: Authorization,
) -> KnowledgeBaseActivationEvent:
    return _switch("rollback", kb_id, request, service, principal, authorization)


def _switch(
    action: Literal["activate", "rollback"],
    kb_id: str,
    request: ReleaseSwitchRequest,
    service: KnowledgeBaseOperationsService,
    principal: IdentityPrincipal,
    authorization: AuthorizationContext,
) -> KnowledgeBaseActivationEvent:
    return _invoke(
        lambda: service.switch_release(
            action=action,
            kb_id=kb_id,
            release_id=request.release_id,
            expected_active_release_id=request.expected_active_release_id,
            expected_row_version=request.expected_row_version,
            actor_id=principal.user_id,
            role=authorization,
            reason=request.reason,
            credential_kind=principal.credential_kind,
            auth_session_id=(
                principal.session_id if principal.credential_kind == "auth_session" else None
            ),
        )
    )


def _invoke(operation: Callable[[], _T]) -> _T:
    try:
        return operation()
    except KnowledgeBaseOperationsError as exc:
        raise _operation_http_error(
            exc.code,
            ocr_pages=exc.ocr_pages,
            xlsx_boundary_review=exc.xlsx_boundary_review,
            document_name=exc.document_name,
            document_id=exc.document_id,
        ) from None
    except HTTPException:
        raise
    except Exception:
        raise _operation_http_error("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from None


def _auth_session_id(principal: IdentityPrincipal) -> str | None:
    return principal.session_id if principal.credential_kind == "auth_session" else None


def _operation_http_error(
    code: str,
    *,
    ocr_pages: tuple[int, ...] = (),
    xlsx_boundary_review: XlsxTableBoundaryReview | None = None,
    document_name: str | None = None,
    document_id: str | None = None,
) -> HTTPException:
    safe_code = KnowledgeBaseOperationsError(code).code
    status_code = {
        "KNOWLEDGE_BASE_CHANGE_JOB_NOT_FOUND": 404,
        "KNOWLEDGE_BASE_RELEASE_NOT_FOUND": 404,
        "KNOWLEDGE_BASE_OPERATION_FORBIDDEN": 403,
        "KNOWLEDGE_BASE_CHANGE_JOB_CONFLICT": 409,
        "KNOWLEDGE_BASE_CHANGE_LEASE_CONFLICT": 409,
        "KNOWLEDGE_BASE_CHANGE_RETRY_EXHAUSTED": 409,
        "KNOWLEDGE_BASE_RELEASE_CONFLICT": 409,
        "KNOWLEDGE_BASE_WORKFLOW_CONFLICT": 409,
        "KNOWLEDGE_BASE_TOPIC_MODEL_REQUIRED": 409,
        "KNOWLEDGE_BASE_TOPIC_TEXT_INCOMPLETE": 422,
        "KNOWLEDGE_BASE_TOPIC_TEXT_TOO_LARGE": 413,
        "KNOWLEDGE_BASE_PDF_OCR_INCOMPLETE": 409,
        "KNOWLEDGE_BASE_CANDIDATE_DOCUMENT_PARSE_FAILED": 409,
        "KNOWLEDGE_BASE_TEXT_DECODE_FAILED": 409,
        "KNOWLEDGE_BASE_XLSX_TABLE_BOUNDARY_REVIEW_REQUIRED": 409,
        "KNOWLEDGE_BASE_RELEASE_VALIDATION_FAILED": 409,
        "KNOWLEDGE_BASE_PROFILE_REQUIRED": 409,
        "KNOWLEDGE_BASE_NOTHING_TO_PUBLISH": 409,
        "KNOWLEDGE_BASE_LEGACY_IMPORT_CONFLICT": 409,
        "KNOWLEDGE_BASE_PROFILE_WORKFLOW_UNAVAILABLE": 503,
        "KNOWLEDGE_BASE_PROFILE_SUGGESTION_UNAVAILABLE": 503,
        "KNOWLEDGE_BASE_CANDIDATE_INDEX_BUILDER_UNAVAILABLE": 503,
        "KNOWLEDGE_BASE_RELEASE_BUILDER_UNAVAILABLE": 503,
        "KNOWLEDGE_BASE_OPERATION_UNAVAILABLE": 503,
    }.get(safe_code, 503)
    message = "knowledge base operation rejected"
    if safe_code == "KNOWLEDGE_BASE_TOPIC_MODEL_REQUIRED":
        message = "请先在模型管理中为「文档标签生成」选择云端模型并发布配置。"
    elif safe_code == "KNOWLEDGE_BASE_TOPIC_TEXT_INCOMPLETE":
        message = "无法取得本次修订的完整正文，请核对文件解析和 OCR 状态。"
    elif safe_code == "KNOWLEDGE_BASE_TOPIC_TEXT_TOO_LARGE":
        message = "完整正文超出所选模型的上下文或单次外发大小限制。可更换长上下文模型或拆分文件。"
    elif safe_code == "KNOWLEDGE_BASE_PDF_OCR_INCOMPLETE" and ocr_pages:
        pages = "、".join(map(str, ocr_pages))
        source = f"《{document_name}》" if document_name else "候选文件"
        message = f"{source} 第 {pages} 页的 OCR 未完成，无法构建完整索引。"
    elif safe_code in {
        "KNOWLEDGE_BASE_PDF_OCR_INCOMPLETE",
        "KNOWLEDGE_BASE_CANDIDATE_DOCUMENT_PARSE_FAILED",
    }:
        source = f"《{document_name}》" if document_name else "候选文件"
        action = (
            "文字识别未完成" if safe_code == "KNOWLEDGE_BASE_PDF_OCR_INCOMPLETE" else "索引构建失败"
        )
        message = f"{source}{action}，请核对文件的处理状态后重试。"
    elif safe_code == "KNOWLEDGE_BASE_TEXT_DECODE_FAILED":
        message = TEXT_DECODE_FAILED_MESSAGE
    elif safe_code == "KNOWLEDGE_BASE_XLSX_TABLE_BOUNDARY_REVIEW_REQUIRED" and xlsx_boundary_review:
        message = xlsx_boundary_review.message()
    return HTTPException(
        status_code=status_code,
        detail={
            "code": safe_code,
            "message": message,
            **({"document_id": document_id} if document_id else {}),
        },
    )
