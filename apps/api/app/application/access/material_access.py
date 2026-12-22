"""Recheck the server identity, active session, source grant and pinned runtime at every boundary."""

from datetime import UTC, datetime
from typing import Callable

from app.domain.agent_run.material_lookup import MaterialConnection, MaterialFailure
from app.domain.authorization.capabilities import KNOWLEDGE_QUERY_CAPABILITY
from app.domain.identity.models import UserStatus
from app.domain.query_routing.query_envelope import QueryEnvelope
from app.domain.query_routing.scope_registry_provider import ScopeRegistryContext


class CurrentMaterialAccess:
    def __init__(
        self,
        identities,
        capabilities,
        registry,
        snapshots,
        connect: Callable[[QueryEnvelope], MaterialConnection],
    ):
        self.identities = identities
        self.capabilities = capabilities
        self.registry = registry
        self.snapshots = snapshots
        self.connect = connect

    def bind(self, envelope: QueryEnvelope) -> MaterialConnection:
        actor = envelope.actor_context
        session = self.identities.get_session(actor.auth_session_id)
        current = self.capabilities.resolve_actor(actor.actor_id)
        department = self.identities.get_primary_department(actor.actor_id)
        if (
            actor.identity_version != "identity.v1"
            or not session
            or session.user_id != actor.actor_id
            or session.session_id != actor.auth_session_id
            or session.revoked_at is not None
            or session.expires_at <= datetime.now(UTC)
            or current.actor_id != actor.actor_id
            or current.user_status is not UserStatus.ACTIVE
            or current.authorization_revision != actor.authorization_revision
            or KNOWLEDGE_QUERY_CAPABILITY not in current.capability_keys
            or getattr(department, "department_id", None) != actor.primary_department_id
        ):
            raise MaterialFailure("DENIED", "authorization")
        context = ScopeRegistryContext(
            actor_id=actor.actor_id,
            role=actor.role,
            workspace_preference=envelope.workspace_preference,
            authorization_revision=actor.authorization_revision,
            auth_session_id=actor.auth_session_id,
            identity_version=actor.identity_version,
            primary_department_id=actor.primary_department_id,
        )
        if self.snapshots.freeze(context) != envelope.runtime_snapshot:
            raise MaterialFailure("CHANGED", "authorization")
        connection = self.connect(envelope)
        if not any(
            source.status == "enabled"
            and source.source_type == "knowledge"
            and connection.scope.resource_id in source.knowledge_base_ids
            and "knowledge_text_search" in source.capability_ids()
            for source in self.registry.snapshot(context).sources
        ):
            raise MaterialFailure("DENIED", "authorization")
        return connection
