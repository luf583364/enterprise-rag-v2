"""Database-source grant management over the existing resource grant authority."""

from __future__ import annotations

from app.application.access.effective_capability_service import AuthorizationContext
from app.domain.agent_run.registry import SourceRegistration
from app.domain.identity.models import UserStatus
from app.domain.knowledge_base.access_grants import (
    KnowledgeBaseGovernanceValidationError,
    ResourceType,
)


class DatabaseAccessAdminService:
    def __init__(self, store, *, sources: tuple[SourceRegistration, ...]) -> None:
        self._store = store
        self._sources = {
            source.source_id: source for source in sources if source.source_type == "analytics"
        }

    def list_sources(self, *, actor: AuthorizationContext) -> tuple[SourceRegistration, ...]:
        self._require(actor, "authorization.grant.read")
        return tuple(self._sources[key] for key in sorted(self._sources))

    def list_grants(self, *, actor: AuthorizationContext, source_id: str):
        self._require(actor, "authorization.grant.read")
        self._source(source_id)
        return self._store.list_grants(source_id, resource_type=ResourceType.DATABASE_SOURCE)

    def upsert_grant(self, *, actor: AuthorizationContext, source_id: str, **values):
        self._require(actor, "authorization.grant.manage")
        self._source(source_id, require_enabled=True)
        return self._store.upsert_grant(
            source_id,
            actor_id=actor.actor_id,
            resource_type=ResourceType.DATABASE_SOURCE,
            **values,
        )

    def set_grant_status(
        self, *, actor: AuthorizationContext, source_id: str, grant_id: str, **values
    ):
        self._require(actor, "authorization.grant.manage")
        self._source(
            source_id,
            require_enabled=getattr(values.get("status"), "value", values.get("status"))
            == "ACTIVE",
        )
        return self._store.set_grant_status(
            source_id,
            grant_id,
            actor_id=actor.actor_id,
            resource_type=ResourceType.DATABASE_SOURCE,
            **values,
        )

    def _source(self, source_id: str, *, require_enabled: bool = False) -> None:
        if source_id not in self._sources:
            raise KnowledgeBaseGovernanceValidationError("database_source_not_registered")
        if require_enabled and self._sources[source_id].status != "enabled":
            raise KnowledgeBaseGovernanceValidationError("database_source_disabled")

    @staticmethod
    def _require(actor: AuthorizationContext, key: str) -> None:
        if (
            actor.credential_kind != "auth_session"
            or actor.user_status is not UserStatus.ACTIVE
            or not actor.has_capability(key)
        ):
            raise PermissionError("current session capability required")
