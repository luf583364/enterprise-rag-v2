from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.auth import get_identity_service, require_authenticated
from app.api.database_access import get_database_access_admin_service, router
from app.application.access.database_access_admin_service import DatabaseAccessAdminService
from app.application.access.effective_capability_service import (
    AuthorizationContext,
    EffectiveCapabilityService,
)
from app.core.flags import require_flag
from app.core.config import Settings, FeatureFlags, get_settings
from app.domain.agent_run.registry import SourceRegistration
from app.domain.identity.models import IdentityPrincipal, UserStatus
from app.tests.test_enterprise_resource_authorization import _stack, NOW


def _client(*, capability=True, flag=True, authenticated=True):
    _, identities, users, _, store, resolver = _stack()
    admin = users[0]
    sources = (
        SourceRegistration(
            source_id="sales_db",
            source_type="analytics",
            status="enabled",
            capabilities=frozenset({"governed_database_lookup"}),
        ),
    )
    service = DatabaseAccessAdminService(store, sources=sources)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_settings] = lambda: Settings(
        flags=FeatureFlags(enterprise_resource_authorization_v1=False, _env_file=None),
        _env_file=None,
    )
    if flag:
        app.dependency_overrides[require_flag("enterprise_resource_authorization_v1")] = lambda: (
            None
        )
    app.dependency_overrides[get_database_access_admin_service] = lambda: service
    authorization = EffectiveCapabilityService(identities)
    context = AuthorizationContext(
        actor_id=admin.user_id,
        actor_username=admin.username,
        user_status=UserStatus.ACTIVE,
        role_keys=("admin",),
        capability_keys=frozenset({"authorization.grant.read", "authorization.grant.manage"})
        if capability
        else frozenset(),
        authorization_revision=identities.roles.get_authorization_revision(),
    )
    app.dependency_overrides[get_identity_service] = lambda: SimpleNamespace(
        authorization=SimpleNamespace(
            resolve=lambda _principal: context,
            require=authorization.require,
        )
    )
    if authenticated:
        app.dependency_overrides[require_authenticated] = lambda: IdentityPrincipal(
            user_id=admin.user_id,
            username=admin.username,
            role=admin.role,
            credential_kind="auth_session",
            display_name=admin.display_name,
            email=None,
            department=None,
            must_change_password=False,
            session_id="test-session",
            expires_at=NOW + timedelta(days=365),
        )
    return TestClient(app), users, resolver


def test_admin_database_permission_endpoints_preserve_resource_and_revision():
    client, (admin, user, _), resolver = _client()
    with client:
        catalog = client.get("/api/admin/database-sources")
        assert catalog.status_code == 200
        assert catalog.json() == [
            {
                "source_id": "sales_db",
                "display_name": "sales_db",
                "status": "enabled",
                "source_kind": "query_connection",
                "capabilities": ["governed_database_lookup"],
            }
        ]
        response = client.post(
            "/api/admin/database-sources/sales_db/grants",
            json={
                "subject_type": "USER",
                "subject_id": user.user_id,
                "grant_reason": "Explicit order access",
                "valid_until": (NOW + timedelta(days=3)).isoformat(),
            },
        )
        assert response.status_code == 200, response.text
        grant = response.json()
        assert grant["resource_id"] == "sales_db"
        assert grant["resource_type"] == "DATABASE_SOURCE"
        assert "knowledge_base_id" not in grant
        assert resolver.resolve(actor_id=user.user_id, evaluated_at=NOW).database_source_ids() == (
            "sales_db",
        )
        listed = client.get("/api/admin/database-sources/sales_db/grants")
        assert listed.status_code == 200 and len(listed.json()) == 1
        stale = client.patch(
            f"/api/admin/database-sources/sales_db/grants/{grant['grant_id']}",
            json={"status": "REVOKED", "expected_revision": 999},
        )
        assert stale.status_code == 409
        revoked = client.patch(
            f"/api/admin/database-sources/sales_db/grants/{grant['grant_id']}",
            json={"status": "REVOKED", "expected_revision": grant["revision"]},
        )
        assert revoked.status_code == 200
        assert resolver.resolve(actor_id=user.user_id, evaluated_at=NOW).database_source_ids() == ()
        unknown = client.get("/api/admin/database-sources/client-database/grants")
        assert unknown.status_code == 422


def test_database_admin_requires_functional_permission_and_flag():
    client, _, _ = _client(capability=False)
    with client:
        assert client.get("/api/admin/database-sources").status_code == 403
    client, _, _ = _client(flag=False)
    with client:
        assert client.get("/api/admin/database-sources").status_code == 503


@pytest.mark.parametrize("expiry", [None, "2026-10-10T23:59:00"])
def test_database_personal_grant_rejects_missing_expiry_and_unzoned_time(expiry):
    client, (_, user, _), _ = _client()
    with client:
        payload = {
            "subject_type": "USER",
            "subject_id": user.user_id,
            "grant_reason": "Explicit order access",
        }
        if expiry is not None:
            payload["valid_until"] = expiry
        assert (
            client.post("/api/admin/database-sources/sales_db/grants", json=payload).status_code
            == 422
        )


@pytest.mark.parametrize("source_status", ["disabled", "draft"])
def test_disabled_database_keeps_history_revocable_but_cannot_add_or_reactivate(source_status):
    client, (_, user, _), _ = _client()
    with client:
        payload = {
            "subject_type": "USER",
            "subject_id": user.user_id,
            "grant_reason": "Explicit order access",
            "valid_until": (NOW + timedelta(days=3)).isoformat(),
        }
        grant = client.post("/api/admin/database-sources/sales_db/grants", json=payload).json()
        old_service = client.app.dependency_overrides[get_database_access_admin_service]()
        disabled_service = DatabaseAccessAdminService(
            old_service._store,
            sources=(
                SourceRegistration(
                    source_id="sales_db",
                    source_type="analytics",
                    status=source_status,
                    capabilities=frozenset({"governed_database_lookup"}),
                ),
            ),
        )
        client.app.dependency_overrides[get_database_access_admin_service] = lambda: (
            disabled_service
        )
        assert client.get("/api/admin/database-sources").json()[0]["status"] == source_status
        listed = client.get("/api/admin/database-sources/sales_db/grants")
        assert listed.status_code == 200 and listed.json()[0]["grant_id"] == grant["grant_id"]
        assert (
            client.post("/api/admin/database-sources/sales_db/grants", json=payload).status_code
            == 422
        )
        endpoint = f"/api/admin/database-sources/sales_db/grants/{grant['grant_id']}"
        assert (
            client.patch(
                endpoint, json={"status": "ACTIVE", "expected_revision": grant["revision"]}
            ).status_code
            == 422
        )
        revoked = client.patch(
            endpoint, json={"status": "REVOKED", "expected_revision": grant["revision"]}
        )
        assert revoked.status_code == 200 and revoked.json()["status"] == "REVOKED"
