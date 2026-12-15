from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.domain.authorization.roles import RoleStatus
from app.domain.identity.models import UserRole
from app.infrastructure.persistence.tables import RoleRow, UserActivityRow
from app.tests.test_role_management_api import _client, _login_admin, _service


@pytest.fixture
def workspace(monkeypatch):
    monkeypatch.setenv("FF_V2_ROLE_ARCHIVE_V1", "true")
    service = _service()
    client = _client(service)
    _login_admin(client)
    yield service, client
    from app.main import app

    app.dependency_overrides.clear()


def _custom(client, key="archive.test"):
    response = client.post(
        "/api/admin/roles",
        json={
            "key": key,
            "name": "Archive test",
            "capability_keys": ["report.generate"],
            "reason": "test lifecycle",
        },
    )
    assert response.status_code == 201, response.text
    role = response.json()
    response = client.post(f"/api/admin/roles/{role['id']}/deactivate", json=_payload(role))
    assert response.status_code == 200, response.text
    return response.json()


def _payload(role, **extra):
    return {"expected_version": role["version"], "reason": "test lifecycle", **extra}


def _archive(client, role):
    response = client.post(f"/api/admin/roles/{role['id']}/archive", json=_payload(role))
    assert response.status_code == 200, response.text
    return response.json()


def test_archive_restore_delete_keeps_audit_and_reserves_key(workspace):
    service, client = workspace
    role = _custom(client)
    revision = service.store.roles.get_authorization_revision()
    archived = _archive(client, role)
    assert archived["archived_at"] and archived["status"] == "DISABLED"
    assert archived["version"] == role["version"] + 1
    assert service.store.roles.get_authorization_revision() == revision + 1
    assert role["id"] not in {r["id"] for r in client.get("/api/admin/roles").json()["items"]}
    assert client.get("/api/admin/roles?archived=true").json()["items"][0]["id"] == role["id"]
    restored = client.post(f"/api/admin/roles/{role['id']}/restore", json=_payload(archived))
    assert restored.status_code == 200
    assert restored.json()["status"] == "DISABLED" and restored.json()["archived_at"] is None
    archived = _archive(client, restored.json())
    deleted = client.request(
        "DELETE", f"/api/admin/roles/{role['id']}", json=_payload(archived, confirm_key=role["key"])
    )
    assert deleted.status_code == 204, deleted.text
    assert client.get(f"/api/admin/roles/{role['id']}").status_code == 404
    assert client.get("/api/admin/roles?archived=true").json()["items"] == []
    with service.store.roles._sessions() as session:
        tombstone = session.get(RoleRow, role["id"])
        assert tombstone.deleted_at and tombstone.role_key == role["key"]
        actions = session.scalars(select(UserActivityRow.action)).all()
        assert {"ROLE_ARCHIVED", "ROLE_RESTORED", "ROLE_DELETED"} <= set(actions)
    response = client.post(
        "/api/admin/roles",
        json={
            "key": role["key"],
            "name": "Reuse",
            "capability_keys": [],
            "reason": "test key reuse",
        },
    )
    assert response.status_code == 409


@pytest.mark.parametrize("operation", ["archive", "restore", "delete"])
def test_feature_off_rejects_operations_and_does_not_reactivate_archives(
    workspace, monkeypatch, operation
):
    service, client = workspace
    archived = _archive(client, _custom(client))
    monkeypatch.setenv("FF_V2_ROLE_ARCHIVE_V1", "false")
    get_settings.cache_clear()
    path = f"/api/admin/roles/{archived['id']}" + (f"/{operation}" if operation != "delete" else "")
    payload = _payload(
        archived, **({"confirm_key": archived["key"]} if operation == "delete" else {})
    )
    response = client.request("DELETE" if operation == "delete" else "POST", path, json=payload)
    assert response.status_code == 404
    assert client.get("/api/admin/roles").json()["archive_enabled"] is False
    assert client.get("/api/admin/roles?archived=true").status_code == 404
    assert service.store.roles.get_role(archived["id"]).status is RoleStatus.DISABLED
    assert (
        client.post(
            f"/api/admin/roles/{archived['id']}/activate", json=_payload(archived)
        ).status_code
        == 409
    )


@pytest.mark.parametrize("mutation", ["activate", "capabilities", "edit", "assign"])
def test_archived_role_cannot_mutate_or_be_assigned(workspace, mutation):
    _, client = workspace
    role = _archive(client, _custom(client))
    path = f"/api/admin/roles/{role['id']}"
    if mutation == "activate":
        response = client.post(path + "/activate", json=_payload(role))
    elif mutation == "capabilities":
        response = client.put(path + "/capabilities", json=_payload(role, capability_keys=[]))
    elif mutation == "edit":
        response = client.patch(path, json=_payload(role, name="Changed"))
    else:
        service, _ = workspace
        admin = service.store.get_user_by_username("admin")
        response = client.post(
            f"/api/admin/users/{admin.user_id}/roles",
            json={
                "role_id": role["id"],
                "expected_role_version": role["version"],
                "reason": "test assignment",
            },
        )
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] in {"ROLE_ARCHIVED", "ROLE_DISABLED"}


def test_delete_requires_revoking_even_expired_assignments(workspace):
    service, client = workspace
    role = _custom(client)
    admin = service.store.get_user_by_username("admin")
    # Seed a historical expired assignment: it is ineffective but must still be explicitly revoked.
    now = datetime.now(UTC)
    with service.store.roles._serialized_write() as session:
        service.store.roles.assign_role_in_session(
            session,
            user_id=admin.user_id,
            role_id=role["id"],
            valid_from=now - timedelta(days=2),
            valid_until=now - timedelta(days=1),
            assigned_by=admin.user_id,
            reason="test expired member",
        )
    role = _archive(client, role)
    assert role["actions"]["delete"]["allowed"] is False
    response = client.request(
        "DELETE", f"/api/admin/roles/{role['id']}", json=_payload(role, confirm_key=role["key"])
    )
    assert response.status_code == 409 and response.json()["detail"]["code"] == "ROLE_HAS_MEMBERS"
    response = client.request(
        "DELETE",
        f"/api/admin/users/{admin.user_id}/roles/{role['id']}",
        json={"expected_role_version": role["version"], "reason": "revoke archived role"},
    )
    assert response.status_code == 200, response.text
    response = client.request(
        "DELETE", f"/api/admin/roles/{role['id']}", json=_payload(role, confirm_key=role["key"])
    )
    assert response.status_code == 204, response.text


@pytest.mark.parametrize("operation", ["archive", "restore", "delete"])
def test_builtin_roles_remain_protected(workspace, operation):
    _, client = workspace
    role = next(
        r for r in client.get("/api/admin/roles").json()["items"] if r["key"] == "super_admin"
    )
    path = f"/api/admin/roles/{role['id']}" + (f"/{operation}" if operation != "delete" else "")
    response = client.request(
        "DELETE" if operation == "delete" else "POST",
        path,
        json=_payload(role, **({"confirm_key": role["key"]} if operation == "delete" else {})),
    )
    assert response.status_code == 409 and response.json()["detail"]["code"] == "ROLE_PROTECTED"


def test_version_confirmation_and_archive_order_fail_closed(workspace):
    _, client = workspace
    role = _custom(client)
    response = client.request(
        "DELETE", f"/api/admin/roles/{role['id']}", json=_payload(role, confirm_key=role["key"])
    )
    assert response.status_code == 409 and response.json()["detail"]["code"] == "ROLE_NOT_ARCHIVED"
    archived = _archive(client, role)
    response = client.post(f"/api/admin/roles/{role['id']}/restore", json=_payload(role))
    assert (
        response.status_code == 409 and response.json()["detail"]["code"] == "ROLE_VERSION_CONFLICT"
    )

    response = client.request(
        "DELETE", f"/api/admin/roles/{role['id']}", json=_payload(archived, confirm_key="wrong")
    )
    assert (
        response.status_code == 409
        and response.json()["detail"]["code"] == "ROLE_DELETE_CONFIRMATION_REQUIRED"
    )


def test_lifecycle_rejects_blank_reasons_and_client_authority_fields(workspace):
    _, client = workspace
    role = _custom(client)
    path = f"/api/admin/roles/{role['id']}/archive"
    assert client.post(path, json=_payload(role, reason="   ")).status_code == 422
    assert client.post(path, json=_payload(role, actor_id="forged")).status_code == 422


@pytest.mark.parametrize("operation", ["archive", "restore", "delete"])
def test_lifecycle_requires_platform_capability(workspace, operation):
    service, client = workspace
    admin = service.login("admin", "Admin-password-2026").principal
    service.create_user(
        actor=admin,
        username="viewer",
        display_name="Viewer",
        password="Viewer-password-2026",
        role=UserRole.VIEWER,
    )
    role = _archive(client, _custom(client))
    assert (
        client.post(
            "/api/auth/login", json={"username": "viewer", "password": "Viewer-password-2026"}
        ).status_code
        == 200
    )
    path = f"/api/admin/roles/{role['id']}" + (f"/{operation}" if operation != "delete" else "")
    response = client.request(
        "DELETE" if operation == "delete" else "POST",
        path,
        json=_payload(role, **({"confirm_key": role["key"]} if operation == "delete" else {})),
    )
    assert response.status_code == 403


@pytest.mark.parametrize("operation", ["archive", "restore", "delete"])
def test_audit_failure_rolls_back_lifecycle(workspace, monkeypatch, operation):
    service, client = workspace
    role = _custom(client)
    if operation != "archive":
        role = _archive(client, role)
    before = service.store.roles.get_role(role["id"])
    revision = service.store.roles.get_authorization_revision()

    def fail(*args, **kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(service.store.roles, "_add_activity_in_session", fail)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        path = f"/api/admin/roles/{role['id']}" + (f"/{operation}" if operation != "delete" else "")
        client.request(
            "DELETE" if operation == "delete" else "POST",
            path,
            json=_payload(role, **({"confirm_key": role["key"]} if operation == "delete" else {})),
        )
    after = service.store.roles.get_role(role["id"])
    assert after.archived_at == before.archived_at and after.version == before.version
    assert after.deleted_at is None
    assert service.store.roles.get_authorization_revision() == revision


def test_active_custom_role_must_be_disabled_before_archiving(workspace):
    _, client = workspace
    role = _custom(client)
    active = client.post(f"/api/admin/roles/{role['id']}/activate", json=_payload(role)).json()
    response = client.post(f"/api/admin/roles/{role['id']}/archive", json=_payload(active))
    assert (
        response.status_code == 409 and response.json()["detail"]["code"] == "ROLE_MUST_BE_DISABLED"
    )


@pytest.mark.parametrize("operation", ["archive", "restore", "delete"])
def test_anonymous_lifecycle_requests_are_rejected(workspace, operation):
    _, client = workspace
    role = _archive(client, _custom(client))
    client.cookies.clear()
    path = f"/api/admin/roles/{role['id']}" + (f"/{operation}" if operation != "delete" else "")
    response = client.request(
        "DELETE" if operation == "delete" else "POST",
        path,
        json=_payload(role, **({"confirm_key": role["key"]} if operation == "delete" else {})),
    )
    assert response.status_code == 401
