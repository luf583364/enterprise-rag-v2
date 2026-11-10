from fastapi.testclient import TestClient

from app.api.auth import get_identity_service
from app.api.departments import get_department_membership_service
from app.application.access.department_membership_service import DepartmentMembershipService
from app.application.access.identity_service import IdentityService
from app.core.config import Settings, get_settings
from app.domain.identity.models import UserRole
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.department_membership_store import DepartmentMembershipStore
from app.infrastructure.persistence.identity_store import IdentityStore
from app.main import app


def _stack() -> tuple[IdentityService, DepartmentMembershipService]:
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    sessions = make_session_factory(engine)
    identities = IdentityService(IdentityStore(sessions), session_ttl_seconds=3600)
    identities.bootstrap_admin(
        username="admin",
        display_name="系统管理员",
        password="Admin-password-2026",
    )
    return identities, DepartmentMembershipService(DepartmentMembershipStore(sessions))


def _client(
    identities: IdentityService,
    departments: DepartmentMembershipService,
    *,
    api_key: str = "",
) -> TestClient:
    app.dependency_overrides[get_identity_service] = lambda: identities
    app.dependency_overrides[get_department_membership_service] = lambda: departments
    app.dependency_overrides[get_settings] = lambda: Settings(
        app_env="test",
        auth_cookie_secure=False,
        auth_session_ttl_seconds=3600,
        api_key=api_key,
        _env_file=None,
    )
    return TestClient(app, headers={"Origin": "http://testserver"})


def _login_admin(client: TestClient) -> None:
    response = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "Admin-password-2026"},
    )
    assert response.status_code == 200


def test_admin_creates_department_and_assigns_primary_department() -> None:
    identities, departments = _stack()
    client = _client(identities, departments)
    try:
        _login_admin(client)
        created = client.post(
            "/api/admin/departments",
            json={
                "department_code": "HR",
                "display_name": "人力资源部",
                "status": "ACTIVE",
            },
        )
        assert created.status_code == 201
        department = created.json()
        assert department["department_code"] == "hr"
        assert department["revision"] == 0

        user = identities.create_user(
            actor=identities.login("admin", "Admin-password-2026").principal,
            username="analyst",
            display_name="人事分析员",
            password="Analyst-password-2026",
            role=UserRole.ANALYST,
        )
        assigned = client.put(
            f"/api/admin/users/{user.user_id}/primary-department",
            json={"department_id": department["department_id"]},
        )
        assert assigned.status_code == 200
        assert assigned.json()["primary_department"]["department_id"] == department["department_id"]

        principal = identities.login("analyst", "Analyst-password-2026").principal
        assert principal.primary_department is not None
        assert principal.primary_department.department_id == department["department_id"]
        assert principal.primary_department_id == department["department_id"]
        assert principal.department == "人力资源部"
    finally:
        app.dependency_overrides.clear()


def test_department_assignment_is_visible_to_an_existing_session_on_next_request() -> None:
    identities, departments = _stack()
    admin = identities.login("admin", "Admin-password-2026").principal
    user = identities.create_user(
        actor=admin,
        username="viewer",
        display_name="查看用户",
        password="Viewer-password-2026",
        role=UserRole.VIEWER,
    )
    viewer_login = identities.login("viewer", "Viewer-password-2026")
    client = _client(identities, departments)
    try:
        _login_admin(client)
        department = client.post(
            "/api/admin/departments",
            json={"department_code": "FIN", "display_name": "财务部"},
        ).json()
        response = client.put(
            f"/api/admin/users/{user.user_id}/primary-department",
            json={"department_id": department["department_id"]},
        )
        assert response.status_code == 200

        refreshed = identities.authenticate(viewer_login.token)
        assert refreshed is not None
        assert refreshed.primary_department is not None
        assert refreshed.primary_department.department_code == "fin"
        assert refreshed.primary_department_id == department["department_id"]
    finally:
        app.dependency_overrides.clear()


def test_user_cannot_self_report_or_change_department() -> None:
    identities, departments = _stack()
    client = _client(identities, departments)
    try:
        _login_admin(client)
        response = client.patch("/api/auth/me", json={"department": "伪造部门"})
        assert response.status_code == 422
        current = client.get("/api/auth/me")
        assert current.status_code == 200
        assert current.json()["primary_department"] is None
        assert current.json()["primary_department_id"] is None
        assert current.json()["department"] is None
    finally:
        app.dependency_overrides.clear()


def test_non_admin_cannot_manage_departments() -> None:
    identities, departments = _stack()
    admin = identities.login("admin", "Admin-password-2026").principal
    identities.create_user(
        actor=admin,
        username="viewer",
        display_name="查看用户",
        password="Viewer-password-2026",
        role=UserRole.VIEWER,
    )
    client = _client(identities, departments)
    try:
        client.post(
            "/api/auth/login",
            json={"username": "viewer", "password": "Viewer-password-2026"},
        )
        response = client.post(
            "/api/admin/departments",
            json={"department_code": "HR", "display_name": "人力资源部"},
        )
        assert response.status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_admin_can_clear_primary_department_without_blocking_login() -> None:
    identities, departments = _stack()
    admin = identities.login("admin", "Admin-password-2026").principal
    user = identities.create_user(
        actor=admin,
        username="analyst",
        display_name="分析用户",
        password="Analyst-password-2026",
        role=UserRole.ANALYST,
    )
    client = _client(identities, departments)
    try:
        _login_admin(client)
        department = client.post(
            "/api/admin/departments",
            json={"department_code": "SALES", "display_name": "销售部"},
        ).json()
        assert (
            client.put(
                f"/api/admin/users/{user.user_id}/primary-department",
                json={"department_id": department["department_id"]},
            ).status_code
            == 200
        )
        cleared = client.delete(f"/api/admin/users/{user.user_id}/primary-department")
        assert cleared.status_code == 200

        principal = identities.login("analyst", "Analyst-password-2026").principal
        assert principal.primary_department is None
        assert principal.department is None
    finally:
        app.dependency_overrides.clear()


def test_inactive_department_remains_visible_but_is_not_effective_for_session() -> None:
    identities, departments = _stack()
    admin = identities.login("admin", "Admin-password-2026").principal
    user = identities.create_user(
        actor=admin,
        username="inactive-department-user",
        display_name="Inactive department user",
        password="Analyst-password-2026",
        role=UserRole.ANALYST,
    )
    login = identities.login("inactive-department-user", "Analyst-password-2026")
    client = _client(identities, departments)
    try:
        _login_admin(client)
        department = client.post(
            "/api/admin/departments",
            json={"department_code": "OPS", "display_name": "Operations"},
        ).json()
        assert (
            client.put(
                f"/api/admin/users/{user.user_id}/primary-department",
                json={"department_id": department["department_id"]},
            ).status_code
            == 200
        )
        updated = client.patch(
            f"/api/admin/departments/{department['department_id']}",
            json={"expected_revision": 0, "status": "INACTIVE"},
        )
        assert updated.status_code == 200
        assert updated.json()["revision"] == 1

        stored = identities.get_user(user.user_id)
        assert stored.primary_department_id == department["department_id"]
        assert stored.primary_department is not None
        assert stored.primary_department.status.value == "INACTIVE"

        refreshed = identities.authenticate(login.token)
        assert refreshed is not None
        assert refreshed.primary_department_id is None
        assert refreshed.primary_department is None

        signed_in = client.post(
            "/api/auth/login",
            json={
                "username": "inactive-department-user",
                "password": "Analyst-password-2026",
            },
        )
        assert signed_in.status_code == 200
        current = client.get("/api/auth/me")
        assert current.status_code == 200
        assert current.json()["primary_department_id"] is None
        assert current.json()["primary_department"] is None

        _login_admin(client)
        admin_users = client.get("/api/admin/users")
        assert admin_users.status_code == 200
        listed = next(
            item for item in admin_users.json()["items"] if item["user_id"] == user.user_id
        )
        assert listed["primary_department_id"] == department["department_id"]
        assert listed["primary_department"]["status"] == "INACTIVE"
    finally:
        app.dependency_overrides.clear()


def test_deployment_api_key_cannot_manage_departments_or_memberships() -> None:
    identities, departments = _stack()
    client = _client(identities, departments, api_key="test-deployment-key")
    try:
        create = client.post(
            "/api/admin/departments",
            headers={"X-API-Key": "test-deployment-key"},
            json={"department_code": "HR", "display_name": "Human resources"},
        )
        assert create.status_code == 401

        assign = client.put(
            "/api/admin/users/not-a-user/primary-department",
            headers={"X-API-Key": "test-deployment-key"},
            json={"department_id": "not-a-department"},
        )
        assert assign.status_code == 401
        assert departments.store.list_departments() == ()
    finally:
        app.dependency_overrides.clear()


def test_admin_manages_secondary_membership_without_claiming_resource_access() -> None:
    identities, departments = _stack()
    admin = identities.login("admin", "Admin-password-2026").principal
    user = identities.create_user(
        actor=admin,
        username="cross-functional-user",
        display_name="Cross functional user",
        password="Analyst-password-2026",
        role=UserRole.ANALYST,
    )
    client = _client(identities, departments)
    try:
        _login_admin(client)
        department = client.post(
            "/api/admin/departments",
            json={"department_code": "FIN", "display_name": "Finance"},
        ).json()
        created = client.post(
            f"/api/admin/users/{user.user_id}/memberships",
            json={
                "department_id": department["department_id"],
                "membership_type": "SECONDARY",
                "access_enabled": True,
                "assign_reason": "Cross-functional work",
            },
        )
        assert created.status_code == 201
        payload = created.json()
        assert payload["membership_type"] == "SECONDARY"
        assert payload["is_primary"] is False
        assert payload["access_enabled"] is True
        assert payload["department"]["department_id"] == department["department_id"]

        listed = client.get(f"/api/admin/users/{user.user_id}/memberships")
        assert listed.status_code == 200
        assert [item["membership_id"] for item in listed.json()] == [payload["membership_id"]]

        updated = client.patch(
            f"/api/admin/users/{user.user_id}/memberships/{payload['membership_id']}",
            json={
                "expected_revision": payload["revision"],
                "status": "INACTIVE",
                "assign_reason": "Project ended",
            },
        )
        assert updated.status_code == 200
        assert updated.json()["status"] == "INACTIVE"
    finally:
        app.dependency_overrides.clear()
