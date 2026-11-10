from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import identity as identity_api
from app.api import knowledge_base_access as access_api
from app.api.auth import get_identity_service
from app.application.access.identity_service import IdentityService
from app.application.access.knowledge_base_access_admin_service import (
    KnowledgeBaseAccessAdminService,
)
from app.core.config import Settings, get_settings
from app.domain.identity.models import UserRole
from app.domain.knowledge_base.access_grants import (
    GrantCapability,
    GrantStatus,
    GrantSubjectType,
    KnowledgeBaseAccessGrant,
)
from app.domain.knowledge_base.registry import (
    KnowledgeBase,
    KnowledgeBaseClassificationStatus,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.identity_store import IdentityStore


class FakeGovernanceStore:
    def __init__(self) -> None:
        self.knowledge_base = KnowledgeBase(
            kb_id="policy-v2",
            name="Policy",
            collection_name="kb_policy-v2",
            owner_department_id=None,
            classification_status=KnowledgeBaseClassificationStatus.PENDING,
            governance_revision=0,
        )
        self.grants: list[KnowledgeBaseAccessGrant] = []

    def get_knowledge_base(self, kb_id: str) -> KnowledgeBase | None:
        return self.knowledge_base if kb_id == self.knowledge_base.kb_id else None

    def update_governance(
        self,
        kb_id: str,
        *,
        owner_department_id: str | None,
        classification_status: KnowledgeBaseClassificationStatus,
        expected_revision: int,
        actor_id: str,
    ) -> KnowledgeBase:
        assert kb_id == self.knowledge_base.kb_id
        assert expected_revision == self.knowledge_base.governance_revision
        self.knowledge_base = self.knowledge_base.model_copy(
            update={
                "owner_department_id": owner_department_id,
                "classification_status": classification_status,
                "governance_revision": expected_revision + 1,
            }
        )
        return self.knowledge_base

    def list_grants(self, kb_id: str) -> tuple[KnowledgeBaseAccessGrant, ...]:
        assert kb_id == self.knowledge_base.kb_id
        return tuple(self.grants)

    def upsert_grant(
        self,
        kb_id: str,
        *,
        subject_type: GrantSubjectType,
        subject_id: str,
        status: GrantStatus,
        actor_id: str,
    ) -> KnowledgeBaseAccessGrant:
        current = next(
            (
                item
                for item in self.grants
                if item.subject_type is subject_type and item.subject_id == subject_id
            ),
            None,
        )
        now = datetime.now(UTC)
        if current is None:
            grant = KnowledgeBaseAccessGrant(
                grant_id=f"grant-{len(self.grants) + 1}",
                subject_type=subject_type,
                subject_id=subject_id,
                knowledge_base_id=kb_id,
                capability=GrantCapability.QUERY,
                status=status,
                revision=0,
                created_at=now,
                created_by=actor_id,
                updated_at=now,
                updated_by=actor_id,
            )
            self.grants.append(grant)
            return grant
        updated = replace(
            current,
            status=status,
            revision=current.revision + 1,
            updated_at=now,
            updated_by=actor_id,
        )
        self.grants[self.grants.index(current)] = updated
        return updated

    def set_grant_status(
        self,
        kb_id: str,
        grant_id: str,
        *,
        status: GrantStatus,
        expected_revision: int,
        actor_id: str,
    ) -> KnowledgeBaseAccessGrant:
        current = next(item for item in self.grants if item.grant_id == grant_id)
        assert current.knowledge_base_id == kb_id
        assert current.revision == expected_revision
        updated = replace(
            current,
            status=status,
            revision=current.revision + 1,
            updated_at=datetime.now(UTC),
            updated_by=actor_id,
        )
        self.grants[self.grants.index(current)] = updated
        return updated


def _stack() -> tuple[IdentityService, KnowledgeBaseAccessAdminService]:
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    identities = IdentityService(
        IdentityStore(make_session_factory(engine)),
        session_ttl_seconds=3600,
    )
    identities.bootstrap_admin(
        username="admin",
        display_name="Administrator",
        password="Admin-password-2026",
    )
    return identities, KnowledgeBaseAccessAdminService(
        FakeGovernanceStore(),
        canonical_organization_id="organization-default",
    )


def _client(
    identities: IdentityService,
    service: KnowledgeBaseAccessAdminService,
    *,
    api_key: str = "",
) -> TestClient:
    application = FastAPI()
    application.include_router(identity_api.router)
    application.include_router(access_api.router)
    application.dependency_overrides[get_identity_service] = lambda: identities
    application.dependency_overrides[access_api.get_knowledge_base_access_admin_service] = lambda: (
        service
    )
    application.dependency_overrides[get_settings] = lambda: Settings(
        app_env="test",
        auth_cookie_secure=False,
        auth_session_ttl_seconds=3600,
        api_key=api_key,
        _env_file=None,
    )
    return TestClient(application)


def _login(client: TestClient, username: str, password: str) -> None:
    response = client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
    )
    assert response.status_code == 200


def test_admin_configures_governance_and_canonical_organization_query_grant() -> None:
    identities, service = _stack()
    client = _client(identities, service)
    _login(client, "admin", "Admin-password-2026")

    initial = client.get("/api/admin/knowledge-bases/policy-v2/access-control")
    assert initial.status_code == 200
    assert initial.json() == {
        "knowledge_base": {
            "kb_id": "policy-v2",
            "name": "Policy",
            "owner_department_id": None,
            "classification_status": "PENDING",
            "governance_revision": 0,
        },
        "grants": [],
    }

    governance = client.put(
        "/api/admin/knowledge-bases/policy-v2/governance",
        json={
            "owner_department_id": "department-sales",
            "classification_status": "CONFIRMED",
            "expected_revision": 0,
        },
    )
    assert governance.status_code == 200
    assert governance.json()["governance_revision"] == 1
    assert "collection_name" not in governance.json()
    assert "active_release_id" not in governance.json()

    untrusted_subject = client.put(
        "/api/admin/knowledge-bases/policy-v2/query-grants/organization",
        json={"status": "ACTIVE", "subject_id": "attacker-controlled"},
    )
    assert untrusted_subject.status_code == 422

    organization = client.put(
        "/api/admin/knowledge-bases/policy-v2/query-grants/organization",
        json={"status": "ACTIVE"},
    )
    assert organization.status_code == 200
    assert organization.json()["subject_type"] == "ORGANIZATION"
    assert organization.json()["subject_id"] == "organization-default"
    assert organization.json()["capability"] == "QUERY"

    current = client.get("/api/admin/knowledge-bases/policy-v2/access-control")
    assert current.status_code == 200
    assert len(current.json()["grants"]) == 1


def test_admin_deactivates_department_query_grant() -> None:
    identities, service = _stack()
    client = _client(identities, service)
    _login(client, "admin", "Admin-password-2026")
    created = client.put(
        "/api/admin/knowledge-bases/policy-v2/query-grants/departments/department-finance",
        json={"status": "ACTIVE"},
    )
    assert created.status_code == 200

    deactivated = client.patch(
        f"/api/admin/knowledge-bases/policy-v2/query-grants/{created.json()['grant_id']}",
        json={"status": "INACTIVE", "expected_revision": 0},
    )
    assert deactivated.status_code == 200
    assert deactivated.json()["status"] == "INACTIVE"
    assert deactivated.json()["revision"] == 1


def test_analyst_and_viewer_cannot_write_governance() -> None:
    identities, service = _stack()
    admin = identities.login("admin", "Admin-password-2026").principal
    for role in (UserRole.ANALYST, UserRole.VIEWER):
        identities.create_user(
            actor=admin,
            username=role.value,
            display_name=role.value.title(),
            password=f"{role.value.title()}-password-2026",
            role=role,
        )
        client = _client(identities, service)
        _login(client, role.value, f"{role.value.title()}-password-2026")
        response = client.put(
            "/api/admin/knowledge-bases/policy-v2/governance",
            json={
                "owner_department_id": None,
                "classification_status": "PENDING",
                "expected_revision": 0,
            },
        )
        assert response.status_code == 403


def test_deployment_api_key_cannot_read_or_write_access_control() -> None:
    identities, service = _stack()
    client = _client(identities, service, api_key="deployment-key")
    headers = {"X-API-Key": "deployment-key"}

    read = client.get(
        "/api/admin/knowledge-bases/policy-v2/access-control",
        headers=headers,
    )
    write = client.put(
        "/api/admin/knowledge-bases/policy-v2/query-grants/organization",
        headers=headers,
        json={"status": "ACTIVE"},
    )

    assert read.status_code == 401
    assert write.status_code == 401


def test_main_app_exposes_access_control_routes_and_server_owned_organization_id() -> None:
    from app.main import create_app

    settings = Settings(_env_file=None)
    paths = create_app().openapi()["paths"]

    assert settings.canonical_organization_id == "organization-default"
    assert "/api/admin/knowledge-bases/{kb_id}/access-control" in paths
    assert "/api/admin/knowledge-bases/{kb_id}/query-grants/organization" in paths
