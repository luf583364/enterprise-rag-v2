"""Current-session admin API for knowledge-base governance and QUERY grants."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path as FileSystemPath

from fastapi import APIRouter, Depends, HTTPException, Path, status

from app.api.auth import require_session_capability
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.access.knowledge_base_access_admin_service import (
    KnowledgeBaseAccessAdministrationForbidden,
    KnowledgeBaseAccessAdminService,
)
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.knowledge_base.access_grants import (
    KnowledgeBaseGovernanceError,
    KnowledgeBaseGovernanceRevisionConflictError,
    KnowledgeBaseGovernanceValidationError,
    KnowledgeBaseGrantNotFoundError,
    KnowledgeBaseGrantRevisionConflictError,
    KnowledgeBaseGrantSubjectError,
    KnowledgeBaseNotFoundError,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_knowledge_base_governance_store import (
    SqliteKnowledgeBaseGovernanceStore,
)
from app.schemas.knowledge_base_access import (
    KnowledgeBaseAccessControlResponse,
    KnowledgeBaseGovernanceResponse,
    QueryGrantResponse,
    UpdateKnowledgeBaseGovernanceRequest,
    UpdateQueryGrantStatusRequest,
    UpsertQueryGrantRequest,
    UpsertUserQueryGrantRequest,
)

router = APIRouter(prefix="/api/admin/knowledge-bases", tags=["knowledge-base-access-admin"])


def get_knowledge_base_access_admin_service(
    settings: Settings = Depends(get_settings),
) -> KnowledgeBaseAccessAdminService:
    return _knowledge_base_access_admin_service(
        settings.database_url,
        settings.canonical_organization_id,
    )


@lru_cache
def _knowledge_base_access_admin_service(
    database_url: str,
    canonical_organization_id: str,
) -> KnowledgeBaseAccessAdminService:
    if database_url.startswith("sqlite:///"):
        path = FileSystemPath(database_url[len("sqlite:///") :])
        if str(path) != ":memory:":
            path.parent.mkdir(parents=True, exist_ok=True)
    engine = make_engine(database_url)
    init_db(engine)
    store = SqliteKnowledgeBaseGovernanceStore(
        make_session_factory(engine),
        canonical_organization_id=canonical_organization_id,
    )
    return KnowledgeBaseAccessAdminService(
        store,
        canonical_organization_id=canonical_organization_id,
    )


@router.get(
    "/{kb_id}/access-control",
    response_model=KnowledgeBaseAccessControlResponse,
)
def get_access_control(
    kb_id: str = Path(min_length=1, max_length=64),
    actor: AuthorizationContext = Depends(require_session_capability("authorization.grant.read")),
    service: KnowledgeBaseAccessAdminService = Depends(get_knowledge_base_access_admin_service),
) -> KnowledgeBaseAccessControlResponse:
    try:
        return KnowledgeBaseAccessControlResponse.from_domain(
            service.get_access_control(actor=actor, kb_id=kb_id)
        )
    except KnowledgeBaseAccessAdministrationForbidden:
        raise _admin_required() from None
    except KnowledgeBaseGovernanceError as exc:
        raise _governance_error(exc) from None


@router.put(
    "/{kb_id}/governance",
    response_model=KnowledgeBaseGovernanceResponse,
)
def update_governance(
    payload: UpdateKnowledgeBaseGovernanceRequest,
    kb_id: str = Path(min_length=1, max_length=64),
    actor: AuthorizationContext = Depends(require_session_capability("knowledge.kb.manage")),
    service: KnowledgeBaseAccessAdminService = Depends(get_knowledge_base_access_admin_service),
) -> KnowledgeBaseGovernanceResponse:
    try:
        return KnowledgeBaseGovernanceResponse.from_domain(
            service.update_governance(
                actor=actor,
                kb_id=kb_id,
                **payload.model_dump(),
            )
        )
    except KnowledgeBaseAccessAdministrationForbidden:
        raise _admin_required() from None
    except KnowledgeBaseGovernanceError as exc:
        raise _governance_error(exc) from None


@router.put(
    "/{kb_id}/query-grants/departments/{department_id}",
    response_model=QueryGrantResponse,
)
def upsert_department_query_grant(
    payload: UpsertQueryGrantRequest,
    kb_id: str = Path(min_length=1, max_length=64),
    department_id: str = Path(min_length=1, max_length=64),
    actor: AuthorizationContext = Depends(require_session_capability("authorization.grant.manage")),
    service: KnowledgeBaseAccessAdminService = Depends(get_knowledge_base_access_admin_service),
) -> QueryGrantResponse:
    try:
        return QueryGrantResponse.from_domain(
            service.upsert_department_query_grant(
                actor=actor,
                kb_id=kb_id,
                department_id=department_id,
                status=payload.status,
            )
        )
    except KnowledgeBaseAccessAdministrationForbidden:
        raise _admin_required() from None
    except KnowledgeBaseGovernanceError as exc:
        raise _governance_error(exc) from None


@router.put(
    "/{kb_id}/query-grants/organization",
    response_model=QueryGrantResponse,
)
def upsert_organization_query_grant(
    payload: UpsertQueryGrantRequest,
    kb_id: str = Path(min_length=1, max_length=64),
    actor: AuthorizationContext = Depends(require_session_capability("authorization.grant.manage")),
    service: KnowledgeBaseAccessAdminService = Depends(get_knowledge_base_access_admin_service),
) -> QueryGrantResponse:
    try:
        return QueryGrantResponse.from_domain(
            service.upsert_organization_query_grant(
                actor=actor,
                kb_id=kb_id,
                status=payload.status,
            )
        )
    except KnowledgeBaseAccessAdministrationForbidden:
        raise _admin_required() from None
    except KnowledgeBaseGovernanceError as exc:
        raise _governance_error(exc) from None


@router.post(
    "/{kb_id}/query-grants/users/{user_id}",
    response_model=QueryGrantResponse,
    dependencies=[Depends(require_flag("resource_authorization_v2"))],
)
def upsert_user_query_grant(
    payload: UpsertUserQueryGrantRequest,
    kb_id: str = Path(min_length=1, max_length=64),
    user_id: str = Path(min_length=1, max_length=64),
    actor: AuthorizationContext = Depends(require_session_capability("authorization.grant.manage")),
    service: KnowledgeBaseAccessAdminService = Depends(get_knowledge_base_access_admin_service),
) -> QueryGrantResponse:
    try:
        return QueryGrantResponse.from_domain(
            service.upsert_user_query_grant(
                actor=actor,
                kb_id=kb_id,
                user_id=user_id,
                **payload.model_dump(),
            )
        )
    except KnowledgeBaseAccessAdministrationForbidden:
        raise _admin_required() from None
    except KnowledgeBaseGovernanceError as exc:
        raise _governance_error(exc) from None


@router.patch(
    "/{kb_id}/query-grants/{grant_id}",
    response_model=QueryGrantResponse,
)
def update_query_grant_status(
    payload: UpdateQueryGrantStatusRequest,
    kb_id: str = Path(min_length=1, max_length=64),
    grant_id: str = Path(min_length=1, max_length=64),
    actor: AuthorizationContext = Depends(require_session_capability("authorization.grant.manage")),
    service: KnowledgeBaseAccessAdminService = Depends(get_knowledge_base_access_admin_service),
) -> QueryGrantResponse:
    try:
        return QueryGrantResponse.from_domain(
            service.set_query_grant_status(
                actor=actor,
                kb_id=kb_id,
                grant_id=grant_id,
                **payload.model_dump(),
            )
        )
    except KnowledgeBaseAccessAdministrationForbidden:
        raise _admin_required() from None
    except KnowledgeBaseGovernanceError as exc:
        raise _governance_error(exc) from None


def _admin_required() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="session administrator required",
    )


def _governance_error(exc: KnowledgeBaseGovernanceError) -> HTTPException:
    detail = getattr(exc, "code", "invalid_knowledge_base_governance_request")
    if isinstance(exc, (KnowledgeBaseNotFoundError, KnowledgeBaseGrantNotFoundError)):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=detail)
    if isinstance(
        exc,
        (
            KnowledgeBaseGovernanceRevisionConflictError,
            KnowledgeBaseGrantRevisionConflictError,
        ),
    ):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)
    if isinstance(
        exc,
        (KnowledgeBaseGovernanceValidationError, KnowledgeBaseGrantSubjectError),
    ):
        return HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=detail,
        )
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail="invalid_knowledge_base_governance_request",
    )
