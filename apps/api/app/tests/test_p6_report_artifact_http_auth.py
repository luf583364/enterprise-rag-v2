"""Real login/session/RBAC/owner HTTP chain; reviewed order source data is synthetic."""

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.auth import get_identity_service
from app.application.bootstrap.container import get_container
from app.application.access.database_query_access import DatabaseQueryAccessFactory
from app.application.reporting.goal_report_artifact_scope_checker import (
    CurrentGoalReportArtifactScopeChecker,
)
from app.application.access.identity_service import IdentityService
from app.core.app_config import DatabaseSlotConfig
from app.core.config import Settings, get_settings
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.identity.models import UserRole
from app.domain.knowledge_base.access_grants import GrantStatus, GrantSubjectType, ResourceType
from app.domain.query_routing.query_envelope import ActorContext
from app.infrastructure.observability.outbox import SqliteOutboxStore
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.identity_store import IdentityStore
from app.infrastructure.persistence.sqlite_knowledge_base_governance_store import (
    SqliteKnowledgeBaseGovernanceStore,
)
from app.infrastructure.persistence.sqlite_resource_authorization_store import (
    SqliteResourceAuthorizationStore,
)
from app.main import create_app
from app.tests.test_goal_report_html_artifact import report_case

PASSWORD = "Synthetic-test-password-2026"


class Forbidden:
    def __getattr__(self, name):
        raise AssertionError(f"report HTTP read must not call source operations: {name}")


def login(client, username):
    response = client.post("/api/auth/login", json={"username": username, "password": PASSWORD})
    assert response.status_code == 200, response.text
    assert "httponly" in response.headers["set-cookie"].lower()
    return response


@pytest.fixture
def http_case(tmp_path):
    # Both engines opened by report_case/IdentityStore target this one temporary SQLite.
    engine = make_engine(f"sqlite:///{tmp_path / 'goal-report.db'}")
    init_db(engine)
    sessions = make_session_factory(engine)
    identities = IdentityService(IdentityStore(sessions), session_ttl_seconds=3600)
    identities.bootstrap_admin(username="admin", display_name="Synthetic admin", password=PASSWORD)
    admin = identities.login("admin", PASSWORD).principal
    owner = identities.create_user(
        actor=admin,
        username="owner",
        display_name="Synthetic owner",
        password=PASSWORD,
        role=UserRole.VIEWER,
    )
    identities.create_user(
        actor=admin,
        username="other",
        display_name="Synthetic other",
        password=PASSWORD,
        role=UserRole.VIEWER,
    )
    role = identities.roles.create_role(
        actor=admin,
        key="custom.p6.report",
        name="Synthetic report",
        description="Synthetic test approval",
        capability_keys=("business.analytics.execute", "report.generate"),
        reason="Synthetic test approval",
    )
    assignment = identities.roles.assign_role(
        actor=admin,
        user_id=owner.user_id,
        role_id=role.role_id,
        valid_from=None,
        valid_until=None,
        expected_role_version=role.version,
        reason="Synthetic test approval",
    )
    governance = SqliteKnowledgeBaseGovernanceStore(
        sessions, canonical_organization_id="synthetic-org", database_source_ids=("sales_db",)
    )
    resource_grant = governance.upsert_grant(
        "sales_db",
        subject_type=GrantSubjectType.USER,
        subject_id=owner.user_id,
        actor_id=admin.user_id,
        resource_type=ResourceType.DATABASE_SOURCE,
        status=GrantStatus.ACTIVE,
        valid_until=datetime.now(UTC) + timedelta(days=1),
        grant_reason="Synthetic reviewed source approval",
    )
    resources = SqliteResourceAuthorizationStore(
        sessions,
        canonical_organization_id="synthetic-org",
        enterprise_resource_authorization_enabled=True,
        database_source_ids=("sales_db",),
    )
    settings = Settings(
        _env_file=None,
        app_env="test",
        auth_cookie_secure=False,
        auth_session_ttl_seconds=3600,
        api_key="synthetic-api-key",
    )
    container = SimpleNamespace(
        report_service=None, outbox=SqliteOutboxStore(sessions), release_id="synthetic"
    )
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_identity_service] = lambda: identities
    app.dependency_overrides[get_container] = lambda: container
    state = SimpleNamespace(now=datetime.now(UTC))
    factory = DatabaseQueryAccessFactory(
        catalog=None,
        identity_reader=identities.store,
        resource_reader=resources,
        clock=lambda: state.now,
    )
    with TestClient(app) as client:
        login(client, "owner")
        principal = identities.authenticate(client.cookies.get(settings.auth_cookie_name))
        actor = identities.authorization.resolve(principal)
        original = ActorContext(
            actor_id=principal.user_id,
            role=principal.role.value,
            authorization_revision=actor.authorization_revision,
            formal_role_keys=actor.role_keys,
            auth_session_id=principal.session_id,
            identity_version="identity.v1",
        )
        state.now = datetime.now(UTC)
        request, actual_actor, service, _, _, _, report_engine = asyncio.run(
            report_case(
                tmp_path,
                actor_context=original,
                access_factory=factory,
                authorization=actor,
                now=state.now,
            )
        )
        assert actual_actor == actor
        registry = AgentRunRegistry.model_validate(
            {
                "roles": {"viewer": {"capabilities": ["business_lookup", "report_generation"]}},
                "sources": [
                    {
                        "source_id": "sales_db",
                        "source_type": "analytics",
                        "status": "enabled",
                        "capabilities": ["governed_database_lookup"],
                    }
                ],
            }
        )
        checker = CurrentGoalReportArtifactScopeChecker(
            effective_capability_service=identities.authorization,
            identity_reader=identities.store,
            resource_reader=resources,
            runtime_snapshot_provider=SimpleNamespace(
                freeze=lambda _context: request.runtime_snapshot
            ),
            registry_provider=SimpleNamespace(snapshot=lambda _context: registry),
            snapshot_source=Forbidden(),
            document_reader=Forbidden(),
            catalog=factory.catalog,
            databases={
                "sales_db": DatabaseSlotConfig(
                    enabled=True,
                    driver="oracle+oracledb",
                    user="synthetic-user",
                    dsn="synthetic-dsn",
                )
            },
            clock=lambda: state.now,
        )
        service._goal_report_artifacts._checker = checker
        service._analytics = Forbidden()
        service._goal_report_artifacts._audit_sink = lambda _req, result, _actor: (
            container.outbox.enqueue(
                "audit", {"query_type": "goal_report_artifact", "outcome": result.outcome}
            )
        )
        result = service.create_goal_report_html(request, actor)
        assert result.outcome == "ready", result.reason_code
        container.report_service = service
        root = f"/api/reports/goal-artifacts/{result.artifact.report_snapshot_id}"
        state.urls = (root, f"{root}/preview", f"{root}/export?format=html")
        state.client, state.container, state.identities = client, container, identities
        state.settings, state.request, state.original = settings, request, original
        state.governance, state.resource_grant = governance, resource_grant
        state.admin, state.assignment, state.role = admin, assignment, role
        state.service = service
        try:
            yield state
        finally:
            app.dependency_overrides.clear()
            try:
                report_engine.dispose()
            finally:
                engine.dispose()


def test_original_login_cookie_serves_three_scoped_routes_and_commits_audit(http_case):
    state = http_case
    detail, preview, exported = (state.client.get(url) for url in state.urls)
    assert [detail.status_code, preview.status_code, exported.status_code] == [200, 200, 200]
    assert detail.json()["report_snapshot_id"] == state.urls[0].rsplit("/", 1)[1]
    assert "snapshot" not in detail.json() and "actor_context" not in detail.json()
    assert preview.content == exported.content and b"RD0792504250068" in preview.content
    assert "attachment" in exported.headers["content-disposition"]
    for response in (preview, exported):
        assert "script-src 'none'" in response.headers["content-security-policy"]
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["x-content-type-options"] == "nosniff"
    records = [row["payload"] for row in state.container.outbox.pending()]
    assert [item["query_type"] for item in records][-3:] == [
        "report.read",
        "report.preview",
        "report.export",
    ]
    assert all(item["outcome"] == "ok" for item in records[-3:])


@pytest.mark.parametrize("credential", ["none", "api_key"])
def test_report_routes_require_original_session_authentication(http_case, credential):
    state = http_case
    state.client.cookies.clear()
    headers = {"X-API-Key": state.settings.api_key} if credential == "api_key" else {}
    for url in state.urls:
        response = state.client.get(url, headers=headers)
        assert response.status_code == 401 and b"RD0792504250068" not in response.content


@pytest.mark.parametrize("username", ["other", "admin"])
def test_other_users_and_administrators_cannot_read_the_owners_artifact(http_case, username):
    state = http_case
    login(state.client, username)
    for url in state.urls:
        response = state.client.get(url)
        assert (
            response.status_code == 404 and response.json()["detail"] == "GOAL_REPORT_NOT_AVAILABLE"
        )
        assert b"RD0792504250068" not in response.content
    records = [row["payload"] for row in state.container.outbox.pending()][-3:]
    assert all(item["outcome"] == "denied" for item in records)


def test_current_login_cannot_reuse_a_report_from_a_revoked_original_session(http_case):
    state = http_case
    state.identities.store.revoke_session(state.original.auth_session_id)
    login(state.client, "owner")
    principal = state.identities.authenticate(
        state.client.cookies.get(state.settings.auth_cookie_name)
    )
    assert principal is not None and principal.session_id != state.original.auth_session_id
    assert state.client.get(state.urls[1]).status_code == 404


def test_current_resource_revision_change_refuses_authenticated_report_http_read(http_case):
    state = http_case
    state.governance.set_grant_status(
        "sales_db",
        state.resource_grant.grant_id,
        resource_type=ResourceType.DATABASE_SOURCE,
        status=GrantStatus.REVOKED,
        expected_revision=state.resource_grant.revision,
        actor_id=state.admin.user_id,
    )
    assert state.client.get("/api/auth/me").status_code == 200
    for url in state.urls:
        assert state.client.get(url).status_code == 404


def test_current_role_revocation_refuses_report_without_removing_http_session(http_case):
    state = http_case
    state.identities.roles.revoke_assignment(
        actor=state.admin,
        assignment_id=state.assignment.assignment_id,
        expected_role_version=state.role.version,
        reason="Synthetic role revocation",
    )
    assert state.client.get("/api/auth/me").status_code == 200
    assert state.client.get(state.urls[1]).status_code == 404


def test_expired_original_grant_does_not_replace_current_download_authority(http_case):
    state = http_case
    state.now = state.request.composite.grant.expires_at + timedelta(seconds=1)
    assert state.now < state.identities.store.get_session(state.original.auth_session_id).expires_at
    response = state.client.get(state.urls[2])
    assert response.status_code == 200 and b"RD87654321" in response.content


@pytest.mark.parametrize("fault", ["disabled", "audit_missing"])
def test_unavailable_artifact_or_audit_never_returns_report_bytes(http_case, fault):
    state = http_case
    if fault == "disabled":
        state.service._goal_report_artifacts._enabled = False
    else:
        state.container.outbox = None
    for url in state.urls:
        response = state.client.get(url)
        assert response.status_code == 503 and b"RD0792504250068" not in response.content
