from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from app.application.access.knowledge_base_access_admin_service import (
    KnowledgeBaseAccessAdministrationForbidden,
    KnowledgeBaseAccessAdminService,
)
from app.application.access.effective_capability_service import AuthorizationContext
from app.domain.authorization.capabilities import capabilities_for_roles
from app.domain.identity.models import UserRole, UserStatus
from app.domain.knowledge_base.access_grants import (
    GrantCapability,
    GrantStatus,
    GrantSubjectType,
    KnowledgeBaseAccessGrant,
)
from app.domain.knowledge_base.registry import (
    KnowledgeBase,
    KnowledgeBaseClassificationStatus,
)


def _principal(
    *,
    role: UserRole = UserRole.ADMIN,
    credential_kind: str = "auth_session",
) -> AuthorizationContext:
    return AuthorizationContext(
        actor_id="actor-1",
        actor_username="actor",
        user_status=UserStatus.ACTIVE,
        role_keys=(role.value,),
        capability_keys=capabilities_for_roles((role.value,)),
        authorization_revision=1,
        credential_kind=credential_kind,  # type: ignore[arg-type]
    )


class FakeGovernanceStore:
    def __init__(self) -> None:
        self.knowledge_base = KnowledgeBase(
            kb_id="policy-v2",
            name="Policy",
            collection_name="kb_policy-v2",
            owner_department_id=None,
            classification_status=KnowledgeBaseClassificationStatus.PENDING,
            governance_revision=0,
        )
        self.grants: list[KnowledgeBaseAccessGrant] = []
        self.upsert_calls: list[tuple[GrantSubjectType, str, GrantStatus, str]] = []

    def get_knowledge_base(self, kb_id: str) -> KnowledgeBase | None:
        return self.knowledge_base if kb_id == self.knowledge_base.kb_id else None

    def update_governance(
        self,
        kb_id: str,
        *,
        owner_department_id: str | None,
        classification_status: KnowledgeBaseClassificationStatus,
        expected_revision: int,
        actor_id: str,
    ) -> KnowledgeBase:
        assert kb_id == self.knowledge_base.kb_id
        assert expected_revision == self.knowledge_base.governance_revision
        self.knowledge_base = self.knowledge_base.model_copy(
            update={
                "owner_department_id": owner_department_id,
                "classification_status": classification_status,
                "governance_revision": expected_revision + 1,
            }
        )
        return self.knowledge_base

    def list_grants(self, kb_id: str) -> tuple[KnowledgeBaseAccessGrant, ...]:
        assert kb_id == self.knowledge_base.kb_id
        return tuple(self.grants)

    def upsert_grant(
        self,
        kb_id: str,
        *,
        subject_type: GrantSubjectType,
        subject_id: str,
        status: GrantStatus,
        actor_id: str,
    ) -> KnowledgeBaseAccessGrant:
        assert kb_id == self.knowledge_base.kb_id
        self.upsert_calls.append((subject_type, subject_id, status, actor_id))
        now = datetime.now(UTC)
        grant = KnowledgeBaseAccessGrant(
            grant_id=f"grant-{len(self.grants) + 1}",
            subject_type=subject_type,
            subject_id=subject_id,
            knowledge_base_id=kb_id,
            capability=GrantCapability.QUERY,
            status=status,
            revision=0,
            created_at=now,
            created_by=actor_id,
            updated_at=now,
            updated_by=actor_id,
        )
        self.grants.append(grant)
        return grant

    def set_grant_status(
        self,
        kb_id: str,
        grant_id: str,
        *,
        status: GrantStatus,
        expected_revision: int,
        actor_id: str,
    ) -> KnowledgeBaseAccessGrant:
        assert kb_id == self.knowledge_base.kb_id
        grant = next(item for item in self.grants if item.grant_id == grant_id)
        assert expected_revision == grant.revision
        updated = replace(
            grant,
            status=status,
            revision=grant.revision + 1,
            updated_at=datetime.now(UTC),
            updated_by=actor_id,
        )
        self.grants[self.grants.index(grant)] = updated
        return updated


def test_owner_update_does_not_create_query_grant() -> None:
    store = FakeGovernanceStore()
    service = KnowledgeBaseAccessAdminService(
        store,
        canonical_organization_id="organization-default",
    )

    updated = service.update_governance(
        actor=_principal(),
        kb_id="policy-v2",
        owner_department_id="department-sales",
        classification_status=KnowledgeBaseClassificationStatus.CONFIRMED,
        expected_revision=0,
    )

    assert updated.owner_department_id == "department-sales"
    assert updated.governance_revision == 1
    assert store.grants == []
    assert store.upsert_calls == []


def test_organization_grant_uses_only_server_canonical_subject() -> None:
    store = FakeGovernanceStore()
    service = KnowledgeBaseAccessAdminService(
        store,
        canonical_organization_id="organization-default",
    )

    grant = service.upsert_organization_query_grant(
        actor=_principal(),
        kb_id="policy-v2",
        status=GrantStatus.ACTIVE,
    )

    assert grant.subject_type is GrantSubjectType.ORGANIZATION
    assert grant.subject_id == "organization-default"
    assert grant.capability is GrantCapability.QUERY
    assert store.upsert_calls == [
        (
            GrantSubjectType.ORGANIZATION,
            "organization-default",
            GrantStatus.ACTIVE,
            "actor-1",
        )
    ]


def test_department_grant_can_be_deactivated_and_is_visible_in_admin_query() -> None:
    store = FakeGovernanceStore()
    service = KnowledgeBaseAccessAdminService(
        store,
        canonical_organization_id="organization-default",
    )
    created = service.upsert_department_query_grant(
        actor=_principal(),
        kb_id="policy-v2",
        department_id="department-finance",
        status=GrantStatus.ACTIVE,
    )

    deactivated = service.set_query_grant_status(
        actor=_principal(),
        kb_id="policy-v2",
        grant_id=created.grant_id,
        status=GrantStatus.INACTIVE,
        expected_revision=0,
    )
    access_control = service.get_access_control(actor=_principal(), kb_id="policy-v2")

    assert deactivated.status is GrantStatus.INACTIVE
    assert deactivated.revision == 1
    assert access_control.grants == (deactivated,)


@pytest.mark.parametrize(
    ("role", "credential_kind"),
    [
        (UserRole.ANALYST, "auth_session"),
        (UserRole.VIEWER, "auth_session"),
        (UserRole.ADMIN, "legacy_api_key"),
    ],
)
def test_only_current_admin_session_can_read_or_write(
    role: UserRole,
    credential_kind: str,
) -> None:
    store = FakeGovernanceStore()
    service = KnowledgeBaseAccessAdminService(
        store,
        canonical_organization_id="organization-default",
    )
    actor = _principal(role=role, credential_kind=credential_kind)

    with pytest.raises(KnowledgeBaseAccessAdministrationForbidden):
        service.get_access_control(actor=actor, kb_id="policy-v2")
    with pytest.raises(KnowledgeBaseAccessAdministrationForbidden):
        service.update_governance(
            actor=actor,
            kb_id="policy-v2",
            owner_department_id=None,
            classification_status=KnowledgeBaseClassificationStatus.PENDING,
            expected_revision=0,
        )

    assert store.upsert_calls == []
