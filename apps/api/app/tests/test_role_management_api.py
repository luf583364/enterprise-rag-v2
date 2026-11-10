from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app.api.auth import get_identity_service
from app.application.access.identity_service import IdentityService
from app.core.config import Settings, get_settings
from app.domain.authorization.capabilities import CAPABILITY_CATALOG
from app.domain.identity.models import UserRole
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.identity_store import IdentityStore
from app.main import app


def _service() -> IdentityService:
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    service = IdentityService(IdentityStore(make_session_factory(engine)))
    service.bootstrap_admin(
        username="admin",
        display_name="系统管理员",
        password="Admin-password-2026",
    )
    return service


def _client(service: IdentityService) -> TestClient:
    app.dependency_overrides[get_identity_service] = lambda: service
    app.dependency_overrides[get_settings] = lambda: Settings(
        app_env="test",
        auth_cookie_secure=False,
        _env_file=None,
    )
    return TestClient(app)


def _login_admin(client: TestClient) -> None:
    response = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "Admin-password-2026"},
    )
    assert response.status_code == 200


def test_role_control_plane_supports_custom_role_multi_role_union_and_revision() -> None:
    service = _service()
    client = _client(service)
    try:
        _login_admin(client)
        catalog = client.get("/api/admin/capabilities")
        assert catalog.status_code == 200
        assert {item["key"] for item in catalog.json()} == {
            capability.key for capability in CAPABILITY_CATALOG
        }

        before_revision = service.store.roles.get_authorization_revision()
        created = client.post(
            "/api/admin/roles",
            json={
                "key": "custom.report.manager",
                "name": "报告管理员",
                "description": "受控报告生成角色",
                "capability_keys": ["report.generate"],
                "reason": "建立报告管理职责",
            },
        )
        assert created.status_code == 201, created.text
        role = created.json()
        assert role["type"] == "CUSTOM"
        assert role["capability_count"] == 1
        assert role["version"] == 2
        assert service.store.roles.get_authorization_revision() == before_revision + 1

        admin = service.login("admin", "Admin-password-2026").principal
        viewer = service.create_user(
            actor=admin,
            username="viewer",
            display_name="只读用户",
            password="Viewer-password-2026",
            role=UserRole.VIEWER,
        )
        assignment_now = datetime.now(UTC)
        assigned = client.post(
            f"/api/admin/users/{viewer.user_id}/roles",
            json={
                "role_id": role["id"],
                "expected_role_version": role["version"],
                "valid_from": (assignment_now - timedelta(minutes=1)).isoformat(),
                "valid_until": (assignment_now + timedelta(days=1)).isoformat(),
                "reason": "增加报告生成职责",
            },
        )
        assert assigned.status_code == 201, assigned.text

        members = client.get(f"/api/admin/roles/{role['id']}/users")
        assert members.status_code == 200, members.text
        assert members.json()["total"] == 1
        member_assignment = members.json()["items"][0]["assignment"]
        assert member_assignment["effective"] is True
        persisted_start = datetime.fromisoformat(
            member_assignment["valid_from"].replace("Z", "+00:00")
        )
        persisted_end = datetime.fromisoformat(
            member_assignment["valid_until"].replace("Z", "+00:00")
        )
        assert persisted_start.utcoffset() == timedelta(0)
        assert persisted_end.utcoffset() == timedelta(0)

        overview = client.get(f"/api/admin/users/{viewer.user_id}/roles")
        assert overview.status_code == 200
        body = overview.json()
        assert {item["key"] for item in body["roles"]} == {
            "viewer",
            "custom.report.manager",
        }
        assert set(body["capabilities"]) == {
            "knowledge.query.execute",
            "knowledge.kb.read",
            "network.external_model.use",
            "report.read",
            "report.export",
            "report.generate",
        }
        assert body["compatibility_role"] == "viewer"

        resolved = service.authorization.resolve(
            service.login("viewer", "Viewer-password-2026").principal
        )
        assert set(resolved.role_keys) == {"viewer", "custom.report.manager"}
        assert "report.generate" in resolved.capability_keys

        preview = client.post(
            f"/api/admin/users/{viewer.user_id}/roles/{role['id']}/change-preview",
            json={"action": "REVOKE"},
        )
        assert preview.status_code == 200, preview.text
        assert preview.json()["allowed"] is True
        assert preview.json()["removed_capabilities"] == ["report.generate"]

        revoked = client.request(
            "DELETE",
            f"/api/admin/users/{viewer.user_id}/roles/{role['id']}",
            json={
                "expected_role_version": role["version"],
                "reason": "remove completed report responsibility",
            },
        )
        assert revoked.status_code == 200, revoked.text
        assert client.get(f"/api/admin/roles/{role['id']}/users").json()["total"] == 0
        remaining = client.get(f"/api/admin/users/{viewer.user_id}/roles").json()
        assert {item["key"] for item in remaining["roles"]} == {"viewer"}
    finally:
        app.dependency_overrides.clear()


def test_builtin_capabilities_are_read_only_and_stale_role_version_conflicts() -> None:
    service = _service()
    client = _client(service)
    try:
        _login_admin(client)
        admin_role = next(
            item
            for item in client.get("/api/admin/roles").json()["items"]
            if item["key"] == "admin"
        )
        denied = client.put(
            f"/api/admin/roles/{admin_role['id']}/capabilities",
            json={
                "capability_keys": ["system.platform.manage"],
                "expected_version": admin_role["version"],
                "reason": "尝试修改内置角色",
            },
        )
        assert denied.status_code == 409
        assert denied.json()["detail"]["code"] == "BUILTIN_ROLE_CAPABILITIES_READ_ONLY"

        custom = client.post(
            "/api/admin/roles",
            json={
                "key": "custom.audit.reader",
                "name": "审计查看员",
                "description": "",
                "capability_keys": [],
                "reason": "建立审计查看职责",
            },
        ).json()
        updated = client.patch(
            f"/api/admin/roles/{custom['id']}",
            json={
                "name": "审计阅读员",
                "expected_version": custom["version"],
                "reason": "调整展示名称",
            },
        )
        assert updated.status_code == 200
        stale = client.patch(
            f"/api/admin/roles/{custom['id']}",
            json={
                "description": "过期写入",
                "expected_version": custom["version"],
                "reason": "模拟并发覆盖",
            },
        )
        assert stale.status_code == 409
        assert stale.json()["detail"]["code"] == "ROLE_VERSION_CONFLICT"
        assert stale.json()["detail"]["current_version"] == updated.json()["version"]
    finally:
        app.dependency_overrides.clear()


def test_preview_is_read_only_and_viewer_cannot_call_role_admin_api() -> None:
    service = _service()
    admin = service.login("admin", "Admin-password-2026").principal
    viewer = service.create_user(
        actor=admin,
        username="viewer",
        display_name="只读用户",
        password="Viewer-password-2026",
        role=UserRole.VIEWER,
    )
    client = _client(service)
    try:
        _login_admin(client)
        admin_role = next(
            item
            for item in client.get("/api/admin/roles").json()["items"]
            if item["key"] == "admin"
        )
        revision = service.store.roles.get_authorization_revision()
        preview = client.post(
            f"/api/admin/roles/{admin_role['id']}/change-preview",
            json={"action": "SET_CAPABILITIES", "capability_keys": []},
        )
        assert preview.status_code == 200
        assert preview.json()["allowed"] is False
        assert preview.json()["blockers"][0]["code"] == "LAST_PLATFORM_MANAGER"
        assert service.store.roles.get_authorization_revision() == revision

        client.post("/api/auth/logout")
        login = client.post(
            "/api/auth/login",
            json={"username": viewer.username, "password": "Viewer-password-2026"},
        )
        assert login.status_code == 200
        assert client.get("/api/admin/roles").status_code == 403
        assert client.get("/api/admin/capabilities").status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_preview_blocks_revoking_a_users_last_builtin_base_role() -> None:
    service = _service()
    admin = service.login("admin", "Admin-password-2026").principal
    viewer = service.create_user(
        actor=admin,
        username="preview-base-role-user",
        display_name="Preview Base Role User",
        password="Viewer-password-2026",
        role=UserRole.VIEWER,
    )
    client = _client(service)
    try:
        _login_admin(client)
        viewer_role = next(
            item
            for item in client.get("/api/admin/roles").json()["items"]
            if item["key"] == "viewer"
        )

        preview = client.post(
            f"/api/admin/users/{viewer.user_id}/roles/{viewer_role['id']}/change-preview",
            json={"action": "REVOKE"},
        )

        assert preview.status_code == 200, preview.text
        assert preview.json()["allowed"] is False
        assert preview.json()["added_capabilities"] == []
        assert preview.json()["removed_capabilities"]
        assert preview.json()["blockers"] == [
            {
                "code": "BUILTIN_BASE_ROLE_REQUIRED",
                "message": "each user requires one non-expiring effective builtin base role",
            }
        ]
    finally:
        app.dependency_overrides.clear()
