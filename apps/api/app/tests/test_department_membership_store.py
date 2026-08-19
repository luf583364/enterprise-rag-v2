from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import text

from app.domain.identity.departments import (
    DepartmentCodeConflictError,
    DepartmentMembershipIntegrityError,
    DepartmentRevisionConflictError,
    DepartmentStatus,
    DepartmentUnavailableError,
    MembershipStatus,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.department_membership_store import DepartmentMembershipStore
from app.infrastructure.persistence.identity_store import IdentityStore


def _stores():
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    sessions = make_session_factory(engine)
    return engine, IdentityStore(sessions), DepartmentMembershipStore(sessions)


def _create_user(identity: IdentityStore, username: str = "analyst"):
    from app.domain.identity.models import UserRole

    return identity.create_user(
        username=username,
        display_name="分析员",
        password_hash="hash",
        role=UserRole.ANALYST,
        email=None,
        department="旧自由文本部门",
        must_change_password=False,
        created_by="admin-1",
    )


def test_department_codes_are_normalized_unique_and_revision_guarded() -> None:
    _, _, store = _stores()
    now = datetime(2026, 8, 19, 9, 0, tzinfo=UTC)

    created = store.create_department(
        department_code=" Sales ",
        display_name=" 销售部 ",
        created_by="admin-1",
        now=now,
    )

    assert created.department_code == "sales"
    assert created.display_name == "销售部"
    assert created.status is DepartmentStatus.ACTIVE
    assert created.revision == 0
    assert store.list_departments() == (created,)

    with pytest.raises(DepartmentCodeConflictError):
        store.create_department(
            department_code="SALES",
            display_name="销售二部",
            created_by="admin-1",
            now=now,
        )

    updated = store.update_department(
        created.department_id,
        expected_revision=0,
        display_name="销售中心",
        updated_by="admin-2",
        now=now,
    )
    assert updated is not None
    assert updated.display_name == "销售中心"
    assert updated.revision == 1
    with pytest.raises(DepartmentRevisionConflictError):
        store.update_department(
            created.department_id,
            expected_revision=0,
            display_name="过期修改",
            updated_by="admin-2",
            now=now,
        )


def test_primary_department_switch_is_atomic_and_keeps_secondaries() -> None:
    _, identity, store = _stores()
    user = _create_user(identity)
    sales = store.create_department(
        department_code="sales",
        display_name="销售部",
        created_by="admin-1",
    )
    finance = store.create_department(
        department_code="finance",
        display_name="财务部",
        created_by="admin-1",
    )

    first = store.set_primary_department(
        user_id=user.user_id,
        department_id=sales.department_id,
        updated_by="admin-1",
    )
    second = store.set_primary_department(
        user_id=user.user_id,
        department_id=finance.department_id,
        updated_by="admin-1",
    )

    assert first.is_primary is True
    assert second.is_primary is True
    assert store.get_primary_department(user.user_id).department_id == finance.department_id
    memberships = store.list_memberships(user.user_id)
    assert len(memberships) == 2
    assert {(item.department_id, item.status, item.is_primary) for item in memberships} == {
        (sales.department_id, MembershipStatus.ACTIVE, False),
        (finance.department_id, MembershipStatus.ACTIVE, True),
    }

    cleared = store.clear_primary_department(user_id=user.user_id, updated_by="admin-1")
    assert cleared is not None
    assert cleared.department_id == finance.department_id
    assert cleared.is_primary is False
    assert store.get_primary_department(user.user_id) is None
    assert len(store.list_memberships(user.user_id)) == 2


def test_inactive_department_cannot_become_primary() -> None:
    _, identity, store = _stores()
    user = _create_user(identity)
    inactive = store.create_department(
        department_code="retired",
        display_name="停用部门",
        status=DepartmentStatus.INACTIVE,
        created_by="admin-1",
    )

    with pytest.raises(DepartmentUnavailableError):
        store.set_primary_department(
            user_id=user.user_id,
            department_id=inactive.department_id,
            updated_by="admin-1",
        )


def test_inactive_assigned_department_remains_visible_but_is_not_authorization_active() -> None:
    _, identity, store = _stores()
    user = _create_user(identity)
    department = store.create_department(
        department_code="sales",
        display_name="销售部",
        created_by="admin-1",
    )
    store.set_primary_department(
        user_id=user.user_id,
        department_id=department.department_id,
        updated_by="admin-1",
    )
    store.update_department(
        department.department_id,
        expected_revision=0,
        status=DepartmentStatus.INACTIVE,
        updated_by="admin-1",
    )

    assigned = store.get_assigned_primary_department(user.user_id)
    assert assigned is not None
    assert assigned.department_id == department.department_id
    assert assigned.status is DepartmentStatus.INACTIVE
    assert store.get_primary_department(user.user_id) is None


def test_multiple_active_primary_rows_fail_closed_with_typed_error() -> None:
    engine, identity, store = _stores()
    user = _create_user(identity)
    sales = store.create_department(
        department_code="sales",
        display_name="销售部",
        created_by="admin-1",
    )
    finance = store.create_department(
        department_code="finance",
        display_name="财务部",
        created_by="admin-1",
    )
    store.set_primary_department(
        user_id=user.user_id,
        department_id=sales.department_id,
        updated_by="admin-1",
    )

    # Simulate a damaged database that predates the P0 integrity index.
    with engine.begin() as connection:
        connection.execute(text("DROP INDEX uq_user_department_memberships_active_primary"))
        connection.execute(
            text(
                "INSERT INTO user_department_memberships "
                "(membership_id, user_id, department_id, is_primary, status, revision, "
                "created_at, updated_at, created_by, updated_by) VALUES "
                "('damaged-membership', :user_id, :department_id, 1, 'ACTIVE', 0, "
                ":created_at, :created_at, 'legacy', 'legacy')"
            ),
            {
                "user_id": user.user_id,
                "department_id": finance.department_id,
                "created_at": datetime(2026, 8, 19, tzinfo=UTC),
            },
        )

    with pytest.raises(
        DepartmentMembershipIntegrityError,
        match="multiple_active_primary_departments",
    ) as exc_info:
        store.get_primary_department(user.user_id)
    assert exc_info.value.code == "multiple_active_primary_departments"
