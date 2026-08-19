from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.domain.identity.departments import DepartmentStatus
from app.domain.knowledge_base.access_grants import (
    GrantStatus,
    GrantSubjectType,
    KnowledgeBaseGovernanceRevisionConflictError,
    KnowledgeBaseGovernanceValidationError,
    KnowledgeBaseGrantRevisionConflictError,
    KnowledgeBaseGrantSubjectError,
)
from app.domain.knowledge_base.registry import KnowledgeBaseClassificationStatus
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.department_membership_store import DepartmentMembershipStore
from app.infrastructure.persistence.sqlite_knowledge_base_governance_store import (
    SqliteKnowledgeBaseGovernanceStore,
)
from app.infrastructure.persistence.sqlite_registry import SqliteKnowledgeRegistry
from app.infrastructure.persistence.tables import KnowledgeBaseAccessGrantRow


_ORGANIZATION_ID = "org-dhe"


def _stores():
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    sessions = make_session_factory(engine)
    registry = SqliteKnowledgeRegistry(sessions)
    departments = DepartmentMembershipStore(sessions)
    governance = SqliteKnowledgeBaseGovernanceStore(
        sessions,
        canonical_organization_id=_ORGANIZATION_ID,
    )
    return sessions, registry, departments, governance


def _department(departments: DepartmentMembershipStore, code: str):
    return departments.create_department(
        department_code=code,
        display_name=code.title(),
        status=DepartmentStatus.ACTIVE,
        created_by="admin-1",
        now=datetime(2026, 8, 19, 10, 0, tzinfo=UTC),
    )


def test_governance_fields_are_read_written_with_independent_revision() -> None:
    _, registry, departments, governance = _stores()
    created = registry.create("kb-policy", "Policy")
    owner = _department(departments, "sales")

    assert created.owner_department_id is None
    assert created.classification_status is KnowledgeBaseClassificationStatus.PENDING
    assert created.governance_revision == 0
    assert created.row_version == 0

    updated = governance.update_governance(
        "kb-policy",
        owner_department_id=owner.department_id,
        classification_status=KnowledgeBaseClassificationStatus.CONFIRMED,
        expected_revision=0,
        actor_id="admin-1",
    )

    assert updated.owner_department_id == owner.department_id
    assert updated.classification_status is KnowledgeBaseClassificationStatus.CONFIRMED
    assert updated.governance_revision == 1
    assert updated.row_version == 0
    with pytest.raises(KnowledgeBaseGovernanceRevisionConflictError):
        governance.update_governance(
            "kb-policy",
            owner_department_id=owner.department_id,
            classification_status=KnowledgeBaseClassificationStatus.CONFIRMED,
            expected_revision=0,
            actor_id="admin-1",
        )


def test_confirmed_requires_owner_and_owner_does_not_create_query_grant() -> None:
    _, registry, _, governance = _stores()
    registry.create("kb-policy", "Policy")

    with pytest.raises(KnowledgeBaseGovernanceValidationError) as captured:
        governance.update_governance(
            "kb-policy",
            owner_department_id=None,
            classification_status=KnowledgeBaseClassificationStatus.CONFIRMED,
            expected_revision=0,
            actor_id="admin-1",
        )

    assert captured.value.code == "confirmed_owner_department_required"
    assert governance.list_grants("kb-policy") == ()


def test_department_grants_are_many_to_many_and_upsert_revision() -> None:
    _, registry, departments, governance = _stores()
    registry.create("kb-one", "One")
    registry.create("kb-two", "Two")
    sales = _department(departments, "sales")
    finance = _department(departments, "finance")

    first = governance.upsert_grant(
        "kb-one",
        subject_type=GrantSubjectType.DEPARTMENT,
        subject_id=sales.department_id,
        status=GrantStatus.ACTIVE,
        actor_id="admin-1",
    )
    second = governance.upsert_grant(
        "kb-two",
        subject_type=GrantSubjectType.DEPARTMENT,
        subject_id=sales.department_id,
        status=GrantStatus.ACTIVE,
        actor_id="admin-1",
    )
    third = governance.upsert_grant(
        "kb-one",
        subject_type=GrantSubjectType.DEPARTMENT,
        subject_id=finance.department_id,
        status=GrantStatus.ACTIVE,
        actor_id="admin-1",
    )
    repeated_active = governance.upsert_grant(
        "kb-one",
        subject_type=GrantSubjectType.DEPARTMENT,
        subject_id=sales.department_id,
        status=GrantStatus.ACTIVE,
        actor_id="admin-1",
    )
    repeated = governance.upsert_grant(
        "kb-one",
        subject_type=GrantSubjectType.DEPARTMENT,
        subject_id=sales.department_id,
        status=GrantStatus.INACTIVE,
        actor_id="admin-2",
    )

    assert first.knowledge_base_id == third.knowledge_base_id == "kb-one"
    assert first.subject_id == second.subject_id == sales.department_id
    assert repeated_active.grant_id == first.grant_id
    assert repeated.grant_id == first.grant_id
    assert repeated.revision == 2
    assert repeated.status is GrantStatus.INACTIVE
    assert len(governance.list_grants("kb-one")) == 2


def test_organization_grant_requires_canonical_server_subject_and_can_deactivate() -> None:
    _, registry, _, governance = _stores()
    registry.create("kb-policy", "Policy")

    with pytest.raises(KnowledgeBaseGrantSubjectError):
        governance.upsert_grant(
            "kb-policy",
            subject_type=GrantSubjectType.ORGANIZATION,
            subject_id="free-form-org",
            status=GrantStatus.ACTIVE,
            actor_id="admin-1",
        )

    active = governance.upsert_grant(
        "kb-policy",
        subject_type=GrantSubjectType.ORGANIZATION,
        subject_id=_ORGANIZATION_ID,
        status=GrantStatus.ACTIVE,
        actor_id="admin-1",
    )
    inactive = governance.set_grant_status(
        "kb-policy",
        active.grant_id,
        status=GrantStatus.INACTIVE,
        expected_revision=0,
        actor_id="admin-2",
    )

    assert inactive.status is GrantStatus.INACTIVE
    assert inactive.revision == 1
    assert governance.list_grants("kb-policy") == (inactive,)
    with pytest.raises(KnowledgeBaseGrantRevisionConflictError):
        governance.set_grant_status(
            "kb-policy",
            active.grant_id,
            status=GrantStatus.ACTIVE,
            expected_revision=0,
            actor_id="admin-2",
        )


def test_database_unique_constraint_prevents_duplicate_grant_tuple() -> None:
    sessions, registry, departments, governance = _stores()
    registry.create("kb-policy", "Policy")
    department = _department(departments, "sales")
    grant = governance.upsert_grant(
        "kb-policy",
        subject_type=GrantSubjectType.DEPARTMENT,
        subject_id=department.department_id,
        status=GrantStatus.ACTIVE,
        actor_id="admin-1",
    )

    with sessions() as session:
        rows = session.scalars(
            select(KnowledgeBaseAccessGrantRow).where(
                KnowledgeBaseAccessGrantRow.subject_type == "DEPARTMENT",
                KnowledgeBaseAccessGrantRow.subject_id == department.department_id,
                KnowledgeBaseAccessGrantRow.knowledge_base_id == "kb-policy",
                KnowledgeBaseAccessGrantRow.capability == "QUERY",
            )
        ).all()

    assert [row.grant_id for row in rows] == [grant.grant_id]
