"""Authenticated, KB-scoped operations API for ChangeJobs and Releases."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, Literal, TypeVar

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.api.auth import require_authenticated_or_api_key
from app.application.knowledge_base_operations_service import (
    CreateKnowledgeBaseProfileDraftRequest,
    KnowledgeBaseCandidateIndexBuildOperationRequest,
    KnowledgeBaseFirstReleaseProfile,
    KnowledgeBaseDocumentCatalog,
    KnowledgeBaseLegacyImportPreview,
    KnowledgeBaseLegacyImportResult,
    KnowledgeBaseProfileIndexBuildOperationRequest,
    KnowledgeBaseProfileVersionPublishRequest,
    KnowledgeBasePublishOperationRequest,
    KnowledgeBasePublishReadiness,
    KnowledgeBasePublishResult,
    KnowledgeBaseReleaseBuildOperationRequest,
    KnowledgeBaseOperationsService,
    KnowledgeBaseReleaseValidationResult,
)
from app.application.index_rebuild_service import KnowledgeBaseCandidateIndexBuildResult
from app.domain.identity.models import IdentityPrincipal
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


@router.get("/jobs", response_model=list[KnowledgeBaseChangeJobResponse])
def list_change_jobs(
    service: OperationsService,
    principal: Principal,
    kb_id: str | None = Query(default=None, min_length=1, max_length=64),
    job_status: Literal["queued", "running", "succeeded", "failed", "cancelled"] | None = Query(
        default=None, alias="status"
    ),
    limit: int = Query(default=100, ge=1, le=100),
) -> tuple[KnowledgeBaseChangeJobResponse, ...]:
    jobs = _invoke(
        lambda: service.list_change_jobs(
            actor_id=principal.user_id,
            role=principal.role,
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
) -> KnowledgeBaseChangeJobResponse:
    job = _invoke(
        lambda: service.get_change_job(
            kb_id,
            change_job_id,
            actor_id=principal.user_id,
            role=principal.role,
        )
    )
    return KnowledgeBaseChangeJobResponse.from_domain(job)


@router.post("/jobs/claim", response_model=list[KnowledgeBaseChangeJobLeaseResponse])
def claim_change_jobs(
    request: ClaimChangeJobsRequest,
    service: OperationsService,
    principal: Principal,
) -> tuple[KnowledgeBaseChangeJobLeaseResponse, ...]:
    leases = _invoke(
        lambda: service.claim_change_jobs(
            kb_id=request.kb_id,
            worker_id=request.worker_id,
            limit=request.limit,
            actor_id=principal.user_id,
            role=principal.role,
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
) -> KnowledgeBaseChangeJobResponse:
    job = _invoke(
        lambda: service.retry_change_job(
            kb_id,
            change_job_id,
            worker_id=request.worker_id,
            lease_id=request.lease_id,
            fencing_token=request.fencing_token,
            actor_id=principal.user_id,
            role=principal.role,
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
) -> KnowledgeBaseChangeJobResponse:
    job = _invoke(
        lambda: service.cancel_change_job(
            kb_id,
            change_job_id,
            actor_id=principal.user_id,
            role=principal.role,
        )
    )
    return KnowledgeBaseChangeJobResponse.from_domain(job)


@router.post("/jobs/recover", response_model=list[KnowledgeBaseChangeJobResponse])
def recover_change_jobs(
    request: RecoverChangeJobsRequest,
    service: OperationsService,
    principal: Principal,
) -> tuple[KnowledgeBaseChangeJobResponse, ...]:
    jobs = _invoke(
        lambda: service.recover_expired_change_jobs(
            kb_id=request.kb_id,
            limit=request.limit,
            actor_id=principal.user_id,
            role=principal.role,
        )
    )
    return tuple(KnowledgeBaseChangeJobResponse.from_domain(job) for job in jobs)


@router.get("/kb/{kb_id}/releases", response_model=list[KnowledgeBaseRelease])
def list_releases(
    kb_id: str,
    service: OperationsService,
    principal: Principal,
    limit: int = Query(default=100, ge=1, le=100),
) -> tuple[KnowledgeBaseRelease, ...]:
    return _invoke(
        lambda: service.list_releases(
            kb_id,
            actor_id=principal.user_id,
            role=principal.role,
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
    limit: int = Query(default=100, ge=1, le=100),
) -> tuple[KnowledgeBaseActivationEvent, ...]:
    return _invoke(
        lambda: service.list_activation_events(
            kb_id,
            actor_id=principal.user_id,
            role=principal.role,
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
) -> KnowledgeBasePublishReadiness:
    return _invoke(
        lambda: service.get_publish_readiness(
            kb_id,
            actor_id=principal.user_id,
            role=principal.role,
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
) -> KnowledgeBaseDocumentCatalog:
    return _invoke(
        lambda: service.get_document_catalog(
            kb_id,
            actor_id=principal.user_id,
            role=principal.role,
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
) -> KnowledgeBaseLegacyImportPreview:
    return _invoke(
        lambda: service.get_legacy_import_preview(
            kb_id,
            actor_id=principal.user_id,
            role=principal.role,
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
) -> KnowledgeBaseLegacyImportResult:
    return _invoke(
        lambda: service.import_legacy_files(
            kb_id,
            expected_plan_hash=request.expected_plan_hash,
            actor_id=principal.user_id,
            role=principal.role,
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
) -> KnowledgeBasePublishResult:
    profile = request.first_release_profile
    return _invoke(
        lambda: service.publish_pending_content(
            KnowledgeBasePublishOperationRequest(
                kb_id=kb_id,
                expected_active_release_id=request.expected_active_release_id,
                expected_row_version=request.expected_row_version,
                reason=request.reason,
                first_release_profile=(
                    KnowledgeBaseFirstReleaseProfile(**profile.model_dump())
                    if profile is not None
                    else None
                ),
            ),
            actor_id=principal.user_id,
            role=principal.role,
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
) -> KnowledgeBaseProfileDraftResponse:
    draft = _invoke(
        lambda: service.create_profile_draft(
            CreateKnowledgeBaseProfileDraftRequest(kb_id=kb_id, **request.model_dump()),
            actor_id=principal.user_id,
            role=principal.role,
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
            role=principal.role,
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
) -> KnowledgeBaseCandidateIndexBuildResult:
    return _invoke(
        lambda: service.build_candidate_indexes(
            KnowledgeBaseCandidateIndexBuildOperationRequest(
                kb_id=kb_id,
                **request.model_dump(),
            ),
            actor_id=principal.user_id,
            role=principal.role,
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
) -> KnowledgeBaseRelease:
    return _invoke(
        lambda: service.build_release_candidate(
            KnowledgeBaseReleaseBuildOperationRequest(kb_id=kb_id, **request.model_dump()),
            actor_id=principal.user_id,
            role=principal.role,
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
) -> KnowledgeBaseReleaseValidationResult:
    return _invoke(
        lambda: service.validate_release(
            kb_id,
            release_id,
            actor_id=principal.user_id,
            role=principal.role,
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
) -> KnowledgeBaseProfileIndexVersion:
    return _invoke(
        lambda: service.build_profile_index(
            request,
            actor_id=principal.user_id,
            role=principal.role,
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
) -> KnowledgeBaseActivationEvent:
    return _switch("activate", kb_id, request, service, principal)


@router.post("/kb/{kb_id}/rollback", response_model=KnowledgeBaseActivationEvent)
def rollback_release(
    kb_id: str,
    request: ReleaseSwitchRequest,
    service: OperationsService,
    principal: Principal,
) -> KnowledgeBaseActivationEvent:
    return _switch("rollback", kb_id, request, service, principal)


def _switch(
    action: Literal["activate", "rollback"],
    kb_id: str,
    request: ReleaseSwitchRequest,
    service: KnowledgeBaseOperationsService,
    principal: IdentityPrincipal,
) -> KnowledgeBaseActivationEvent:
    return _invoke(
        lambda: service.switch_release(
            action=action,
            kb_id=kb_id,
            release_id=request.release_id,
            expected_active_release_id=request.expected_active_release_id,
            expected_row_version=request.expected_row_version,
            actor_id=principal.user_id,
            role=principal.role,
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
        raise _operation_http_error(exc.code) from None
    except HTTPException:
        raise
    except Exception:
        raise _operation_http_error("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from None


def _auth_session_id(principal: IdentityPrincipal) -> str | None:
    return principal.session_id if principal.credential_kind == "auth_session" else None


def _operation_http_error(code: str) -> HTTPException:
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
        "KNOWLEDGE_BASE_RELEASE_VALIDATION_FAILED": 409,
        "KNOWLEDGE_BASE_PROFILE_REQUIRED": 409,
        "KNOWLEDGE_BASE_NOTHING_TO_PUBLISH": 409,
        "KNOWLEDGE_BASE_LEGACY_IMPORT_CONFLICT": 409,
        "KNOWLEDGE_BASE_PROFILE_WORKFLOW_UNAVAILABLE": 503,
        "KNOWLEDGE_BASE_CANDIDATE_INDEX_BUILDER_UNAVAILABLE": 503,
        "KNOWLEDGE_BASE_RELEASE_BUILDER_UNAVAILABLE": 503,
        "KNOWLEDGE_BASE_OPERATION_UNAVAILABLE": 503,
    }.get(safe_code, 503)
    return HTTPException(
        status_code=status_code,
        detail={
            "code": safe_code,
            "message": "knowledge base operation rejected",
        },
    )
