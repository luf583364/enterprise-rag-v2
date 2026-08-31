from __future__ import annotations

from datetime import UTC, datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import effective_access_explain as explain_api
from app.api import identity as identity_api
from app.api.auth import get_identity_service
from app.application.effective_access_explain_service import EffectiveAccessExplainService
from app.application.effective_capability_service import AuthorizationContext
from app.application.identity_service import IdentityService
from app.core.config import Settings, get_settings
from app.domain.identity.departments import MembershipType
from app.domain.identity.models import UserRole, UserStatus
from app.domain.knowledge_base.access_grants import GrantStatus, GrantSubjectType
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.department_membership_store import DepartmentMembershipStore
from app.infrastructure.persistence.identity_store import IdentityStore
from app.infrastructure.persistence.sqlite_knowledge_base_governance_store import (
    SqliteKnowledgeBaseGovernanceStore,
)
from app.infrastructure.persistence.sqlite_registry import SqliteKnowledgeRegistry
from app.infrastructure.persistence.sqlite_resource_authorization_store import (
    SqliteResourceAuthorizationStore,
)


NOW = datetime(2026, 8, 26, 12, 0, tzinfo=UTC)


class _Available:
    def read_authorized_release_records(self, knowledge_base_ids: tuple[str, ...]):
        return ()


class _Unavailable:
    def read_authorized_release_records(self, knowledge_base_ids: tuple[str, ...]):
        from app.domain.knowledge_base.errors import KnowledgeBaseSnapshotError

        raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_RELEASE_NOT_READY")


def _stack(*, mode: str = "shadow", available=True):
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    sessions = make_session_factory(engine)
    identities = IdentityStore(sessions)
    departments = DepartmentMembershipStore(sessions)
    kbs = SqliteKnowledgeRegistry(sessions)
    governance = SqliteKnowledgeBaseGovernanceStore(sessions, canonical_organization_id="org")
    resolver = SqliteResourceAuthorizationStore(sessions, canonical_organization_id="org")
    user = identities.create_user(
        username="member",
        display_name="Member",
        password_hash="hash",
        role=UserRole.ANALYST,
        email=None,
        department=None,
        must_change_password=False,
        created_by="bootstrap",
        now=NOW,
    )
    actor = AuthorizationContext(
        actor_id="operator",
        actor_username="operator",
        user_status=UserStatus.ACTIVE,
        role_keys=("admin",),
        capability_keys=frozenset({"authorization.grant.read"}),
        authorization_revision=1,
    )
    service = EffectiveAccessExplainService(
        runtime_mode=mode,
        identities=identities,
        memberships=departments,
        resource_authorization=resolver,
        governance=governance,
        availability=_Available() if available else _Unavailable(),
        clock=lambda: NOW,
    )
    return identities, departments, kbs, governance, user, actor, service


def _explain(service, actor, user_id: str, kb_id: str):
    return service.explain(
        actor=actor,
        user_id=user_id,
        resource_type="KNOWLEDGE_BASE",
        resource_id=kb_id,
        action="QUERY",
    )


def test_shadow_explain_keeps_v1_effective_and_marks_organization_blocker() -> None:
    _, _, kbs, governance, user, actor, service = _stack()
    kbs.create("pdf", "PDF")
    governance.upsert_grant(
        "pdf",
        subject_type=GrantSubjectType.ORGANIZATION,
        subject_id="org",
        status=GrantStatus.ACTIVE,
        actor_id=user.user_id,
    )

    result = _explain(service, actor, user.user_id, "pdf")

    assert result.decision == "ALLOW"
    assert result.effective_decision_source == "V1"
    assert result.v1_allowed is True
    assert result.v2_allowed is False
    assert result.reason_codes == (
        "LEGACY_ORGANIZATION_GRANT",
        "ORGANIZATION_POLICY_UNRESOLVED",
        "REQUIRES_BUSINESS_DECISION",
    )


def test_enforce_explain_uses_v2_and_preserves_secondary_grant_source() -> None:
    _, departments, kbs, governance, user, actor, service = _stack(mode="enforce")
    sales = departments.create_department(
        department_code="sales",
        display_name="Sales",
        created_by=user.user_id,
        now=NOW,
    )
    membership = departments.assign_membership(
        user_id=user.user_id,
        department_id=sales.department_id,
        membership_type=MembershipType.SECONDARY,
        access_enabled=True,
        valid_from=None,
        valid_until=None,
        assigned_by=user.user_id,
        assign_reason="test",
        now=NOW,
    )
    kbs.create("sales-kb", "Sales")
    governance.upsert_grant(
        "sales-kb",
        subject_type=GrantSubjectType.DEPARTMENT,
        subject_id=sales.department_id,
        status=GrantStatus.ACTIVE,
        actor_id=user.user_id,
    )

    result = _explain(service, actor, user.user_id, "sales-kb")

    assert result.decision == "ALLOW"
    assert result.effective_decision_source == "V2"
    assert result.v2_allowed is True
    assert result.resource_sources[0].membership_id == membership.membership_id
    assert result.memberships[0].participates_in_v2 is True


def test_explain_separates_function_resource_and_availability_denials() -> None:
    _, departments, kbs, governance, user, actor, service = _stack(available=False)
    sales = departments.create_department(
        department_code="sales",
        display_name="Sales",
        created_by=user.user_id,
        now=NOW,
    )
    departments.assign_membership(
        user_id=user.user_id,
        department_id=sales.department_id,
        membership_type=MembershipType.PRIMARY,
        access_enabled=True,
        valid_from=None,
        valid_until=None,
        assigned_by=user.user_id,
        assign_reason="test",
        now=NOW,
    )
    kbs.create("sales-kb", "Sales")
    governance.upsert_grant(
        "sales-kb",
        subject_type=GrantSubjectType.DEPARTMENT,
        subject_id=sales.department_id,
        status=GrantStatus.ACTIVE,
        actor_id=user.user_id,
    )
    result = _explain(service, actor, user.user_id, "sales-kb")
    assert result.reason_codes == (
        "AUTHORIZED_BUT_UNAVAILABLE",
        "KNOWLEDGE_BASE_SNAPSHOT_RELEASE_NOT_READY",
    )

    denied = _explain(service, actor, "missing-user", "sales-kb")
    assert denied.reason_codes == ("FUNCTION_NOT_ALLOWED",)


def test_explain_api_requires_an_interactive_grant_read_session(monkeypatch) -> None:
    identities, _, kbs, governance, user, _, service = _stack()
    identity_service = IdentityService(identities, session_ttl_seconds=3600)
    identity_service.bootstrap_admin(
        username="admin",
        display_name="Admin",
        password="Admin-password-2026",
    )
    monkeypatch.setenv("FF_V2_RESOURCE_AUTHORIZATION_V2", "true")
    kbs.create("pdf", "PDF")
    governance.upsert_grant(
        "pdf",
        subject_type=GrantSubjectType.ORGANIZATION,
        subject_id="org",
        status=GrantStatus.ACTIVE,
        actor_id=user.user_id,
    )
    application = FastAPI()
    application.include_router(identity_api.router)
    application.include_router(explain_api.router)
    application.dependency_overrides[get_identity_service] = lambda: identity_service
    application.dependency_overrides[explain_api.get_effective_access_explain_service] = lambda: (
        service
    )
    application.dependency_overrides[get_settings] = lambda: Settings(
        app_env="test",
        auth_cookie_secure=False,
        auth_session_ttl_seconds=3600,
        _env_file=None,
    )
    client = TestClient(application)
    assert (
        client.post(
            "/api/admin/authorization/explain",
            json={
                "user_id": user.user_id,
                "resource_type": "KNOWLEDGE_BASE",
                "resource_id": "pdf",
                "action": "QUERY",
            },
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "Admin-password-2026"},
        ).status_code
        == 200
    )
    response = client.post(
        "/api/admin/authorization/explain",
        json={
            "user_id": user.user_id,
            "resource_type": "KNOWLEDGE_BASE",
            "resource_id": "pdf",
            "action": "QUERY",
        },
    )
    assert response.status_code == 200
    assert response.json()["reason_codes"] == [
        "LEGACY_ORGANIZATION_GRANT",
        "ORGANIZATION_POLICY_UNRESOLVED",
        "REQUIRES_BUSINESS_DECISION",
    ]
