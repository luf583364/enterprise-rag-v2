from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.domain.authorization.capabilities import ROLE_CAPABILITY_KEYS
from app.domain.authorization.roles import (
    RoleType,
    assignment_is_effective,
)
from app.domain.identity.models import UserRole, UserStatus
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.identity_store import IdentityStore
from app.infrastructure.persistence.role_store import RoleStore, RoleStoreConflict
from app.infrastructure.persistence.tables import (
    RoleCapabilityRow,
    RoleRow,
    UserActivityRow,
    UserRoleAssignmentRow,
    UserRow,
)

NOW = datetime(2026, 8, 25, 6, 0, tzinfo=UTC)


def _stores(tmp_path: Path, name: str = "roles.db"):
    engine = make_engine(f"sqlite:///{(tmp_path / name).as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    identity = IdentityStore(sessions)
    admin = identity.create_user(
        username="admin",
        display_name="Admin",
        password_hash="hash",
        role=UserRole.ADMIN,
        email=None,
        department=None,
        must_change_password=False,
        created_by=None,
        now=NOW,
    )
    subject = identity.create_user(
        username="subject",
        display_name="Subject",
        password_hash="hash",
        role=UserRole.VIEWER,
        email=None,
        department=None,
        must_change_password=False,
        created_by=admin.user_id,
        now=NOW,
    )
    with sessions.begin() as session:
        for role_id, key, role_type, protected in (
            ("custom:one", "custom-one", "CUSTOM", False),
            ("custom:two", "custom-two", "CUSTOM", False),
            ("custom:disabled", "custom-disabled", "CUSTOM", False),
            ("custom:future", "custom-future", "CUSTOM", False),
            ("custom:expired", "custom-expired", "CUSTOM", False),
        ):
            session.add(
                RoleRow(
                    role_id=role_id,
                    role_key=key,
                    name=key,
                    description="",
                    role_type=role_type,
                    status=("DISABLED" if key == "custom-disabled" else "ACTIVE"),
                    protected=protected,
                    version=1,
                    created_at=NOW,
                    created_by="migration",
                    updated_at=NOW,
                    updated_by="migration",
                )
            )
        session.flush()
        for role_id, key in (
            ("custom:one", "identity.user.read"),
            ("custom:two", "identity.user.read"),
            ("custom:two", "identity.user.edit"),
            ("custom:two", "client.persisted.unknown"),
            ("custom:disabled", "identity.user.create"),
            ("custom:future", "identity.user.deactivate"),
            ("custom:expired", "identity.user.archive"),
        ):
            session.add(
                RoleCapabilityRow(
                    role_id=role_id,
                    capability_key=key,
                    assigned_at=NOW,
                    assigned_by="migration",
                    reason="test seed",
                )
            )
        session.flush()
        _add_assignment(session, "assignment:one", subject.user_id, "custom:one")
        _add_assignment(session, "assignment:two", subject.user_id, "custom:two")
        _add_assignment(session, "assignment:disabled", subject.user_id, "custom:disabled")
        _add_assignment(
            session,
            "assignment:future",
            subject.user_id,
            "custom:future",
            valid_from=NOW + timedelta(hours=1),
        )
        _add_assignment(
            session,
            "assignment:expired",
            subject.user_id,
            "custom:expired",
            valid_until=NOW - timedelta(seconds=1),
        )
    return sessions, RoleStore(sessions), admin, subject


def _add_assignment(
    session,
    assignment_id: str,
    user_id: str,
    role_id: str,
    *,
    valid_from: datetime | None = None,
    valid_until: datetime | None = None,
) -> None:
    session.add(
        UserRoleAssignmentRow(
            assignment_id=assignment_id,
            user_id=user_id,
            role_id=role_id,
            valid_from=valid_from,
            valid_until=valid_until,
            assigned_by="migration",
            assign_reason="test seed",
            created_at=NOW,
            updated_at=NOW,
        )
    )


def test_resolve_user_authorization_unions_effective_roles_and_fails_closed_unknown_capability(
    tmp_path: Path,
) -> None:
    _, store, _, subject = _stores(tmp_path)

    resolved = store.resolve_user_authorization(subject.user_id, NOW)

    assert resolved.role_keys == ("custom-one", "custom-two", "viewer")
    assert resolved.capability_keys == frozenset(ROLE_CAPABILITY_KEYS["viewer"]) | {
        "identity.user.read",
        "identity.user.edit",
    }
    assert "client.persisted.unknown" not in resolved.capability_keys
    assert resolved.authorization_revision == store.get_authorization_revision()


@pytest.mark.parametrize("status", [UserStatus.DISABLED, UserStatus.ARCHIVED])
def test_resolve_user_authorization_requires_active_user(
    tmp_path: Path,
    status: UserStatus,
) -> None:
    sessions, store, _, subject = _stores(tmp_path, f"{status.value}.db")
    revision = store.get_authorization_revision()
    with sessions.begin() as session:
        user = session.get(UserRow, subject.user_id)
        user.status = status.value
        user.is_active = False

    resolved = store.resolve_user_authorization(subject.user_id, NOW)

    assert resolved.roles == ()
    assert resolved.capability_keys == frozenset()
    assert resolved.authorization_revision == revision


def test_resolve_role_authorization_uses_explicit_persisted_binding(tmp_path: Path) -> None:
    _, store, _, _ = _stores(tmp_path)

    resolved = store.resolve_role_authorization(" CUSTOM-TWO ")
    disabled = store.resolve_role_authorization("custom-disabled")

    assert resolved.role_keys == ("custom-two",)
    assert resolved.capability_keys == frozenset({"identity.user.read", "identity.user.edit"})
    assert disabled.roles == ()
    assert disabled.capability_keys == frozenset()


def test_assignment_pure_predicate_covers_window_role_and_user_status(tmp_path: Path) -> None:
    _, store, _, subject = _stores(tmp_path)
    assignment = next(
        item
        for item in store.list_user_role_assignments(subject.user_id)
        if item.role_id == "custom:one"
    )
    role = store.get_role("custom:one")
    assert role is not None

    assert assignment_is_effective(assignment, role, UserStatus.ACTIVE, NOW) is True
    assert assignment_is_effective(assignment, role, UserStatus.DISABLED, NOW) is False
    disabled_role = store.get_role("custom:disabled")
    assert disabled_role is not None
    assert assignment_is_effective(assignment, disabled_role, UserStatus.ACTIVE, NOW) is False


def test_batch_assignment_query_returns_every_requested_user_without_n_plus_one_shape(
    tmp_path: Path,
) -> None:
    _, store, admin, subject = _stores(tmp_path)

    grouped = store.list_user_role_assignments_for_users(
        (subject.user_id, admin.user_id, "missing-user")
    )

    assert len(grouped[subject.user_id]) == 6
    assert tuple(item.role_id for item in grouped[admin.user_id]) == ("builtin:admin",)
    assert grouped["missing-user"] == ()
    with pytest.raises(TypeError):
        grouped[subject.user_id] = ()  # type: ignore[index]


def test_role_metadata_changes_use_optimistic_version_without_authorization_revision(
    tmp_path: Path,
) -> None:
    _, store, admin, _ = _stores(tmp_path)
    revision = store.get_authorization_revision()

    created = store.create_role(
        key="reviewer",
        name="Reviewer",
        description="Initial",
        role_type=RoleType.CUSTOM,
        protected=False,
        actor_user_id=admin.user_id,
        reason="create custom reviewer role",
        now=NOW,
    )
    assert store.get_authorization_revision() == revision
    updated = store.update_role(
        role_id=created.role_id,
        name="Senior Reviewer",
        description="Updated",
        expected_version=1,
        actor_user_id=admin.user_id,
        reason="clarify reviewer role",
        now=NOW,
    )
    assert updated.version == 2
    assert store.get_authorization_revision() == revision

    with pytest.raises(RoleStoreConflict) as stale:
        store.update_role(
            role_id=created.role_id,
            name="Stale",
            description="Stale",
            expected_version=1,
            actor_user_id=admin.user_id,
            reason="stale update",
            now=NOW,
        )
    assert stale.value.code == "ROLE_VERSION_CONFLICT"
    assert stale.value.current_version == 2


def test_capability_change_rejects_builtin_and_unknown_and_advances_revision(
    tmp_path: Path,
) -> None:
    _, store, admin, _ = _stores(tmp_path)
    revision = store.get_authorization_revision()

    with pytest.raises(RoleStoreConflict) as builtin:
        store.replace_role_capabilities(
            role_id="builtin:viewer",
            capability_keys=("identity.user.read",),
            expected_version=1,
            actor_user_id=admin.user_id,
            reason="not allowed for builtin",
            now=NOW,
        )
    assert builtin.value.code == "BUILTIN_ROLE_CAPABILITIES_READ_ONLY"

    with pytest.raises(RoleStoreConflict) as unknown:
        store.replace_role_capabilities(
            role_id="custom:one",
            capability_keys=("client.unknown",),
            expected_version=1,
            actor_user_id=admin.user_id,
            reason="unknown capability",
            now=NOW,
        )
    assert unknown.value.code == "CAPABILITY_NOT_REGISTERED"

    role, capabilities = store.replace_role_capabilities(
        role_id="custom:one",
        capability_keys=("identity.user.read", "identity.user.create"),
        expected_version=1,
        actor_user_id=admin.user_id,
        reason="expand reviewer capability",
        now=NOW,
    )
    assert role.version == 2
    assert {item.capability_key for item in capabilities} == {
        "identity.user.read",
        "identity.user.create",
    }
    assert store.get_authorization_revision() == revision + 1


def test_formal_assignment_allows_multiple_builtin_roles_and_compatibility_projection(
    tmp_path: Path,
) -> None:
    sessions, store, admin, subject = _stores(tmp_path)

    assignment = store.assign_role(
        user_id=subject.user_id,
        role_id="builtin:analyst",
        valid_from=None,
        valid_until=None,
        expected_role_version=1,
        actor_user_id=admin.user_id,
        reason="add analyst duties",
        now=NOW,
    )

    assert assignment.role_id == "builtin:analyst"
    assert set(store.resolve_user_authorization(subject.user_id, NOW).role_keys) >= {
        "viewer",
        "analyst",
    }
    with sessions() as session:
        assert session.get(UserRow, subject.user_id).role == "analyst"

    store.assign_role(
        user_id=subject.user_id,
        role_id="builtin:admin",
        valid_from=None,
        valid_until=None,
        expected_role_version=1,
        actor_user_id=admin.user_id,
        reason="add platform manager duties",
        now=NOW,
    )
    with sessions() as session:
        assert session.get(UserRow, subject.user_id).role == "admin"


def test_replace_builtin_role_preserves_custom_assignments_and_uses_one_revision(
    tmp_path: Path,
) -> None:
    sessions, store, admin, subject = _stores(tmp_path)
    before = store.get_authorization_revision()
    with sessions() as session:
        activity_count = len(
            session.scalars(
                session.query(UserActivityRow)
                .filter(UserActivityRow.user_id == subject.user_id)
                .statement
            ).all()
        )

    assignment = store.replace_builtin_role(
        user_id=subject.user_id,
        role_id="builtin:analyst",
        expected_role_version=1,
        actor_user_id=admin.user_id,
        reason="legacy compatibility role replacement",
        now=NOW,
    )

    assert assignment.role_id == "builtin:analyst"
    role_ids = {item.role_id for item in store.list_user_role_assignments(subject.user_id)}
    assert "builtin:viewer" not in role_ids
    assert {"builtin:analyst", "custom:one", "custom:two"} <= role_ids
    assert store.get_authorization_revision() == before + 1
    with sessions() as session:
        assert session.get(UserRow, subject.user_id).role == "analyst"
        actions = session.scalars(
            session.query(UserActivityRow)
            .filter(UserActivityRow.user_id == subject.user_id)
            .statement.order_by(UserActivityRow.activity_id)
        ).all()[activity_count:]
    assert [item.action for item in actions] == ["USER_ROLE_REVOKED", "USER_ROLE_ASSIGNED"]
    assert {item.metadata_json["authorization_revision"] for item in actions} == {before + 1}


def test_last_non_expiring_platform_manager_anchor_cannot_be_revoked_or_expired(
    tmp_path: Path,
) -> None:
    _, store, admin, _ = _stores(tmp_path)
    revision = store.get_authorization_revision()
    assignment = next(
        item
        for item in store.list_user_role_assignments(admin.user_id)
        if item.role_id == "builtin:admin"
    )

    with pytest.raises(RoleStoreConflict) as revoke:
        store.revoke_role_assignment(
            assignment_id=assignment.assignment_id,
            expected_role_version=1,
            actor_user_id=admin.user_id,
            reason="must keep a platform manager",
            now=NOW,
        )
    assert revoke.value.code == "LAST_PLATFORM_MANAGER"

    with pytest.raises(RoleStoreConflict) as expire:
        store.update_role_assignment(
            assignment_id=assignment.assignment_id,
            valid_from=None,
            valid_until=NOW + timedelta(days=1),
            expected_role_version=1,
            actor_user_id=admin.user_id,
            reason="must keep a permanent platform manager",
            now=NOW,
        )
    assert expire.value.code == "LAST_PLATFORM_MANAGER"
    assert store.get_authorization_revision() == revision
    assert store.active_platform_manager_ids(NOW) == (admin.user_id,)


def test_custom_manager_cannot_replace_required_builtin_base_role(
    tmp_path: Path,
) -> None:
    _, store, admin, subject = _stores(tmp_path)
    store.replace_role_capabilities(
        role_id="custom:one",
        capability_keys=("system.platform.manage",),
        expected_version=1,
        actor_user_id=admin.user_id,
        reason="make custom manager role",
        now=NOW,
    )
    admin_assignment = next(
        item
        for item in store.list_user_role_assignments(admin.user_id)
        if item.role_id == "builtin:admin"
    )

    with pytest.raises(RoleStoreConflict) as blocked:
        store.revoke_role_assignment(
            assignment_id=admin_assignment.assignment_id,
            expected_role_version=1,
            actor_user_id=admin.user_id,
            reason="custom manager is the replacement anchor",
            now=NOW,
        )

    assert blocked.value.code == "BUILTIN_BASE_ROLE_REQUIRED"
    assert set(store.active_platform_manager_ids(NOW)) == {admin.user_id, subject.user_id}


def test_invalid_assignment_window_fails_before_write(tmp_path: Path) -> None:
    _, store, admin, subject = _stores(tmp_path)
    revision = store.get_authorization_revision()

    with pytest.raises(RoleStoreConflict) as invalid:
        store.assign_role(
            user_id=subject.user_id,
            role_id="builtin:analyst",
            valid_from=NOW,
            valid_until=NOW,
            expected_role_version=1,
            actor_user_id=admin.user_id,
            reason="invalid window",
            now=NOW,
        )

    assert invalid.value.code == "INVALID_ASSIGNMENT_WINDOW"
    assert store.get_authorization_revision() == revision
