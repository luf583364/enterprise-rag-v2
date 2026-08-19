from datetime import UTC, datetime, timedelta

from app.domain.identity.models import UserRole
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.identity_store import IdentityStore


def _store() -> IdentityStore:
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    return IdentityStore(make_session_factory(engine))


def test_identity_store_persists_users_without_exposing_credentials_in_principal():
    store = _store()
    created = store.create_user(
        username="owner",
        display_name="项目负责人",
        password_hash="scrypt$internal",
        role=UserRole.ADMIN,
        email="owner@example.com",
        department="管理部",
        must_change_password=False,
        created_by=None,
    )

    loaded = store.get_user_by_username("OWNER")

    assert loaded is not None
    assert loaded.user_id == created.user_id
    assert loaded.username == "owner"
    assert loaded.password_hash == "scrypt$internal"
    assert loaded.department == "管理部"
    assert loaded.primary_department_id is None
    assert loaded.primary_department is None
    assert store.count_active_admins() == 1


def test_session_lookup_returns_only_active_unexpired_user():
    store = _store()
    user = store.create_user(
        username="analyst",
        display_name="分析员",
        password_hash="hash",
        role=UserRole.ANALYST,
        email=None,
        department=None,
        must_change_password=True,
        created_by=None,
    )
    now = datetime.now(UTC)
    session = store.create_session(
        user_id=user.user_id,
        token_hash="a" * 64,
        expires_at=now + timedelta(hours=1),
        now=now,
    )

    principal = store.get_principal_by_token_hash("a" * 64, now=now)

    assert principal is not None
    assert principal.user_id == user.user_id
    assert principal.role is UserRole.ANALYST
    assert principal.primary_department_id is None
    assert principal.primary_department is None
    assert not hasattr(principal, "password_hash")
    store.revoke_session(session.session_id, now=now)
    assert store.get_principal_by_token_hash("a" * 64, now=now) is None


def test_disabling_user_revokes_access_even_when_session_row_remains():
    store = _store()
    user = store.create_user(
        username="viewer",
        display_name="查看者",
        password_hash="hash",
        role=UserRole.VIEWER,
        email=None,
        department=None,
        must_change_password=False,
        created_by=None,
    )
    now = datetime.now(UTC)
    store.create_session(
        user_id=user.user_id,
        token_hash="b" * 64,
        expires_at=now + timedelta(hours=1),
        now=now,
    )

    store.update_user(user.user_id, is_active=False, now=now)

    assert store.get_principal_by_token_hash("b" * 64, now=now) is None
