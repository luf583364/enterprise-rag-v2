"""HTTP composition for network availability and owned session creation."""

from __future__ import annotations

from typing import TYPE_CHECKING
from collections.abc import Callable

from fastapi import HTTPException, Request

from app.api.auth import get_identity_service
from app.api.model_access import get_model_access_service
from app.application.model_access.model_access_runtime import ModelAccessRuntime
from app.application.model_access.model_purpose_requirements import (
    required_model_publication_purposes,
)
from app.application.model_access.model_access_service import ModelAccessError
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.access.network_policy_service import NetworkPolicyError, NetworkPolicyService
from app.application.observability.runtime_snapshot_provider import RuntimeSnapshotUnavailable
from app.core.config import Settings
from app.core.app_config import get_app_config
from app.domain.identity.models import IdentityPrincipal
from app.domain.query_routing.query_envelope import RuntimeSnapshot
from app.domain.network_policy.contracts import EgressCallV1
from app.domain.query_routing.scope_registry_provider import ScopeRegistryContext
from app.infrastructure.persistence.sqlite_network_policy_store import SQLiteNetworkPolicyStore

if TYPE_CHECKING:
    from app.application.bootstrap.container import Container


def network_runtime(
    container: Container, principal: IdentityPrincipal | None, actor: AuthorizationContext
) -> RuntimeSnapshot:
    if principal is None or principal.credential_kind != "auth_session":
        raise HTTPException(401, detail={"code": "network_permission_denied"})
    try:
        return container.runtime_snapshot_provider.freeze(
            ScopeRegistryContext(
                actor_id=actor.actor_id,
                role=principal.role.value,
                workspace_preference="auto",
                authorization_revision=actor.authorization_revision,
                auth_session_id=principal.session_id,
                identity_version="identity.v1",
                primary_department_id=principal.primary_department_id,
            )
        )
    except RuntimeSnapshotUnavailable:
        raise HTTPException(503, detail={"code": "network_policy_unavailable"}) from None


def network_control_service(
    request: Request,
    settings: Settings,
    container: Container,
    *,
    original_purpose_authorized: Callable[[EgressCallV1, AuthorizationContext], bool] | None = None,
) -> NetworkPolicyService:
    """Read/create operations confer no authority to send model input."""
    if getattr(container, "state_sessions", None) is None:
        raise NetworkPolicyError("network_policy_unavailable", 503)
    admin = get_model_access_service(request, settings, container)
    identity = get_identity_service(settings)
    # Configuration is a process snapshot; do not reparse .env for each model call.
    attachment_rules = (
        settings.attachment_model_preauth_rules
        if settings.flags.attachment_model_preauth_v1
        else ()
    )

    def current_actor(actor_id: str) -> AuthorizationContext:
        try:
            return admin.current_actor(actor_id)
        except ModelAccessError:
            raise NetworkPolicyError("network_permission_denied") from None

    return NetworkPolicyService(
        SQLiteNetworkPolicyStore(container.state_sessions),
        ModelAccessRuntime(admin.store, admin.scope, tuple(admin.destinations.values())),
        current_actor=current_actor,
        current_auth_session=identity.store.get_session,
        source_authorizations=lambda call: (),
        original_purpose_authorized=original_purpose_authorized or (lambda call, actor: False),
        network_modes_enabled=lambda: settings.flags.network_modes_v1,
        model_access_enabled=lambda: settings.flags.model_access_v1,
        web_search_enabled=lambda: settings.flags.web_search_v1,
        conversation_model_selection_enabled=lambda: settings.flags.conversation_model_selection,
        attachment_preauthorizations=lambda: attachment_rules,
        required_purposes=required_model_publication_purposes(settings, get_app_config()),
    )
