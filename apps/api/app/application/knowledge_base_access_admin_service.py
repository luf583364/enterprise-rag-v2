"""Current-session administration of knowledge-base governance and QUERY grants."""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.identity.models import IdentityPrincipal, UserRole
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
        actor: IdentityPrincipal,
        kb_id: str,
    ) -> KnowledgeBaseAccessControl:
        self._require_session_admin(actor)
        knowledge_base = self._require_knowledge_base(kb_id)
        return KnowledgeBaseAccessControl(
            knowledge_base=knowledge_base,
            grants=self.store.list_grants(kb_id),
        )

    def update_governance(
        self,
        *,
        actor: IdentityPrincipal,
        kb_id: str,
        owner_department_id: str | None,
        classification_status: KnowledgeBaseClassificationStatus,
        expected_revision: int,
    ) -> KnowledgeBase:
        self._require_session_admin(actor)
        return self.store.update_governance(
            kb_id,
            owner_department_id=owner_department_id,
            classification_status=classification_status,
            expected_revision=expected_revision,
            actor_id=actor.user_id,
        )

    def upsert_department_query_grant(
        self,
        *,
        actor: IdentityPrincipal,
        kb_id: str,
        department_id: str,
        status: GrantStatus,
    ) -> KnowledgeBaseAccessGrant:
        self._require_session_admin(actor)
        return self.store.upsert_grant(
            kb_id,
            subject_type=GrantSubjectType.DEPARTMENT,
            subject_id=department_id,
            status=status,
            actor_id=actor.user_id,
        )

    def upsert_organization_query_grant(
        self,
        *,
        actor: IdentityPrincipal,
        kb_id: str,
        status: GrantStatus,
    ) -> KnowledgeBaseAccessGrant:
        self._require_session_admin(actor)
        return self.store.upsert_grant(
            kb_id,
            subject_type=GrantSubjectType.ORGANIZATION,
            subject_id=self.canonical_organization_id,
            status=status,
            actor_id=actor.user_id,
        )

    def set_query_grant_status(
        self,
        *,
        actor: IdentityPrincipal,
        kb_id: str,
        grant_id: str,
        status: GrantStatus,
        expected_revision: int,
    ) -> KnowledgeBaseAccessGrant:
        self._require_session_admin(actor)
        return self.store.set_grant_status(
            kb_id,
            grant_id,
            status=status,
            expected_revision=expected_revision,
            actor_id=actor.user_id,
        )

    def _require_knowledge_base(self, kb_id: str) -> KnowledgeBase:
        knowledge_base = self.store.get_knowledge_base(kb_id)
        if knowledge_base is not None:
            return knowledge_base
        from app.domain.knowledge_base.access_grants import KnowledgeBaseNotFoundError

        raise KnowledgeBaseNotFoundError()

    @staticmethod
    def _require_session_admin(actor: IdentityPrincipal) -> None:
        if actor.role is not UserRole.ADMIN or actor.credential_kind != "auth_session":
            raise KnowledgeBaseAccessAdministrationForbidden("session administrator required")
