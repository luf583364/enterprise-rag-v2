"""Shadow-only administration APIs for Resource Authorization V2."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path as FileSystemPath

from fastapi import APIRouter, Depends, HTTPException, Path, status

from app.api.auth import require_session_capability
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.bootstrap.container import get_container
from app.application.access.resource_authorization_service import (
    ResourceAuthorizationForbidden,
    ResourceAuthorizationService,
)
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_resource_authorization_store import (
    SqliteResourceAuthorizationStore,
)
from app.schemas.knowledge_base_access import (
    ResourceAuthorizationPreviewRequest,
    ResourceAuthorizationPreviewResponse,
)
from app.schemas.resource_authorization import (
    ResourceAuthorizationComparisonResponse,
    ResourceAuthorizationResultResponse,
)

router = APIRouter(
    prefix="/api/admin/resource-authorization",
    tags=["resource-authorization-v2"],
    dependencies=[Depends(require_flag("resource_authorization_v2"))],
)


def get_resource_authorization_service(
    settings: Settings = Depends(get_settings),
) -> ResourceAuthorizationService:
    return _resource_authorization_service(
        settings.database_url,
        settings.canonical_organization_id,
        settings.flags.enterprise_resource_authorization_v1,
        tuple(
            source.source_id
            for source in get_container().database_authorization_sources
            if source.status == "enabled"
        )
        if settings.flags.enterprise_resource_authorization_v1
        else (),
    )


@lru_cache
def _resource_authorization_service(
    database_url: str,
    canonical_organization_id: str,
    enterprise_resource_authorization_enabled: bool = False,
    database_source_ids: tuple[str, ...] = (),
) -> ResourceAuthorizationService:
    if database_url.startswith("sqlite:///"):
        path = FileSystemPath(database_url[len("sqlite:///") :])
        if str(path) != ":memory:":
            path.parent.mkdir(parents=True, exist_ok=True)
    engine = make_engine(database_url)
    init_db(engine)
    return ResourceAuthorizationService(
        SqliteResourceAuthorizationStore(
            make_session_factory(engine),
            canonical_organization_id=canonical_organization_id,
            enterprise_resource_authorization_enabled=enterprise_resource_authorization_enabled,
            database_source_ids=database_source_ids,
        )
    )


@router.get(
    "/users/{user_id}",
    response_model=ResourceAuthorizationResultResponse,
)
def get_resource_authorization(
    user_id: str = Path(min_length=1, max_length=64),
    actor: AuthorizationContext = Depends(require_session_capability("authorization.grant.read")),
    service: ResourceAuthorizationService = Depends(get_resource_authorization_service),
) -> ResourceAuthorizationResultResponse:
    try:
        return ResourceAuthorizationResultResponse.from_domain(
            service.resolve_for_user(actor=actor, user_id=user_id)
        )
    except ResourceAuthorizationForbidden:
        raise _forbidden() from None


@router.get(
    "/users/{user_id}/comparison",
    response_model=ResourceAuthorizationComparisonResponse,
)
def compare_resource_authorization(
    user_id: str = Path(min_length=1, max_length=64),
    actor: AuthorizationContext = Depends(require_session_capability("authorization.grant.read")),
    service: ResourceAuthorizationService = Depends(get_resource_authorization_service),
) -> ResourceAuthorizationComparisonResponse:
    try:
        return ResourceAuthorizationComparisonResponse.from_domain(
            service.compare_for_user(actor=actor, user_id=user_id)
        )
    except ResourceAuthorizationForbidden:
        raise _forbidden() from None


@router.post("/preview", response_model=ResourceAuthorizationPreviewResponse)
def preview_resource_grant(
    payload: ResourceAuthorizationPreviewRequest,
    actor: AuthorizationContext = Depends(require_session_capability("authorization.grant.manage")),
    service: ResourceAuthorizationService = Depends(get_resource_authorization_service),
) -> ResourceAuthorizationPreviewResponse:
    try:
        preview = service.preview(actor=actor, **payload.model_dump())
        return ResourceAuthorizationPreviewResponse(
            subject_type=preview.subject_type,
            subject_id=preview.subject_id,
            knowledge_base_id=preview.knowledge_base_id,
            current_v2_authorized=preview.current_v2_authorized,
            proposed_v2_authorized=preview.proposed_v2_authorized,
            affected_users=preview.affected_users,
            authorization_revision=preview.authorization_revision,
            evaluated_at=preview.evaluated_at,
        )
    except ResourceAuthorizationForbidden:
        raise _forbidden() from None
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from None


def _forbidden() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN, detail="session capability required"
    )
