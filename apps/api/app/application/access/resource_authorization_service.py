"""Capability-gated application boundary for shadow Resource Authorization V2."""

from __future__ import annotations

from datetime import datetime

from app.application.access.effective_capability_service import AuthorizationContext
from app.domain.identity.ports import ResourceAuthorizationStorePort
from app.domain.identity.resource_authorization import (
    ResourceAuthorizationComparison,
    ResourceAuthorizationPreview,
    ResourceAuthorizationResult,
)


class ResourceAuthorizationForbidden(PermissionError):
    pass


class ResourceAuthorizationService:
    def __init__(self, store: ResourceAuthorizationStorePort) -> None:
        self._store = store

    def resolve_for_user(
        self,
        *,
        actor: AuthorizationContext,
        user_id: str,
    ) -> ResourceAuthorizationResult:
        self._require(actor, "authorization.grant.read")
        return self._store.resolve(actor_id=user_id)

    def compare_for_user(
        self,
        *,
        actor: AuthorizationContext,
        user_id: str,
    ) -> ResourceAuthorizationComparison:
        self._require(actor, "authorization.grant.read")
        return self._store.compare_v1_and_v2(actor_id=user_id)

    def preview(
        self,
        *,
        actor: AuthorizationContext,
        subject_type: str,
        subject_id: str,
        knowledge_base_id: str,
        valid_from: datetime | None,
        valid_until: datetime | None,
    ) -> ResourceAuthorizationPreview:
        self._require(actor, "authorization.grant.manage")
        return self._store.preview_grant(
            subject_type=subject_type,
            subject_id=subject_id,
            knowledge_base_id=knowledge_base_id,
            valid_from=valid_from,
            valid_until=valid_until,
        )

    @staticmethod
    def _require(actor: AuthorizationContext, capability: str) -> None:
        if actor.credential_kind != "auth_session" or not actor.has_capability(capability):
            raise ResourceAuthorizationForbidden("session Capability required")
