from fastapi.testclient import TestClient

from app.api.auth import get_identity_service
from app.application.access.identity_service import IdentityService
from app.core.config import Settings, get_settings
from app.domain.identity.models import UserRole
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.identity_store import IdentityStore
from app.main import app


def _service() -> IdentityService:
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    service = IdentityService(IdentityStore(make_session_factory(engine)), session_ttl_seconds=3600)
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
        auth_session_ttl_seconds=3600,
        _env_file=None,
    )
    return TestClient(app, headers={"Origin": "http://testserver"})


def test_login_me_logout_use_httponly_cookie_and_never_return_password_hash():
    client = _client(_service())
    try:
        login = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "Admin-password-2026"},
        )
        assert login.status_code == 200
        assert login.json()["user"]["role"] == "admin"
        assert "password_hash" not in login.json()["user"]
        assert "Admin-password-2026" not in str(login.json())
        cookie = login.headers["set-cookie"].lower()
        assert "httponly" in cookie
        assert "samesite=lax" in cookie

        me = client.get("/api/auth/me")
        assert me.status_code == 200
        assert me.json()["username"] == "admin"

        logout = client.post("/api/auth/logout")
        assert logout.status_code == 200
        assert client.get("/api/auth/me").status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_login_failure_does_not_reveal_whether_username_exists():
    client = _client(_service())
    try:
        missing = client.post(
            "/api/auth/login",
            json={"username": "missing", "password": "Wrong-password-2026"},
        )
        wrong = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "Wrong-password-2026"},
        )

        assert missing.status_code == wrong.status_code == 401
        assert missing.json() == wrong.json()
    finally:
        app.dependency_overrides.clear()


def test_admin_user_crud_is_persistent_and_password_reset_revokes_target_session():
    service = _service()
    client = _client(service)
    try:
        client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "Admin-password-2026"},
        )
        created = client.post(
            "/api/admin/users",
            json={
                "username": "analyst",
                "display_name": "业务分析员",
                "password": "Analyst-password-2026",
                "role": "analyst",
            },
        )
        assert created.status_code == 201
        user_id = created.json()["user_id"]
        assert created.json()["department"] is None
        assert "password_hash" not in created.json()
        assert "Analyst-password-2026" not in str(created.json())

        updated = client.patch(
            f"/api/admin/users/{user_id}",
            json={"display_name": "经营分析员", "role": "viewer"},
        )
        assert updated.status_code == 200
        assert updated.json()["display_name"] == "经营分析员"
        assert updated.json()["role"] == "viewer"

        reset = client.post(
            f"/api/admin/users/{user_id}/reset-password",
            json={"new_password": "Reset-password-2026"},
        )
        assert reset.status_code == 200
        assert reset.json()["must_change_password"] is True

        users = client.get("/api/admin/users")
        assert users.status_code == 200
        assert {item["username"] for item in users.json()["items"]} == {"admin", "analyst"}

        deactivated = client.post(
            f"/api/admin/users/{user_id}/deactivate",
            json={"reason": "测试停用"},
        )
        assert deactivated.status_code == 200
        assert deactivated.json()["status"] == "DISABLED"
        assert deactivated.json()["is_active"] is False
    finally:
        app.dependency_overrides.clear()


def test_non_admin_cannot_manage_users():
    service = _service()
    admin = service.login("admin", "Admin-password-2026").principal
    service.create_user(
        actor=admin,
        username="viewer",
        display_name="只读用户",
        password="Viewer-password-2026",
        role=UserRole.VIEWER,
    )
    client = _client(service)
    try:
        client.post(
            "/api/auth/login",
            json={"username": "viewer", "password": "Viewer-password-2026"},
        )
        response = client.get("/api/admin/users")
        assert response.status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_me_exposes_stored_fields_the_principal_does_not_carry():
    service = _service()
    client = _client(service)
    try:
        client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "Admin-password-2026"},
        )
        body = client.get("/api/auth/me").json()

        # last_login_at/created_at live on the stored user, not the principal:
        # a principal-only projection would silently return null here.
        assert body["last_login_at"] is not None
        assert body["created_at"] is not None
        assert body["is_active"] is True
        assert "password_hash" not in body
    finally:
        app.dependency_overrides.clear()


def test_self_service_profile_edit_updates_only_the_allowed_fields():
    service = _service()
    client = _client(service)
    try:
        client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "Admin-password-2026"},
        )
        response = client.patch(
            "/api/auth/me",
            json={"display_name": "平台负责人", "email": "owner@dhe.com"},
        )

        assert response.status_code == 200
        assert response.json()["display_name"] == "平台负责人"
        assert response.json()["email"] == "owner@dhe.com"
        assert response.json()["department"] is None
        assert client.get("/api/auth/me").json()["display_name"] == "平台负责人"
        rejected = client.patch("/api/auth/me", json={"department": "技术部"})
        assert rejected.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_self_service_profile_edit_cannot_escalate_role_or_reactivate():
    service = _service()
    admin = service.login("admin", "Admin-password-2026").principal
    service.create_user(
        actor=admin,
        username="viewer",
        display_name="只读用户",
        password="Viewer-password-2026",
        role=UserRole.VIEWER,
    )
    client = _client(service)
    try:
        client.post(
            "/api/auth/login",
            json={"username": "viewer", "password": "Viewer-password-2026"},
        )
        response = client.patch(
            "/api/auth/me",
            json={"display_name": "提权尝试", "role": "admin", "is_active": True},
        )

        # role/is_active are not part of the self-service schema, so they are
        # dropped rather than applied — the viewer must stay a viewer.
        assert response.status_code == 200
        assert response.json()["role"] == "viewer"
        assert client.get("/api/auth/me").json()["role"] == "viewer"
    finally:
        app.dependency_overrides.clear()


def test_self_service_profile_edit_rejects_an_empty_payload():
    service = _service()
    client = _client(service)
    try:
        client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "Admin-password-2026"},
        )
        assert client.patch("/api/auth/me", json={}).status_code == 400
    finally:
        app.dependency_overrides.clear()


def test_self_service_profile_edit_requires_authentication():
    service = _service()
    client = _client(service)
    try:
        assert client.patch("/api/auth/me", json={"display_name": "x"}).status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_session_list_marks_the_current_session_and_hides_the_token_digest():
    service = _service()
    client = _client(service)
    try:
        client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "Admin-password-2026"},
        )
        response = client.get("/api/auth/me/sessions")

        assert response.status_code == 200
        sessions = response.json()
        assert len(sessions) == 1
        assert sessions[0]["is_current"] is True
        assert sessions[0]["last_seen_at"] is not None
        # The SHA-256 digest is server-side only and must never be projected.
        assert "token_hash" not in sessions[0]
    finally:
        app.dependency_overrides.clear()


def test_revoking_another_users_session_is_not_found_rather_than_effective():
    service = _service()
    admin = service.login("admin", "Admin-password-2026").principal
    service.create_user(
        actor=admin,
        username="viewer",
        display_name="只读用户",
        password="Viewer-password-2026",
        role=UserRole.VIEWER,
    )
    victim = service.login("viewer", "Viewer-password-2026")
    client = _client(service)
    try:
        client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "Admin-password-2026"},
        )
        response = client.delete(f"/api/auth/me/sessions/{victim.principal.session_id}")

        assert response.status_code == 404
        # The victim's session must still authenticate — the call was rejected,
        # not silently applied to somebody else's row.
        assert service.authenticate(victim.token) is not None
    finally:
        app.dependency_overrides.clear()


def test_revoke_other_sessions_keeps_the_caller_signed_in():
    service = _service()
    stale = service.login("admin", "Admin-password-2026")
    client = _client(service)
    try:
        client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "Admin-password-2026"},
        )
        response = client.post("/api/auth/me/sessions/revoke-others")

        assert response.status_code == 200
        assert response.json()["revoked"] == 1
        assert service.authenticate(stale.token) is None
        assert client.get("/api/auth/me").status_code == 200
        assert len(client.get("/api/auth/me/sessions").json()) == 1
    finally:
        app.dependency_overrides.clear()


def test_revoking_the_current_session_signs_the_caller_out():
    service = _service()
    client = _client(service)
    try:
        client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "Admin-password-2026"},
        )
        current = client.get("/api/auth/me/sessions").json()[0]["session_id"]

        assert client.delete(f"/api/auth/me/sessions/{current}").status_code == 200
        assert client.get("/api/auth/me").status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_preferences_return_defaults_before_anything_is_saved():
    service = _service()
    client = _client(service)
    try:
        client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "Admin-password-2026"},
        )
        body = client.get("/api/auth/me/preferences").json()

        # No row exists yet; defaults must match what the user already gets.
        assert body == {
            "default_kb_id": None,
            "page_size": 20,
            "streaming_output": True,
            "updated_at": None,
        }
    finally:
        app.dependency_overrides.clear()


def test_preferences_round_trip_and_partial_update_keeps_other_fields():
    service = _service()
    client = _client(service)
    try:
        client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "Admin-password-2026"},
        )
        saved = client.put(
            "/api/auth/me/preferences",
            json={"default_kb_id": "kb_default", "page_size": 50, "streaming_output": False},
        )
        assert saved.status_code == 200
        assert saved.json()["page_size"] == 50
        assert saved.json()["updated_at"] is not None

        partial = client.put("/api/auth/me/preferences", json={"page_size": 10})
        assert partial.json()["page_size"] == 10
        assert partial.json()["default_kb_id"] == "kb_default"
        assert partial.json()["streaming_output"] is False

        assert client.get("/api/auth/me/preferences").json()["page_size"] == 10
    finally:
        app.dependency_overrides.clear()


def test_preferences_reject_out_of_range_page_size_and_empty_payload():
    service = _service()
    client = _client(service)
    try:
        client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "Admin-password-2026"},
        )
        assert client.put("/api/auth/me/preferences", json={"page_size": 0}).status_code == 422
        assert client.put("/api/auth/me/preferences", json={"page_size": 500}).status_code == 422
        assert client.put("/api/auth/me/preferences", json={}).status_code == 400
    finally:
        app.dependency_overrides.clear()


def test_preferences_are_scoped_per_user():
    service = _service()
    admin = service.login("admin", "Admin-password-2026").principal
    service.create_user(
        actor=admin,
        username="viewer",
        display_name="只读用户",
        password="Viewer-password-2026",
        role=UserRole.VIEWER,
    )
    client = _client(service)
    try:
        client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "Admin-password-2026"},
        )
        client.put("/api/auth/me/preferences", json={"page_size": 100})
        client.post("/api/auth/logout")

        client.post(
            "/api/auth/login",
            json={"username": "viewer", "password": "Viewer-password-2026"},
        )
        # The viewer must see their own defaults, not the admin's saved row.
        assert client.get("/api/auth/me/preferences").json()["page_size"] == 20
    finally:
        app.dependency_overrides.clear()


def test_preferences_require_authentication():
    service = _service()
    client = _client(service)
    try:
        assert client.get("/api/auth/me/preferences").status_code == 401
        assert client.put("/api/auth/me/preferences", json={"page_size": 10}).status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_activity_records_login_and_never_stores_the_password():
    service = _service()
    client = _client(service)
    try:
        client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "Admin-password-2026"},
        )
        entries = client.get("/api/auth/me/activity").json()

        assert len(entries) == 2
        assert [item["action"] for item in entries] == ["login", "USER_ROLE_ASSIGNED"]
        assert entries[0]["outcome"] == "ok"
        assert entries[0]["module"] == "用户认证"
        assert "Admin-password-2026" not in str(entries)
    finally:
        app.dependency_overrides.clear()


def test_activity_records_a_failed_sign_in_against_the_attempted_account():
    service = _service()
    client = _client(service)
    try:
        client.post("/api/auth/login", json={"username": "admin", "password": "wrong-password"})
        client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "Admin-password-2026"},
        )
        entries = client.get("/api/auth/me/activity").json()

        denied = [item for item in entries if item["outcome"] == "denied"]
        assert len(denied) == 1
        assert denied[0]["action"] == "login"
        assert "wrong-password" not in str(entries)
    finally:
        app.dependency_overrides.clear()


def test_activity_records_profile_and_preference_changes_with_field_names_only():
    service = _service()
    client = _client(service)
    try:
        client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "Admin-password-2026"},
        )
        client.patch("/api/auth/me", json={"display_name": "平台负责人"})
        client.put("/api/auth/me/preferences", json={"page_size": 50})
        entries = client.get("/api/auth/me/activity").json()
        actions = [item["action"] for item in entries]

        assert "profile_update" in actions
        assert "preference_update" in actions
        # The trail names the changed fields, not the values.
        profile = next(item for item in entries if item["action"] == "profile_update")
        assert "display_name" in profile["detail"]
        assert "平台负责人" not in profile["detail"]
    finally:
        app.dependency_overrides.clear()


def test_activity_is_scoped_to_the_signed_in_user():
    service = _service()
    admin = service.login("admin", "Admin-password-2026").principal
    service.create_user(
        actor=admin,
        username="viewer",
        display_name="只读用户",
        password="Viewer-password-2026",
        role=UserRole.VIEWER,
    )
    client = _client(service)
    try:
        client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "Admin-password-2026"},
        )
        client.patch("/api/auth/me", json={"display_name": "管理员改名"})
        client.post("/api/auth/logout")

        client.post(
            "/api/auth/login",
            json={"username": "viewer", "password": "Viewer-password-2026"},
        )
        entries = client.get("/api/auth/me/activity").json()

        # Only the viewer's own login — never the admin's rename.
        assert [item["action"] for item in entries] == ["login", "USER_ROLE_ASSIGNED"]
    finally:
        app.dependency_overrides.clear()


def test_activity_requires_authentication():
    service = _service()
    client = _client(service)
    try:
        assert client.get("/api/auth/me/activity").status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_profile_fields_default_and_round_trip_through_self_service():
    service = _service()
    client = _client(service)
    try:
        client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "Admin-password-2026"},
        )
        defaults = client.get("/api/auth/me").json()
        assert defaults["phone"] is None
        assert defaults["position"] is None
        assert defaults["timezone"] == "Asia/Shanghai"
        assert defaults["language"] == "zh-CN"

        saved = client.patch(
            "/api/auth/me",
            json={
                "phone": "13800005678",
                "position": "平台负责人",
                "timezone": "UTC",
                "language": "en-US",
            },
        )
        assert saved.status_code == 200
        assert saved.json()["phone"] == "13800005678"
        assert saved.json()["position"] == "平台负责人"

        current = client.get("/api/auth/me").json()
        assert current["timezone"] == "UTC"
        assert current["language"] == "en-US"
    finally:
        app.dependency_overrides.clear()


def test_profile_fields_still_cannot_carry_a_privilege_change():
    service = _service()
    admin = service.login("admin", "Admin-password-2026").principal
    service.create_user(
        actor=admin,
        username="viewer",
        display_name="只读用户",
        password="Viewer-password-2026",
        role=UserRole.VIEWER,
    )
    client = _client(service)
    try:
        client.post(
            "/api/auth/login",
            json={"username": "viewer", "password": "Viewer-password-2026"},
        )
        response = client.patch(
            "/api/auth/me",
            json={"position": "管理员", "role": "admin"},
        )

        assert response.status_code == 200
        assert response.json()["position"] == "管理员"
        # A job title is just a string; it must not become a privilege.
        assert response.json()["role"] == "viewer"
    finally:
        app.dependency_overrides.clear()
