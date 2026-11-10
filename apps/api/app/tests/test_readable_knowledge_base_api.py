from datetime import UTC, datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.knowledge_bases import (
    get_readable_knowledge_base_service,
    require_readable_knowledge_base_actor,
    router,
)
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.knowledge_base.readable_knowledge_base_service import (
    ReadableKnowledgeBase,
    ReadableKnowledgeBaseCatalog,
    ReadableKnowledgeBaseUnavailable,
)
from app.core.flags import require_flag
from app.domain.identity.models import UserStatus

NOW = datetime(2026, 8, 29, 9, 0, tzinfo=UTC)


def _actor() -> AuthorizationContext:
    return AuthorizationContext(
        actor_id="viewer-1",
        actor_username="viewer",
        user_status=UserStatus.ACTIVE,
        role_keys=("viewer",),
        capability_keys=frozenset({"knowledge.kb.read", "knowledge.query.execute"}),
        authorization_revision=7,
    )


class _Service:
    def __init__(self, *, unavailable: bool = False) -> None:
        self.unavailable = unavailable
        self.actors: list[str] = []

    def list_accessible(self, *, actor: AuthorizationContext):
        self.actors.append(actor.actor_id)
        if self.unavailable:
            raise ReadableKnowledgeBaseUnavailable("test")
        return ReadableKnowledgeBaseCatalog(
            actor_id=actor.actor_id,
            authorization_revision=7,
            evaluated_at=NOW,
            authorization_revalidate_at=None,
            catalog_visibility="granted",
            knowledge_bases=(
                ReadableKnowledgeBase(
                    kb_id="kb-1",
                    name="质量知识库",
                    description="已发布质量标准。",
                    business_domains=("质量管理",),
                    entity_types=("检验标准",),
                    active_release_id="release-1",
                    release_ready_at=NOW,
                    published_document_count=12,
                    grant_sources=("department",),
                ),
            ),
            unavailable_count=0,
        )


def _client(service: _Service) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_flag("table_facts")] = lambda: None
    app.dependency_overrides[require_flag("knowledge_base_read_view")] = lambda: None
    app.dependency_overrides[require_readable_knowledge_base_actor] = _actor
    app.dependency_overrides[get_readable_knowledge_base_service] = lambda: service
    return TestClient(app)


def test_accessible_catalog_exposes_only_safe_active_release_projection() -> None:
    service = _Service()

    response = _client(service).get("/api/knowledge-bases/accessible")

    assert response.status_code == 200
    payload = response.json()
    assert service.actors == ["viewer-1"]
    assert payload["knowledge_bases"][0]["kb_id"] == "kb-1"
    assert payload["knowledge_bases"][0]["published_document_count"] == 12
    assert payload["catalog_visibility"] == "granted"
    serialized = response.text
    for forbidden_field in (
        "actor_id",
        "owner_actor_id",
        "collection_name",
        "candidate",
        "task",
        "raw_path",
    ):
        assert forbidden_field not in serialized


def test_accessible_catalog_fails_closed_when_authorization_or_release_source_fails() -> None:
    response = _client(_Service(unavailable=True)).get("/api/knowledge-bases/accessible")

    assert response.status_code == 503
    assert response.json()["detail"] == "knowledge-base access is temporarily unavailable"
