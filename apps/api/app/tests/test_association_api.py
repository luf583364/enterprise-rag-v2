from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from app.api import entity_registry as api
from app.api.auth import require_admin
from app.application.data_services.association_runtime import AssociationRuntime
from app.application.access.effective_capability_service import AuthorizationContext
from app.domain.identity.models import UserStatus
from app.core.flags import require_flag
from app.tests.test_association_management import contracts
from app.tests.test_entity_registry_service import _service


def client(*, enabled=True, allowed=True, credential_kind="auth_session", knowledge=False):
    service = _service()
    service.associations_enabled = True
    runtime = AssociationRuntime(service, contracts)
    service.association_validator = runtime.validate
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[api._service] = lambda: service
    app.dependency_overrides[api._associations] = lambda: runtime
    app.dependency_overrides[api.get_container] = lambda: NS()

    def admin(request: Request):
        request.state.authorization_context = AuthorizationContext(
            actor_id="admin",
            actor_username="admin",
            user_status=UserStatus.ACTIVE,
            role_keys=("admin",),
            capability_keys=frozenset(
                {"system.platform.manage"} | ({"knowledge.kb.manage"} if knowledge else set())
            ),
            authorization_revision=1,
            credential_kind=credential_kind,
        )
        return NS(user_id="admin")

    app.dependency_overrides[require_admin] = admin
    app.dependency_overrides[require_flag("entity_registry_v1")] = lambda: None
    if enabled:
        app.dependency_overrides[require_flag("entity_associations_v1")] = lambda: None

    def actor(request: Request):
        if not allowed:
            raise HTTPException(403, "forbidden")
        return request.state.authorization_context

    app.dependency_overrides[api.association_actor] = actor
    return TestClient(app), service


def test_legacy_key_cannot_publish_or_activate_association_through_entity_endpoints():
    http, service = client(credential_kind="legacy_api_key")
    candidate = http.post("/api/admin/entity-registry/associations/discover").json()[0]
    from app.domain.entity_registry.associations import AssociationDefinition

    service.save_association(
        AssociationDefinition.model_validate(candidate), expected_revision=None, actor_id="admin"
    )
    payload = {
        "idempotency_key": "publish",
        "expected_draft_revisions": {},
        "expected_active_release_id": None,
        "expected_association_revisions": {candidate["association_id"]: 1},
    }
    assert http.post("/api/admin/entity-registry/publish", json=payload).status_code == 403
    release = service.publish(**payload, actor_id="admin").release
    response = http.post(
        f"/api/admin/entity-registry/releases/{release.release_id}/activate",
        json={"expected_active_release_id": release.release_id, "reason": "test rollback"},
    )
    assert response.status_code == 403


def test_document_access_is_rechecked_before_validation_and_publication():
    from app.tests.test_document_associations import fixture
    from app.application.knowledge_base.knowledge_base_operations_service import (
        KnowledgeBaseOperationsError,
    )

    http, registry = client(knowledge=True)
    _, documents, scope, _ = fixture()
    definition = documents.draft(scope, basis="synthetic review")
    documents.operations.get_document_catalog.side_effect = KnowledgeBaseOperationsError(
        "KNOWLEDGE_BASE_OPERATION_FORBIDDEN"
    )
    http.app.dependency_overrides[api.get_container] = lambda: NS(
        document_association_service=documents
    )
    runtime = AssociationRuntime(registry, contracts, document_validator=Mock(return_value=()))
    http.app.dependency_overrides[api._associations] = lambda: runtime
    response = http.post(
        "/api/admin/entity-registry/associations/validate", json=definition.model_dump(mode="json")
    )
    assert response.status_code == 403
    runtime.document_validator.assert_not_called()
    registry.save_association(definition, expected_revision=None, actor_id="admin")
    response = http.post(
        "/api/admin/entity-registry/publish",
        json={
            "idempotency_key": "revoked",
            "expected_draft_revisions": {},
            "expected_active_release_id": None,
            "expected_association_revisions": {definition.association_id: 1},
        },
    )
    assert response.status_code == 403
    assert registry.runtime_state() is None


def test_admin_discover_confirm_validate_publish_and_catalog_share_exact_definition():
    http, service = client()
    candidate = http.post("/api/admin/entity-registry/associations/discover").json()[0]
    assert candidate["state"] == "candidate"
    candidate["state"] = "confirmed"
    assert http.post("/api/admin/entity-registry/associations/validate", json=candidate).json()[
        "valid"
    ]
    saved = http.put(
        f"/api/admin/entity-registry/associations/{candidate['association_id']}",
        json={"definition": candidate, "expected_revision": None},
    )
    assert saved.status_code == 200
    preview = http.get("/api/admin/entity-registry").json()["preview"]
    assert preview["association_revisions"] == {candidate["association_id"]: 1}
    result = http.post(
        "/api/admin/entity-registry/publish",
        json={
            "idempotency_key": "publish",
            "expected_draft_revisions": {},
            "expected_active_release_id": None,
            "expected_association_revisions": {candidate["association_id"]: 1},
        },
    )
    assert result.status_code == 201
    catalog = http.get("/api/admin/entity-registry/association-catalog").json()
    assert catalog["associations"][0]["publication"] == "published"
    assert catalog["associations"][0]["active_definition"] == candidate
    assert len(service.active_associations()) == 1
    stale = http.put(
        f"/api/admin/entity-registry/associations/{candidate['association_id']}",
        json={"definition": candidate, "expected_revision": None},
    )
    assert stale.status_code == 409


@pytest.mark.parametrize(
    "path,method", [("association-catalog", "get"), ("associations/discover", "post")]
)
def test_disabled_or_unauthorized_admin_cannot_access_relations(path, method):
    http, _ = client(enabled=False)
    assert getattr(http, method)(f"/api/admin/entity-registry/{path}").status_code == 503
    http, _ = client(allowed=False)
    assert getattr(http, method)(f"/api/admin/entity-registry/{path}").status_code == 403
