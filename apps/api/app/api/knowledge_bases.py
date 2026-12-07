"""Knowledge-base admin routes (P2 dispatch item 2), gated by FF_V2_TABLE_FACTS."""

from __future__ import annotations

from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.auth import (
    enforce_capability,
    get_identity_service,
    require_authenticated_or_api_key,
    require_session_capability,
)
from app.api.knowledge_base_retrieval_preview import router as retrieval_preview_router
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.bootstrap.container import Container, get_container
from app.application.access.identity_service import IdentityService
from app.application.knowledge_base.readable_knowledge_base_service import (
    ReadableKnowledgeBaseForbidden,
    ReadableKnowledgeBaseService,
    ReadableKnowledgeBaseUnavailable,
)
from app.application.access.resource_authorization_runtime_service import RuntimeAuthorizationMode
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.knowledge_base.registry import DuplicateKnowledgeBase, KnowledgeBase
from app.domain.identity.models import IdentityPrincipal
from app.infrastructure.persistence.db import make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_authorized_knowledge_base_snapshot_source import (
    SqliteAuthorizedKnowledgeBaseSnapshotSource,
)
from app.infrastructure.persistence.sqlite_resource_authorization_store import (
    SqliteResourceAuthorizationStore,
)
from app.schemas.readable_knowledge_bases import ReadableKnowledgeBaseCatalogResponse
from pydantic import BaseModel

router = APIRouter(
    prefix="/api/knowledge-bases",
    tags=["knowledge-bases"],
)
router.include_router(retrieval_preview_router)
require_readable_knowledge_base_actor = require_session_capability("knowledge.kb.read")


class CreateKbRequest(BaseModel):
    kb_id: str
    name: str


def get_readable_knowledge_base_service(
    settings: Settings = Depends(get_settings),
) -> ReadableKnowledgeBaseService:
    return _readable_knowledge_base_service(
        settings.database_url,
        settings.canonical_organization_id,
        settings.flags.resource_authorization_runtime_mode,
        settings.flags.platform_manager_all_published_kb_read,
        settings.flags.enterprise_resource_authorization_v1,
    )


@lru_cache
def _readable_knowledge_base_service(
    database_url: str,
    canonical_organization_id: str,
    authorization_mode: RuntimeAuthorizationMode,
    platform_manager_all_published: bool,
    enterprise_resource_authorization_enabled: bool = False,
) -> ReadableKnowledgeBaseService:
    engine = make_engine(database_url)
    sessions = make_session_factory(engine)
    return ReadableKnowledgeBaseService(
        resource_authorization=SqliteResourceAuthorizationStore(
            sessions,
            canonical_organization_id=canonical_organization_id,
            enterprise_resource_authorization_enabled=enterprise_resource_authorization_enabled,
        ),
        availability=SqliteAuthorizedKnowledgeBaseSnapshotSource(sessions),
        authorization_mode=authorization_mode,
        platform_manager_all_published=platform_manager_all_published,
    )


@router.get(
    "/accessible",
    response_model=ReadableKnowledgeBaseCatalogResponse,
    dependencies=[Depends(require_flag("knowledge_base_read_view"))],
)
def list_accessible_kbs(
    actor: AuthorizationContext = Depends(require_readable_knowledge_base_actor),
    service: ReadableKnowledgeBaseService = Depends(get_readable_knowledge_base_service),
) -> ReadableKnowledgeBaseCatalogResponse:
    try:
        return ReadableKnowledgeBaseCatalogResponse.from_domain(
            service.list_accessible(actor=actor)
        )
    except ReadableKnowledgeBaseForbidden:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="knowledge read/query capability required",
        ) from None
    except ReadableKnowledgeBaseUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="knowledge-base access is temporarily unavailable",
        ) from None


@router.post(
    "",
    response_model=KnowledgeBase,
    dependencies=[Depends(require_flag("table_facts"))],
)
def create_kb(
    req: CreateKbRequest,
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
    identity_service: IdentityService = Depends(get_identity_service),
) -> KnowledgeBase:
    _require_capability(identity_service, principal, "knowledge.kb.manage")
    try:
        return container.kb_registry.create(
            req.kb_id,
            req.name,
            owner_actor_id=principal.user_id,
            owner_display_name=principal.display_name or principal.username,
        )
    except DuplicateKnowledgeBase as exc:
        raise HTTPException(status_code=409, detail=f"kb already exists: {exc}") from None


@router.get(
    "",
    response_model=list[KnowledgeBase],
    dependencies=[Depends(require_flag("table_facts"))],
)
def list_kbs(
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
    identity_service: IdentityService = Depends(get_identity_service),
) -> list[KnowledgeBase]:
    knowledge_bases = container.kb_registry.list()
    authorization = _require_capability(identity_service, principal, "knowledge.kb.read")
    if authorization.has_capability("system.platform.manage"):
        return knowledge_bases
    return [
        kb
        for kb in knowledge_bases
        if kb.owner_actor_id is None or kb.owner_actor_id == principal.user_id
    ]


def _require_capability(
    identity_service: IdentityService,
    principal: IdentityPrincipal,
    capability_key: str,
) -> AuthorizationContext:
    """Apply a formal functional gate without changing KB ownership semantics."""

    return enforce_capability(identity_service.authorization.resolve(principal), capability_key)
