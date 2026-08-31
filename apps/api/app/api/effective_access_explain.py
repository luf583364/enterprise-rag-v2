"""Administrator-only Effective Access Explain endpoint."""

from __future__ import annotations

from datetime import UTC, datetime
from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.auth import require_session_capability
from app.application.effective_access_explain_service import (
    EffectiveAccessExplainForbidden,
    EffectiveAccessExplainService,
    EffectiveAccessExplainUnsupported,
)
from app.application.effective_capability_service import AuthorizationContext
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.infrastructure.persistence.db import make_engine, make_session_factory
from app.infrastructure.persistence.department_membership_store import DepartmentMembershipStore
from app.infrastructure.persistence.identity_store import IdentityStore
from app.infrastructure.persistence.sqlite_authorized_knowledge_base_snapshot_source import (
    SqliteAuthorizedKnowledgeBaseSnapshotSource,
)
from app.infrastructure.persistence.sqlite_knowledge_base_governance_store import (
    SqliteKnowledgeBaseGovernanceStore,
)
from app.infrastructure.persistence.sqlite_resource_authorization_store import (
    SqliteResourceAuthorizationStore,
)
from app.schemas.effective_access_explain import (
    EffectiveAccessExplainRequest,
    EffectiveAccessExplainResponse,
)


router = APIRouter(
    prefix="/api/admin/authorization",
    tags=["effective-access-explain"],
    dependencies=[Depends(require_flag("resource_authorization_v2"))],
)


def get_effective_access_explain_service(
    settings: Settings = Depends(get_settings),
) -> EffectiveAccessExplainService:
    return _effective_access_explain_service(
        settings.database_url,
        settings.canonical_organization_id,
        settings.flags.resource_authorization_runtime_mode,
    )


@lru_cache
def _effective_access_explain_service(
    database_url: str,
    canonical_organization_id: str,
    runtime_mode: str,
) -> EffectiveAccessExplainService:
    engine = make_engine(database_url)
    sessions = make_session_factory(engine)
    return EffectiveAccessExplainService(
        runtime_mode=runtime_mode,
        identities=IdentityStore(sessions),
        memberships=DepartmentMembershipStore(sessions),
        resource_authorization=SqliteResourceAuthorizationStore(
            sessions,
            canonical_organization_id=canonical_organization_id,
        ),
        governance=SqliteKnowledgeBaseGovernanceStore(
            sessions,
            canonical_organization_id=canonical_organization_id,
        ),
        availability=SqliteAuthorizedKnowledgeBaseSnapshotSource(sessions),
        clock=lambda: datetime.now(UTC),
    )


@router.post("/explain", response_model=EffectiveAccessExplainResponse)
def explain_effective_access(
    payload: EffectiveAccessExplainRequest,
    actor: AuthorizationContext = Depends(require_session_capability("authorization.grant.read")),
    service: EffectiveAccessExplainService = Depends(get_effective_access_explain_service),
) -> EffectiveAccessExplainResponse:
    try:
        return EffectiveAccessExplainResponse.from_domain(
            service.explain(actor=actor, **payload.model_dump())
        )
    except EffectiveAccessExplainForbidden:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="session capability required"
        ) from None
    except EffectiveAccessExplainUnsupported as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from None
