"""Admin database access management; installation never implies data permission."""

from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException, Path

from app.api.auth import require_session_capability
from app.api.knowledge_base_access import _governance_error
from app.application.bootstrap.container import Container, get_container
from app.application.access.database_access_admin_service import DatabaseAccessAdminService
from app.application.access.effective_capability_service import AuthorizationContext
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.knowledge_base.access_grants import KnowledgeBaseGovernanceError
from app.infrastructure.persistence.db import make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_knowledge_base_governance_store import (
    SqliteKnowledgeBaseGovernanceStore,
)
from app.schemas.database_access import (
    DatabaseQueryGrantResponse,
    DatabaseSourceResponse,
    UpsertDatabaseQueryGrantRequest,
)
from app.schemas.knowledge_base_access import UpdateQueryGrantStatusRequest

router = APIRouter(
    prefix="/api/admin/database-sources",
    tags=["database-access-admin"],
    dependencies=[Depends(require_flag("enterprise_resource_authorization_v1"))],
)


def get_database_access_admin_service(
    container: Container = Depends(get_container),
    settings: Settings = Depends(get_settings),
) -> DatabaseAccessAdminService:
    sources = container.database_authorization_sources
    return DatabaseAccessAdminService(
        _database_grant_store(
            settings.database_url,
            settings.canonical_organization_id,
            tuple(source.source_id for source in sources),
        ),
        sources=sources,
    )


@lru_cache
def _database_grant_store(database_url: str, organization_id: str, source_ids: tuple[str, ...]):
    return SqliteKnowledgeBaseGovernanceStore(
        make_session_factory(make_engine(database_url)),
        canonical_organization_id=organization_id,
        database_source_ids=source_ids,
    )


@router.get("", response_model=tuple[DatabaseSourceResponse, ...])
def list_database_sources(
    actor: AuthorizationContext = Depends(require_session_capability("authorization.grant.read")),
    service: DatabaseAccessAdminService = Depends(get_database_access_admin_service),
):
    return tuple(
        DatabaseSourceResponse(
            source_id=source.source_id,
            display_name=source.display_name or source.source_id,
            status=source.status,
            source_kind="query_connection"
            if source.capability_ids() == frozenset({"governed_database_lookup"})
            else "analytics_source",
            capabilities=tuple(sorted(source.capability_ids())),
        )
        for source in service.list_sources(actor=actor)
    )


@router.get("/{source_id}/grants", response_model=tuple[DatabaseQueryGrantResponse, ...])
def list_database_grants(
    source_id: str = Path(min_length=1, max_length=128),
    actor: AuthorizationContext = Depends(require_session_capability("authorization.grant.read")),
    service: DatabaseAccessAdminService = Depends(get_database_access_admin_service),
):
    return _run(
        lambda: tuple(
            DatabaseQueryGrantResponse.model_validate(grant)
            for grant in service.list_grants(actor=actor, source_id=source_id)
        )
    )


@router.post("/{source_id}/grants", response_model=DatabaseQueryGrantResponse)
def upsert_database_grant(
    payload: UpsertDatabaseQueryGrantRequest,
    source_id: str = Path(min_length=1, max_length=128),
    actor: AuthorizationContext = Depends(require_session_capability("authorization.grant.manage")),
    service: DatabaseAccessAdminService = Depends(get_database_access_admin_service),
):
    return _run(
        lambda: DatabaseQueryGrantResponse.model_validate(
            service.upsert_grant(
                actor=actor,
                source_id=source_id,
                **payload.model_dump(),
            )
        )
    )


@router.patch("/{source_id}/grants/{grant_id}", response_model=DatabaseQueryGrantResponse)
def update_database_grant(
    payload: UpdateQueryGrantStatusRequest,
    source_id: str = Path(min_length=1, max_length=128),
    grant_id: str = Path(min_length=1, max_length=64),
    actor: AuthorizationContext = Depends(require_session_capability("authorization.grant.manage")),
    service: DatabaseAccessAdminService = Depends(get_database_access_admin_service),
):
    return _run(
        lambda: DatabaseQueryGrantResponse.model_validate(
            service.set_grant_status(
                actor=actor,
                source_id=source_id,
                grant_id=grant_id,
                **payload.model_dump(),
            )
        )
    )


def _run(operation):
    try:
        return operation()
    except KnowledgeBaseGovernanceError as exc:
        raise _governance_error(exc) from None
    except PermissionError:
        raise HTTPException(status_code=403, detail="current session capability required") from None
