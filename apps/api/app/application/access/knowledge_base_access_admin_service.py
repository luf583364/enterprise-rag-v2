"""Current-session administration of knowledge-base governance and QUERY grants."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.application.access.effective_capability_service import AuthorizationContext
from app.domain.knowledge_base.access_grants import (
    GrantStatus,
    GrantSubjectType,
    KnowledgeBaseAccessGrant,
)
from app.domain.knowledge_base.ports import KnowledgeBaseGovernanceStore
from app.domain.knowledge_base.registry import (
    KnowledgeBase,
    KnowledgeBaseClassificationStatus,
)


class KnowledgeBaseAccessAdministrationForbidden(PermissionError):
    """The caller is not a current browser-session administrator."""


@dataclass(frozen=True, slots=True)
class KnowledgeBaseAccessControl:
    knowledge_base: KnowledgeBase
    grants: tuple[KnowledgeBaseAccessGrant, ...]


class KnowledgeBaseAccessAdminService:
    """Application boundary for Batch 2 administrative governance only.

    This service deliberately does not derive runtime scope, mutate releases,
    or infer grants from ownership. The canonical organization subject is
    injected by trusted server configuration and never accepted from a client.
    """

    def __init__(
        self,
        store: KnowledgeBaseGovernanceStore,
        *,
        canonical_organization_id: str,
    ) -> None:
        normalized_organization_id = canonical_organization_id.strip()
        if not normalized_organization_id:
            raise ValueError("canonical organization id is required")
        self.store = store
        self.canonical_organization_id = normalized_organization_id

    def get_access_control(
        self,
        *,
        actor: AuthorizationContext,
        kb_id: str,
    ) -> KnowledgeBaseAccessControl:
        self._require_session_capability(actor, "authorization.grant.read")
        knowledge_base = self._require_knowledge_base(kb_id)
        return KnowledgeBaseAccessControl(
            knowledge_base=knowledge_base,
            grants=self.store.list_grants(kb_id),
        )

    def update_governance(
        self,
        *,
        actor: AuthorizationContext,
        kb_id: str,
        owner_department_id: str | None,
        classification_status: KnowledgeBaseClassificationStatus,
        expected_revision: int,
    ) -> KnowledgeBase:
        self._require_session_capability(actor, "knowledge.kb.manage")
        return self.store.update_governance(
            kb_id,
            owner_department_id=owner_department_id,
            classification_status=classification_status,
            expected_revision=expected_revision,
            actor_id=actor.actor_id,
        )

    def upsert_department_query_grant(
        self,
        *,
        actor: AuthorizationContext,
        kb_id: str,
        department_id: str,
        status: GrantStatus,
        valid_from: datetime | None = None,
        valid_until: datetime | None = None,
        grant_reason: str | None = None,
    ) -> KnowledgeBaseAccessGrant:
        self._require_session_capability(actor, "authorization.grant.manage")
        return self.store.upsert_grant(
            kb_id,
            subject_type=GrantSubjectType.DEPARTMENT,
            subject_id=department_id,
            status=status,
            actor_id=actor.actor_id,
            **_grant_metadata(valid_from, valid_until, grant_reason),
        )

    def upsert_organization_query_grant(
        self,
        *,
        actor: AuthorizationContext,
        kb_id: str,
        status: GrantStatus,
        valid_from: datetime | None = None,
        valid_until: datetime | None = None,
        grant_reason: str | None = None,
    ) -> KnowledgeBaseAccessGrant:
        self._require_session_capability(actor, "authorization.grant.manage")
        return self.store.upsert_grant(
            kb_id,
            subject_type=GrantSubjectType.ORGANIZATION,
            subject_id=self.canonical_organization_id,
            status=status,
            actor_id=actor.actor_id,
            **_grant_metadata(valid_from, valid_until, grant_reason),
        )

    def upsert_user_query_grant(
        self,
        *,
        actor: AuthorizationContext,
        kb_id: str,
        user_id: str,
        valid_from: datetime | None,
        valid_until: datetime,
        grant_reason: str,
    ) -> KnowledgeBaseAccessGrant:
        """Create/update a bounded exception; USER is never the default path."""

        self._require_session_capability(actor, "authorization.grant.manage")
        return self.store.upsert_grant(
            kb_id,
            subject_type=GrantSubjectType.USER,
            subject_id=user_id,
            status=GrantStatus.ACTIVE,
            actor_id=actor.actor_id,
            valid_from=valid_from,
            valid_until=valid_until,
            grant_reason=grant_reason,
        )

    def set_query_grant_status(
        self,
        *,
        actor: AuthorizationContext,
        kb_id: str,
        grant_id: str,
        status: GrantStatus,
        expected_revision: int,
    ) -> KnowledgeBaseAccessGrant:
        self._require_session_capability(actor, "authorization.grant.manage")
        return self.store.set_grant_status(
            kb_id,
            grant_id,
            status=status,
            expected_revision=expected_revision,
            actor_id=actor.actor_id,
        )

    def _require_knowledge_base(self, kb_id: str) -> KnowledgeBase:
        knowledge_base = self.store.get_knowledge_base(kb_id)
        if knowledge_base is not None:
            return knowledge_base
        from app.domain.knowledge_base.access_grants import KnowledgeBaseNotFoundError

        raise KnowledgeBaseNotFoundError()

    @staticmethod
    def _require_session_capability(actor: AuthorizationContext, capability: str) -> None:
        if actor.credential_kind != "auth_session" or not actor.has_capability(capability):
            raise KnowledgeBaseAccessAdministrationForbidden("session Capability required")


def _grant_metadata(
    valid_from: datetime | None,
    valid_until: datetime | None,
    grant_reason: str | None,
) -> dict[str, object]:
    """Keep the historical Department/Organization service fake compatible."""

    return {
        key: value
        for key, value in {
            "valid_from": valid_from,
            "valid_until": valid_until,
            "grant_reason": grant_reason,
        }.items()
        if value is not None
    }
