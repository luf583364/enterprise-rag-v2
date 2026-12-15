"""Session-only management catalog, mounted under the existing UI feature guard."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.api.auth import get_identity_service, require_authenticated, require_session_capability
from app.api.console import knowledge_base_runtime
from app.api.foreign_trade import snapshot as foreign_trade_snapshot
from app.api.knowledge_base_releases import get_knowledge_base_operations_service
from app.application.bootstrap.container import get_container
from app.application.data_services.data_service_hub_catalog import (
    CatalogSourceError,
    build_catalog,
    project_knowledge,
    project_mappings,
    project_rules,
    project_trade,
)
from app.application.access.effective_capability_service import AuthorizationContext
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.identity.models import IdentityPrincipal, UserStatus
from app.schemas.data_service_hub import HubCatalog

catalog_enabled = require_flag("ui")
catalog_actor = require_session_capability("system.platform.manage")
router = APIRouter(tags=["data-service-hub"], dependencies=[Depends(catalog_enabled)])


@router.get("/api/admin/data-services/catalog", response_model=HubCatalog)
def catalog(
    request: Request,
    response: Response,
    actor: AuthorizationContext = Depends(catalog_actor),
    principal: IdentityPrincipal = Depends(require_authenticated),
    settings: Settings = Depends(get_settings),
    identities=Depends(get_identity_service),
    container=Depends(get_container),
) -> HubCatalog:
    response.headers["Cache-Control"] = "no-store"

    def reauthorize():
        current = identities.authorization.resolve(principal)
        if (
            current.actor_id != actor.actor_id
            or current.credential_kind != "auth_session"
            or current.user_status != UserStatus.ACTIVE
            or not current.has_capability("system.platform.manage")
            or current.authorization_revision != actor.authorization_revision
            or current.capability_keys != actor.capability_keys
        ):
            raise HTTPException(
                403, "catalog_access_changed", headers={"Cache-Control": "no-store"}
            )

    def guard(flag, capability=None):
        if not getattr(settings.flags, flag):
            raise CatalogSourceError("disabled", "CATALOG_DISABLED")
        if capability and not actor.has_capability(capability):
            raise CatalogSourceError("forbidden", "CATALOG_READ_FORBIDDEN")

    def rules():
        guard("data_query_rule_access_v1", "authorization.grant.read")
        if getattr(container, "data_query_rule_service", None) is None:
            raise CatalogSourceError(reason="CATALOG_NOT_WIRED")
        return project_rules(
            container.data_query_rule_service.list_rules(actor=actor, management=True)
        )

    def knowledge():
        guard("kb_runtime_console", "system.runtime.read")
        guard("knowledge_base_release_pipeline", "knowledge.kb.manage")
        operations = get_knowledge_base_operations_service(request)
        return project_knowledge(knowledge_base_runtime(container, settings), operations, actor)

    def trade():
        guard("foreign_trade_dashboard_v1")
        # Reuse the original integrity, reauthorization and mandatory audit boundary.
        artifact = foreign_trade_snapshot(
            Response(), actor, principal, settings, identities
        ).snapshot
        return project_trade(artifact)

    def mappings(sources, metrics):
        guard("entity_registry_v1")
        if getattr(container, "entity_registry_service", None) is None:
            raise CatalogSourceError(reason="CATALOG_NOT_WIRED")
        return project_mappings(container.entity_registry_service, sources, metrics)

    result = build_catalog(
        (rules, knowledge, trade),
        mappings,
        reauthorize,
        reader_authorities=("queries", "knowledge", "foreign_trade"),
    )
    if result.resources.status == "unavailable" and result.resources.reason_code not in (
        "CATALOG_DISABLED",
        "CATALOG_READ_FORBIDDEN",
    ):
        raise HTTPException(503, "catalog_unavailable", headers={"Cache-Control": "no-store"})
    return result
