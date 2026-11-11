from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient
from starlette.requests import Request

import app.api.auth as auth_api
from app.application.access.effective_capability_service import (
    AuthorizationContext,
    CapabilityDenied,
    CapabilityNotRegistered,
    EffectiveCapabilityService,
)
from app.application.access.identity_service import (
    AdministratorRequired,
    IdentityService,
    LastAdminRequired,
)
from app.core.config import Settings
from app.domain.authorization.capabilities import (
    ADMIN_CAPABILITY_KEYS_V1,
    CAPABILITY_BY_KEY,
    CAPABILITY_CATALOG,
    REPORT_SCHEDULE_MANAGE_CAPABILITY,
    REPORT_TEMPLATE_MANAGE_CAPABILITY,
    ROLE_CAPABILITY_KEYS,
    capabilities_for_roles,
    is_registered_capability,
    platform_manager_role_values,
)
from app.domain.identity.models import IdentityPrincipal, StoredUser, UserRole, UserStatus
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.identity_store import IdentityStore
from app.main import app


def _stored_user(
    *,
    user_id: str = "user-1",
    role: UserRole = UserRole.VIEWER,
    status: UserStatus = UserStatus.ACTIVE,
) -> StoredUser:
    now = datetime(2026, 8, 25, tzinfo=UTC)
    return StoredUser(
        user_id=user_id,
        username=user_id,
        display_name=user_id,
        email=None,
        department=None,
        role=role,
        password_hash="not-used",
        is_active=status is UserStatus.ACTIVE,
        must_change_password=False,
        failed_login_count=0,
        locked_until=None,
        last_login_at=None,
        created_at=now,
        updated_at=now,
        created_by="admin-1",
        status=status,
        status_changed_at=now,
        status_changed_by="admin-1",
    )


def _principal(
    *,
    user_id: str = "user-1",
    role: UserRole = UserRole.VIEWER,
    status: UserStatus = UserStatus.ACTIVE,
    credential_kind: str = "auth_session",
) -> IdentityPrincipal:
    return IdentityPrincipal(
        user_id=user_id,
        username=user_id,
        display_name=user_id,
        email=None,
        department=None,
        role=role,
        must_change_password=False,
        session_id=f"session-{user_id}",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        credential_kind=credential_kind,
        status=status,
    )


def _context(*capabilities: str, role: str = "admin") -> AuthorizationContext:
    return AuthorizationContext(
        actor_id="admin-1",
        actor_username="admin-1",
        user_status=UserStatus.ACTIVE,
        role_keys=(role,),
        capability_keys=frozenset(capabilities),
        authorization_revision=17,
        credential_kind="auth_session",
    )


class _AuthorizationStore:
    def __init__(self, user: StoredUser | None, revision: int = 0) -> None:
        self.user = user
        self.revision = revision

    def get_user(self, user_id: str) -> StoredUser | None:
        if self.user is None or self.user.user_id != user_id:
            return None
        return self.user

    def get_authorization_revision(self) -> int:
        return self.revision


class _StaticAuthorization:
    def __init__(self, context: AuthorizationContext) -> None:
        self.context = context
        self.resolve_calls = 0

    def resolve(self, _principal: IdentityPrincipal) -> AuthorizationContext:
        self.resolve_calls += 1
        return self.context

    def require(self, context: AuthorizationContext, key: str) -> AuthorizationContext:
        if not is_registered_capability(key):
            raise CapabilityNotRegistered(key)
        if key not in context.capability_keys:
            raise CapabilityDenied((key,))
        return context

    def require_any(
        self, context: AuthorizationContext, keys: tuple[str, ...]
    ) -> AuthorizationContext:
        if not keys or any(not is_registered_capability(key) for key in keys):
            raise CapabilityNotRegistered(keys)
        if not any(key in context.capability_keys for key in keys):
            raise CapabilityDenied(keys)
        return context

    def require_all(
        self, context: AuthorizationContext, keys: tuple[str, ...]
    ) -> AuthorizationContext:
        if not keys or any(not is_registered_capability(key) for key in keys):
            raise CapabilityNotRegistered(keys)
        if not all(key in context.capability_keys for key in keys):
            raise CapabilityDenied(keys)
        return context


def test_capability_catalog_is_unique_immutable_and_code_authoritative() -> None:
    keys = tuple(item.key for item in CAPABILITY_CATALOG)

    assert len(keys) == len(set(keys))
    assert tuple(CAPABILITY_BY_KEY) == keys
    assert all(item.builtin for item in CAPABILITY_CATALOG)
    assert all(item.module and item.name and item.description for item in CAPABILITY_CATALOG)
    assert is_registered_capability("identity.user.read") is True
    assert is_registered_capability("client.supplied.capability") is False


def test_unregistered_capabilities_fail_closed_for_all_service_guards() -> None:
    principal = _principal(role=UserRole.ADMIN)
    service = EffectiveCapabilityService(_AuthorizationStore(_stored_user(role=UserRole.ADMIN)))

    with pytest.raises(CapabilityNotRegistered):
        service.require(principal, "client.supplied.capability")
    with pytest.raises(CapabilityNotRegistered):
        service.require_any(principal, ("identity.user.read", "client.supplied.capability"))
    with pytest.raises(CapabilityNotRegistered):
        service.require_all(principal, ("identity.user.read", "client.supplied.capability"))
    with pytest.raises(CapabilityNotRegistered):
        service.require_any(principal, ())


def test_builtin_roles_map_only_to_registered_capabilities() -> None:
    admin = capabilities_for_roles(("admin",))
    analyst = capabilities_for_roles(("analyst",))
    viewer = capabilities_for_roles(("viewer",))

    assert admin <= frozenset(CAPABILITY_BY_KEY)
    assert analyst == ROLE_CAPABILITY_KEYS[UserRole.ANALYST]
    assert viewer == ROLE_CAPABILITY_KEYS[UserRole.VIEWER]
    assert "knowledge.query.execute" in analyst
    assert "knowledge.query.execute" in viewer
    assert "business.analytics.execute" in analyst
    assert "business.analytics.execute" not in viewer
    assert "report.generate" in analyst
    assert "report.generate" not in viewer
    assert "identity.user.read" not in analyst | viewer
    assert "system.badcase.read" in admin
    assert "system.badcase.read" not in analyst | viewer
    pending_owner_mapping = {
        REPORT_SCHEDULE_MANAGE_CAPABILITY,
        REPORT_TEMPLATE_MANAGE_CAPABILITY,
    }
    assert pending_owner_mapping <= frozenset(CAPABILITY_BY_KEY)
    assert all(
        not (pending_owner_mapping & role_caps) for role_caps in ROLE_CAPABILITY_KEYS.values()
    )
    assert capabilities_for_roles(("unknown-role",)) == frozenset()
    assert platform_manager_role_values() == frozenset({"admin"})


def test_admin_capabilities_are_an_explicit_frozen_37_key_snapshot() -> None:
    assert len(ADMIN_CAPABILITY_KEYS_V1) == 37
    assert ROLE_CAPABILITY_KEYS[UserRole.ADMIN] is ADMIN_CAPABILITY_KEYS_V1
    assert ADMIN_CAPABILITY_KEYS_V1 < frozenset(CAPABILITY_BY_KEY)
    assert all(is_registered_capability(key) for key in ADMIN_CAPABILITY_KEYS_V1)


@pytest.mark.parametrize("status", [UserStatus.DISABLED, UserStatus.ARCHIVED])
def test_non_active_accounts_have_no_effective_capabilities(status: UserStatus) -> None:
    user = _stored_user(role=UserRole.ADMIN, status=status)
    context = EffectiveCapabilityService(_AuthorizationStore(user, revision=9)).resolve(
        _principal(role=UserRole.ADMIN, status=UserStatus.ACTIVE)
    )

    assert context.user_status is status
    assert context.role_keys == ("admin",)
    assert context.capability_keys == frozenset()
    assert context.authorization_revision == 9


def test_authorization_context_uses_stored_role_and_audit_revision() -> None:
    stored = _stored_user(role=UserRole.ANALYST)
    context = EffectiveCapabilityService(_AuthorizationStore(stored, revision=42)).resolve(
        _principal(role=UserRole.ADMIN)
    )

    assert context.actor_id == stored.user_id
    assert context.user_status is UserStatus.ACTIVE
    assert context.role_keys == ("analyst",)
    assert context.capability_keys == capabilities_for_roles(("analyst",))
    assert context.authorization_revision == 42


def test_require_any_and_all_have_distinct_union_semantics() -> None:
    service = EffectiveCapabilityService(_AuthorizationStore(None))
    context = _context("identity.user.read", "identity.user.edit")

    assert (
        service.require_any(context, ("identity.user.read", "identity.user.reset_password"))
        is context
    )
    assert service.require_all(context, ("identity.user.read", "identity.user.edit")) is context
    with pytest.raises(CapabilityDenied):
        service.require_all(context, ("identity.user.read", "identity.user.reset_password"))


def test_http_guard_denies_missing_and_client_forged_capabilities() -> None:
    local = FastAPI()
    dependency = auth_api.require_capability("identity.user.read")
    authorization = _StaticAuthorization(_context(role="viewer"))
    service = SimpleNamespace(authorization=authorization)
    local.dependency_overrides[auth_api.require_authenticated_or_api_key] = lambda: _principal(
        user_id="admin-1"
    )
    local.dependency_overrides[auth_api.get_identity_service] = lambda: service

    @local.get("/protected")
    def protected(_authorization: AuthorizationContext = Depends(dependency)) -> dict[str, bool]:
        return {"ok": True}

    response = TestClient(local).get(
        "/protected",
        headers={
            "X-Role": "admin",
            "X-Capabilities": "identity.user.read",
            "X-Authorization-Revision": "999999",
        },
    )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "CAPABILITY_DENIED"
    assert response.json()["detail"]["required_capability"] == "identity.user.read"
    assert authorization.resolve_calls == 1


def test_authorization_context_is_resolved_once_and_reused_within_request() -> None:
    local = FastAPI()
    read_guard = auth_api.require_capability("identity.user.read")
    edit_guard = auth_api.require_capability("identity.user.edit")
    authorization = _StaticAuthorization(_context("identity.user.read", "identity.user.edit"))
    service = SimpleNamespace(authorization=authorization)
    local.dependency_overrides[auth_api.require_authenticated_or_api_key] = lambda: _principal(
        user_id="admin-1"
    )
    local.dependency_overrides[auth_api.get_identity_service] = lambda: service

    @local.get("/twice")
    def twice(
        _read: AuthorizationContext = Depends(read_guard),
        _edit: AuthorizationContext = Depends(edit_guard),
    ) -> dict[str, bool]:
        return {"ok": True}

    assert TestClient(local).get("/twice").json() == {"ok": True}
    assert authorization.resolve_calls == 1


def test_require_admin_keeps_401_403_and_legacy_api_key_compatibility() -> None:
    settings = Settings(api_key="capability-admin-secret", _env_file=None)

    class Service:
        principal: IdentityPrincipal | None = None
        authorization = _StaticAuthorization(_context(role="viewer"))

        def authenticate(self, _token: str | None) -> IdentityPrincipal | None:
            return self.principal

    service = Service()
    with pytest.raises(HTTPException) as anonymous:
        auth_api.require_admin(Request({"type": "http", "headers": []}), "", settings, service)
    assert anonymous.value.status_code == 401

    service.principal = _principal(role=UserRole.ANALYST)
    service.authorization.context = _context(*capabilities_for_roles(("analyst",)), role="analyst")
    with pytest.raises(HTTPException) as analyst:
        auth_api.require_admin(Request({"type": "http", "headers": []}), "", settings, service)
    assert analyst.value.status_code == 403

    service.principal = _principal(role=UserRole.ADMIN)
    service.authorization.context = _context(*capabilities_for_roles(("admin",)))
    assert (
        auth_api.require_admin(Request({"type": "http", "headers": []}), "", settings, service)
        is service.principal
    )

    service.principal = None
    legacy = auth_api.require_admin(
        Request({"type": "http", "headers": []}),
        "capability-admin-secret",
        settings,
        service,
    )
    assert legacy.role is UserRole.ADMIN
    assert legacy.credential_kind == "legacy_api_key"


def test_access_context_endpoint_returns_only_safe_authorization_projection() -> None:
    principal = _principal(user_id="admin-1", role=UserRole.ADMIN)
    context = _context("identity.user.read", "system.runtime.read")
    app.dependency_overrides[auth_api.require_authenticated] = lambda: principal
    app.dependency_overrides[auth_api.get_authorization_context] = lambda: context
    try:
        response = TestClient(app).get("/api/auth/me/access-context")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    payload = response.json()
    assert payload["user_id"] == "admin-1"
    assert payload["status"] == "ACTIVE"
    assert payload["roles"] == [{"key": "admin", "name": "管理员", "type": "BUILTIN"}]
    assert set(payload["capabilities"]) == {
        "identity.user.read",
        "system.runtime.read",
    }
    assert payload["authorization_revision"] == 17
    assert not ({"password_hash", "token", "session_id", "resources"} & set(payload))


class _ReachedIdentityHandler:
    def __getattr__(self, _name: str):
        def reached(*_args, **_kwargs):
            raise RuntimeError("identity handler reached")

        return reached


@pytest.mark.parametrize(
    ("method", "path", "payload", "required_capability"),
    [
        ("get", "/api/admin/users", None, "identity.user.read"),
        (
            "post",
            "/api/admin/users",
            {
                "username": "created-user",
                "display_name": "Created User",
                "password": "Created-password-2026",
                "role": "viewer",
            },
            "identity.user.create",
        ),
        ("patch", "/api/admin/users/user-1", {"display_name": "Updated"}, "identity.user.edit"),
        (
            "post",
            "/api/admin/users/user-1/reset-password",
            {"new_password": "Reset-password-2026"},
            "identity.user.reset_password",
        ),
        (
            "post",
            "/api/admin/users/user-1/deactivate",
            {"reason": "security review"},
            "identity.user.deactivate",
        ),
        (
            "post",
            "/api/admin/users/user-1/reactivate",
            {"reason": "review complete"},
            "identity.user.reactivate",
        ),
        (
            "post",
            "/api/admin/users/user-1/archive",
            {"reason": "employment ended"},
            "identity.user.archive",
        ),
        (
            "post",
            "/api/admin/users/user-1/restore",
            {"reason": "record restored"},
            "identity.user.restore",
        ),
        (
            "delete",
            "/api/admin/users/user-1",
            {"reason": "created by mistake", "username_confirmation": "user-1"},
            "identity.user.purge",
        ),
    ],
)
def test_people_endpoints_use_their_own_capability_guard(
    method: str,
    path: str,
    payload: dict[str, str] | None,
    required_capability: str,
) -> None:
    principal = _principal(user_id="admin-1", role=UserRole.ADMIN)
    authorization = _StaticAuthorization(_context(required_capability))
    service = _ReachedIdentityHandler()
    service.authorization = authorization
    service.authenticate = lambda _token: principal
    app.dependency_overrides[auth_api.get_identity_service] = lambda: service
    app.dependency_overrides[auth_api.require_authenticated_or_api_key] = lambda: principal
    app.dependency_overrides[auth_api.require_admin] = lambda: principal
    client = TestClient(app, raise_server_exceptions=False)
    try:
        allowed = client.request(method, path, json=payload)
        authorization.context = _context("knowledge.query.execute")
        denied = client.request(method, path, json=payload)
    finally:
        app.dependency_overrides.clear()

    assert allowed.status_code == 500
    assert denied.status_code == 403
    assert denied.json()["detail"]["code"] == "CAPABILITY_DENIED"
    assert denied.json()["detail"]["required_capability"] == required_capability


def _identity_service(database_url: str) -> IdentityService:
    engine = make_engine(database_url)
    init_db(engine)
    return IdentityService(IdentityStore(make_session_factory(engine)), session_ttl_seconds=3600)


def test_role_and_status_changes_advance_authorization_revision(tmp_path: Path) -> None:
    service = _identity_service(f"sqlite:///{(tmp_path / 'revision.db').as_posix()}")
    service.bootstrap_admin(
        username="admin",
        display_name="Admin",
        password="Admin-password-2026",
    )
    actor = service.login("admin", "Admin-password-2026").principal
    user = service.create_user(
        actor=actor,
        username="subject",
        display_name="Subject",
        password="Subject-password-2026",
        role=UserRole.VIEWER,
    )
    initial = service.store.get_authorization_revision()

    service.update_user(actor=actor, user_id=user.user_id, role=UserRole.ANALYST)
    after_role = service.store.get_authorization_revision()
    service.deactivate_user(actor=actor, user_id=user.user_id, reason="security review")
    after_status = service.store.get_authorization_revision()

    assert initial >= 1
    assert after_role > initial
    assert after_status > after_role
    actions = [item.action for item in service.store.list_activity(user.user_id)]
    assert "USER_ROLE_CHANGED" in actions
    assert "USER_DEACTIVATED" in actions


def test_concurrent_role_downgrades_cannot_remove_every_platform_manager(tmp_path: Path) -> None:
    service = _identity_service(f"sqlite:///{(tmp_path / 'role-race.db').as_posix()}")
    admin_a = service.bootstrap_admin(
        username="admin-a",
        display_name="Admin A",
        password="Admin-a-password-2026",
    )
    principal_a = service.login("admin-a", "Admin-a-password-2026").principal
    admin_b = service.create_user(
        actor=principal_a,
        username="admin-b",
        display_name="Admin B",
        password="Admin-b-password-2026",
        role=UserRole.ADMIN,
    )
    principal_b = service.login("admin-b", "Admin-b-password-2026").principal

    def downgrade(actor: IdentityPrincipal, target_id: str) -> str:
        try:
            service.update_user(actor=actor, user_id=target_id, role=UserRole.VIEWER)
            return "updated"
        except (LastAdminRequired, AdministratorRequired):
            return "protected"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(
                lambda args: downgrade(*args),
                ((principal_a, admin_b.user_id), (principal_b, admin_a.user_id)),
            )
        )

    assert results.count("updated") == 1
    assert results.count("protected") == 1
    assert service.store.count_active_admins() == 1
    changed = [
        item
        for user_id in (admin_a.user_id, admin_b.user_id)
        for item in service.store.list_activity(user_id)
        if item.action == "USER_ROLE_CHANGED"
    ]
    assert len(changed) == 1
