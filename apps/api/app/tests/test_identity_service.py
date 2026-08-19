import pytest

from app.application.identity_service import (
    DuplicateUsername,
    IdentityService,
    InvalidCredentials,
    LastAdminRequired,
    SelfDeactivationForbidden,
)
from app.domain.identity.models import UserRole
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.identity_store import IdentityStore


def _service() -> IdentityService:
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    return IdentityService(IdentityStore(make_session_factory(engine)), session_ttl_seconds=3600)


def test_bootstrap_login_and_session_revocation():
    service = _service()
    admin = service.bootstrap_admin(
        username="admin",
        display_name="系统管理员",
        password="Admin-password-2026",
    )

    login = service.login("ADMIN", "Admin-password-2026")

    assert login.principal.user_id == admin.user_id
    assert login.principal.role is UserRole.ADMIN
    assert login.principal.primary_department_id is None
    assert login.principal.primary_department is None
    assert service.authenticate(login.token) is not None
    service.logout(login.token)
    assert service.authenticate(login.token) is None


def test_bad_password_is_generic_and_locks_after_repeated_failures():
    service = _service()
    service.bootstrap_admin(
        username="admin",
        display_name="系统管理员",
        password="Admin-password-2026",
    )

    for _ in range(5):
        with pytest.raises(InvalidCredentials, match="invalid username or password"):
            service.login("admin", "bad-password")

    with pytest.raises(InvalidCredentials, match="invalid username or password"):
        service.login("admin", "Admin-password-2026")


def test_duplicate_username_and_last_admin_are_protected():
    service = _service()
    admin = service.bootstrap_admin(
        username="admin",
        display_name="系统管理员",
        password="Admin-password-2026",
    )
    principal = service.login("admin", "Admin-password-2026").principal

    with pytest.raises(DuplicateUsername):
        service.create_user(
            actor=principal,
            username="ADMIN",
            display_name="重复管理员",
            password="Another-password-2026",
            role=UserRole.ADMIN,
        )
    with pytest.raises(SelfDeactivationForbidden):
        service.update_user(actor=principal, user_id=admin.user_id, is_active=False)
    with pytest.raises(LastAdminRequired):
        service.update_user(actor=principal, user_id=admin.user_id, role=UserRole.VIEWER)


def test_admin_create_reset_and_soft_delete_revoke_sessions():
    service = _service()
    service.bootstrap_admin(
        username="admin",
        display_name="系统管理员",
        password="Admin-password-2026",
    )
    actor = service.login("admin", "Admin-password-2026").principal
    analyst = service.create_user(
        actor=actor,
        username="analyst",
        display_name="业务分析员",
        password="Analyst-password-2026",
        role=UserRole.ANALYST,
    )
    old_login = service.login("analyst", "Analyst-password-2026")

    service.reset_password(
        actor=actor,
        user_id=analyst.user_id,
        new_password="Analyst-reset-2026",
    )

    assert service.authenticate(old_login.token) is None
    replacement = service.login("analyst", "Analyst-reset-2026")
    assert replacement.principal.must_change_password is True
    service.deactivate_user(actor=actor, user_id=analyst.user_id)
    assert service.authenticate(replacement.token) is None
    with pytest.raises(InvalidCredentials):
        service.login("analyst", "Analyst-reset-2026")


def test_change_password_requires_current_password_and_revokes_current_session():
    service = _service()
    service.bootstrap_admin(
        username="admin",
        display_name="系统管理员",
        password="Admin-password-2026",
    )
    login = service.login("admin", "Admin-password-2026")

    with pytest.raises(InvalidCredentials):
        service.change_password(
            actor=login.principal,
            current_password="wrong-password",
            new_password="Changed-password-2026",
        )
    service.change_password(
        actor=login.principal,
        current_password="Admin-password-2026",
        new_password="Changed-password-2026",
    )

    assert service.authenticate(login.token) is None
    assert service.login("admin", "Changed-password-2026").principal.must_change_password is False
