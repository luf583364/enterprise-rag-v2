from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.auth import get_identity_service
from app.application.access.identity_service import (
    AdministratorRequired,
    IdentityService,
    InvalidCredentials,
    LastAdminRequired,
    LifecycleTransitionForbidden,
    PurgeBlocked,
)
from app.core.config import Settings, get_settings
from app.domain.identity.models import UserRole, UserStatus
from app.infrastructure.persistence.db import (
    SessionFactory,
    init_db,
    make_engine,
    make_session_factory,
)
from app.infrastructure.persistence.identity_store import IdentityStore
from app.infrastructure.persistence.tables import KnowledgeBaseRow
from app.main import app


def _service_bundle(
    database_url: str = "sqlite:///:memory:",
) -> tuple[IdentityService, SessionFactory]:
    engine = make_engine(database_url)
    init_db(engine)
    sessions = make_session_factory(engine)
    service = IdentityService(IdentityStore(sessions), session_ttl_seconds=3600)
    service.bootstrap_admin(
        username="admin",
        display_name="系统管理员",
        password="Admin-password-2026",
    )
    return service, sessions


def _client(service: IdentityService) -> TestClient:
    app.dependency_overrides[get_identity_service] = lambda: service
    app.dependency_overrides[get_settings] = lambda: Settings(
        app_env="test",
        auth_cookie_secure=False,
        auth_session_ttl_seconds=3600,
        _env_file=None,
    )
    return TestClient(app)


def _create_user(
    service: IdentityService,
    *,
    username: str = "lifecycle-user",
    role: UserRole = UserRole.VIEWER,
):
    actor = service.login("admin", "Admin-password-2026").principal
    user = service.create_user(
        actor=actor,
        username=username,
        display_name=username,
        password="Lifecycle-password-2026",
        role=role,
    )
    return actor, user


def test_lifecycle_transitions_and_audit_are_centralized() -> None:
    service, _ = _service_bundle()
    actor, user = _create_user(service)

    disabled = service.deactivate_user(
        actor=actor,
        user_id=user.user_id,
        reason="临时离岗",
    )
    assert disabled.status is UserStatus.DISABLED
    assert disabled.is_active is False

    active = service.reactivate_user(actor=actor, user_id=user.user_id, reason="确认返岗")
    assert active.status is UserStatus.ACTIVE

    archived = service.archive_user(actor=actor, user_id=user.user_id, reason="人员离职")
    assert archived.status is UserStatus.ARCHIVED
    assert archived.is_active is False

    with pytest.raises(LifecycleTransitionForbidden) as invalid:
        service.reactivate_user(actor=actor, user_id=user.user_id, reason="绕过恢复")
    assert invalid.value.code == "INVALID_STATUS_TRANSITION"

    restored = service.restore_user(actor=actor, user_id=user.user_id, reason="撤销归档")
    assert restored.status is UserStatus.DISABLED
    assert restored.is_active is False

    actions = [item.action for item in service.store.list_activity(user.user_id)]
    assert actions == [
        "USER_RESTORED",
        "USER_ARCHIVED",
        "USER_REACTIVATED",
        "USER_DEACTIVATED",
        "USER_ROLE_ASSIGNED",
    ]


def test_disabled_archived_and_restored_accounts_cannot_use_old_or_new_credentials() -> None:
    service, _ = _service_bundle()
    actor, user = _create_user(service)
    old_login = service.login(user.username, "Lifecycle-password-2026")

    service.deactivate_user(actor=actor, user_id=user.user_id, reason="安全停用")
    assert service.authenticate(old_login.token) is None
    with pytest.raises(InvalidCredentials):
        service.login(user.username, "Lifecycle-password-2026")

    service.reactivate_user(actor=actor, user_id=user.user_id, reason="重新启用")
    replacement = service.login(user.username, "Lifecycle-password-2026")
    service.archive_user(actor=actor, user_id=user.user_id, reason="正式归档")
    assert service.authenticate(replacement.token) is None

    service.restore_user(actor=actor, user_id=user.user_id, reason="恢复到停用")
    with pytest.raises(InvalidCredentials):
        service.login(user.username, "Lifecycle-password-2026")
    service.reactivate_user(actor=actor, user_id=user.user_id, reason="管理员确认启用")
    assert service.login(user.username, "Lifecycle-password-2026").principal.user_id == user.user_id


def test_directory_defaults_exclude_archived_and_filter_with_server_pagination() -> None:
    service, _ = _service_bundle()
    client = _client(service)
    try:
        assert (
            client.post(
                "/api/auth/login",
                json={"username": "admin", "password": "Admin-password-2026"},
            ).status_code
            == 200
        )
        ids: list[str] = []
        for suffix in ("a", "b", "c"):
            response = client.post(
                "/api/admin/users",
                json={
                    "username": f"page-{suffix}",
                    "display_name": f"分页用户 {suffix}",
                    "password": "Lifecycle-password-2026",
                    "role": "viewer",
                },
            )
            ids.append(response.json()["user_id"])
        client.post(
            f"/api/admin/users/{ids[0]}/deactivate",
            json={"reason": "分页状态测试"},
        )
        client.post(
            f"/api/admin/users/{ids[1]}/archive",
            json={"reason": "默认隐藏测试"},
        )

        default = client.get("/api/admin/users?q=page-&page=1&page_size=1").json()
        assert default["total"] == 2
        assert len(default["items"]) == 1
        assert default["status_counts"] == {"active": 1, "disabled": 1, "archived": 1}

        archived = client.get("/api/admin/users?status=ARCHIVED&q=page-").json()
        assert archived["total"] == 1
        assert [item["user_id"] for item in archived["items"]] == [ids[1]]
        assert archived["items"][0]["actions"]["restore"]["allowed"] is True
    finally:
        app.dependency_overrides.clear()


def test_purge_is_fail_closed_for_status_login_audit_and_current_ownership() -> None:
    service, sessions = _service_bundle()
    actor, user = _create_user(service)

    active = service.check_purge_eligibility(actor=actor, user_id=user.user_id)
    assert {item.code for item in active.blockers} == {"NOT_ARCHIVED"}

    service.login(user.username, "Lifecycle-password-2026")
    service.record_activity(
        user_id=user.user_id,
        username=user.username,
        action="profile_update",
        module="个人中心",
        detail="测试真实使用足迹",
    )
    service.archive_user(actor=actor, user_id=user.user_id, reason="归档已使用账号")
    used = service.check_purge_eligibility(actor=actor, user_id=user.user_id)
    used_codes = {item.code for item in used.blockers}
    assert {"HAS_LOGIN_HISTORY", "HAS_AUTH_SESSION_HISTORY", "HAS_ACCOUNT_AUDIT"} <= used_codes

    _, owner = _create_user(service, username="kb-owner")
    service.archive_user(actor=actor, user_id=owner.user_id, reason="归档知识库所有者")
    with sessions.begin() as session:
        session.add(
            KnowledgeBaseRow(
                kb_id="owned-kb",
                name="Owned KB",
                owner_actor_id=owner.user_id,
                owner_display_name="Owner",
                collection_name="kb_owned",
                status="active",
                created_at="2026-08-21T00:00:00Z",
                updated_at="2026-08-21T00:00:00Z",
            )
        )
    ownership = service.check_purge_eligibility(actor=actor, user_id=owner.user_id)
    assert (
        next(item.count for item in ownership.blockers if item.code == "HAS_CURRENT_OWNERSHIP") == 1
    )

    with pytest.raises(PurgeBlocked):
        service.purge_user(
            actor=actor,
            user_id=owner.user_id,
            username_confirmation=owner.username,
            reason="不能绕过资格检查",
        )


def test_zero_footprint_archived_account_can_be_purged_with_minimal_tombstone() -> None:
    service, _ = _service_bundle()
    actor, user = _create_user(service, username="mistaken-account")
    service.archive_user(actor=actor, user_id=user.user_id, reason="误建账号")

    eligibility = service.check_purge_eligibility(actor=actor, user_id=user.user_id)
    assert eligibility.eligible is True
    result = service.purge_user(
        actor=actor,
        user_id=user.user_id,
        username_confirmation="MISTAKEN-ACCOUNT",
        reason="确认误建且无使用足迹",
    )

    assert service.store.get_user(user.user_id) is None
    audit = service.store.list_activity(user.user_id)
    assert [item.action for item in audit] == [
        "USER_PURGED",
        "USER_ROLE_REVOKED",
        "USER_ARCHIVED",
        "USER_ROLE_ASSIGNED",
    ]
    tombstone = audit[0]
    assert tombstone.activity_id == result.audit_activity_id
    assert tombstone.username.startswith("sha256:")
    assert tombstone.username != user.username
    assert tombstone.metadata and len(tombstone.metadata["username_sha256"]) == 64
    assert audit[1].username == tombstone.username
    assert audit[1].metadata and audit[1].metadata["purge_teardown"] is True


def test_delete_api_rechecks_eligibility_and_returns_structured_blockers() -> None:
    service, _ = _service_bundle()
    client = _client(service)
    try:
        client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "Admin-password-2026"},
        )
        created = client.post(
            "/api/admin/users",
            json={
                "username": "direct-delete",
                "display_name": "Direct Delete",
                "password": "Lifecycle-password-2026",
                "role": "viewer",
            },
        ).json()

        blocked = client.request(
            "DELETE",
            f"/api/admin/users/{created['user_id']}",
            json={"username_confirmation": "direct-delete", "reason": "绕过前置资格接口"},
        )
        assert blocked.status_code == 409
        assert blocked.json()["detail"]["code"] == "PURGE_BLOCKED"
        blockers = blocked.json()["detail"]["eligibility"]["blockers"]
        assert {item["code"] for item in blockers} == {"NOT_ARCHIVED"}
        admin = service.store.get_user_by_username("admin")
        assert admin is not None
        denied = next(
            item
            for item in service.store.list_activity(admin.user_id)
            if item.action == "USER_PURGE_DENIED"
        )
        assert denied.outcome == "denied"
        assert denied.metadata and denied.metadata["target_user_id"] == created["user_id"]

        client.post(
            f"/api/admin/users/{created['user_id']}/archive",
            json={"reason": "准备清除"},
        )
        viewer_role = next(
            item
            for item in client.get("/api/admin/roles").json()["items"]
            if item["key"] == "viewer"
        )
        revoked = client.request(
            "DELETE",
            f"/api/admin/users/{created['user_id']}/roles/{viewer_role['id']}",
            json={
                "expected_role_version": viewer_role["version"],
                "reason": "清除误建账号前撤销角色",
            },
        )
        assert revoked.status_code == 409
        assert revoked.json()["detail"]["code"] == "BUILTIN_BASE_ROLE_REQUIRED"
        purged = client.request(
            "DELETE",
            f"/api/admin/users/{created['user_id']}",
            json={"username_confirmation": "direct-delete", "reason": "确认误建"},
        )
        assert purged.status_code == 200
        assert purged.json()["purged"] is True
    finally:
        app.dependency_overrides.clear()


def test_non_admin_cannot_use_lifecycle_or_purge_endpoints() -> None:
    service, _ = _service_bundle()
    actor, viewer = _create_user(service, username="plain-viewer")
    target = service.create_user(
        actor=actor,
        username="target-viewer",
        display_name="Target",
        password="Lifecycle-password-2026",
        role=UserRole.VIEWER,
    )
    client = _client(service)
    try:
        client.post(
            "/api/auth/login",
            json={"username": viewer.username, "password": "Lifecycle-password-2026"},
        )
        assert (
            client.post(
                f"/api/admin/users/{target.user_id}/deactivate",
                json={"reason": "越权停用"},
            ).status_code
            == 403
        )
        assert client.get(f"/api/admin/users/{target.user_id}/purge-eligibility").status_code == 403
        assert (
            client.request(
                "DELETE",
                f"/api/admin/users/{target.user_id}",
                json={"username_confirmation": target.username, "reason": "越权清除"},
            ).status_code
            == 403
        )
    finally:
        app.dependency_overrides.clear()


def test_concurrent_cross_deactivation_cannot_remove_every_active_admin(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "identity-concurrency.db"
    service, _ = _service_bundle(f"sqlite:///{db_path.as_posix()}")
    admin_a = service.login("admin", "Admin-password-2026").principal
    admin_b_user = service.create_user(
        actor=admin_a,
        username="admin-b",
        display_name="管理员 B",
        password="Admin-b-password-2026",
        role=UserRole.ADMIN,
    )
    admin_b = service.login("admin-b", "Admin-b-password-2026").principal

    def deactivate(actor, user_id):
        try:
            return service.deactivate_user(actor=actor, user_id=user_id, reason="并发保护").status
        except (AdministratorRequired, LastAdminRequired) as exc:
            return type(exc)

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(
                lambda args: deactivate(*args),
                ((admin_a, admin_b_user.user_id), (admin_b, admin_a.user_id)),
            )
        )

    assert results.count(UserStatus.DISABLED) == 1
    assert service.store.count_active_admins() == 1
