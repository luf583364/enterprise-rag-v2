from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.routing import Match

from app.api.auth import get_identity_service
from app.api.console import require_knowledge_runtime_actor, runtime_router
from app.application.access.identity_service import IdentityService
from app.application.knowledge_base.knowledge_base_runtime_service import (
    KnowledgeBaseRuntimeService,
)
from app.application.observability.overview_service import OverviewService
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.domain.identity.models import UserRole
from app.domain.knowledge_base.registry import InMemoryKnowledgeRegistry
from app.infrastructure.vector.base import VectorRecord
from app.infrastructure.vector.memory_store import InMemoryVectorStore
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.identity_store import IdentityStore
from app.main import app
from app.tests._configuration_surface_fixtures import (
    local_application_config,
    local_environment_text,
)

API_KEY_HEADERS = {"X-API-Key": "test-key-123456"}


class _EmptySink:
    def read_queries(self, *, limit: int) -> list:
        return []

    def read_audit(self, *, limit: int) -> list:
        return []


class _EmptyBadCaseStore:
    def list(self, *, status: str) -> list:
        return []


class _NoActiveIndexRegistry:
    def active_collection(self, _kb_id: str) -> str:
        return "kb_default"

    def list(self, _kb_id: str) -> list[dict]:
        return []


def _ready_job(file_id: str) -> IngestionJob:
    return IngestionJob(
        job_id=f"job-{file_id}",
        kb_id="pdf",
        file_id=file_id,
        file_name=f"{file_id}.docx",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        status=IngestionStatus.ready,
    )


def test_runtime_snapshot_exposes_staging_only_chunks_without_calling_them_active() -> None:
    kbs = InMemoryKnowledgeRegistry()
    kbs.create(
        "pdf",
        "测试知识库",
        owner_actor_id="user-admin",
        owner_display_name="管理员",
    )
    vectors = InMemoryVectorStore()
    job = _ready_job("historical")
    vectors.upsert(
        "kb_pdf_staging",
        [
            VectorRecord(
                id=f"historical:prose:{index}",
                text=f"历史切片 {index}",
                metadata={"file_id": "historical", "kb_id": "pdf"},
            )
            for index in range(13)
        ],
    )

    snapshot = KnowledgeBaseRuntimeService(
        kb_registry=kbs,
        job_store={job.job_id: job},
        vector_store=vectors,
        index_registry=_NoActiveIndexRegistry(),
        default_collection="kb_default",
        persistence_backend="sqlite",
        embedding_model="embedding-3",
        embedding_fingerprint="test-fingerprint",
    ).build()

    kb = snapshot.knowledge_bases[0]
    document = kb.documents[0]
    assert kb.owner_actor_id == "user-admin"
    assert kb.owner_display_name == "管理员"
    assert kb.health == "staging_only"
    assert kb.active_chunk_count == 0
    assert kb.stored_chunk_count == 13
    assert kb.attention_file_count == 0
    assert document.data_state == "staged_only"
    assert document.active_chunk_count == 0
    assert document.stored_chunk_count == 13
    assert document.unique_chunk_count == 13
    assert document.retrievable is False
    assert document.collection_stats[0].collection == "kb_pdf_staging"
    assert "staging" in document.collection_stats[0].roles


def test_runtime_snapshot_deduplicates_chunk_identity_across_collections() -> None:
    kbs = InMemoryKnowledgeRegistry()
    kbs.create("pdf", "测试知识库")
    vectors = InMemoryVectorStore()
    job = _ready_job("duplicated")
    rows = [
        VectorRecord(
            id=f"duplicated:prose:{index}",
            text=f"切片 {index}",
            metadata={"file_id": "duplicated", "kb_id": "pdf"},
        )
        for index in range(2)
    ]
    vectors.upsert("kb_default", rows)
    vectors.upsert("kb_pdf_staging", rows)

    snapshot = KnowledgeBaseRuntimeService(
        kb_registry=kbs,
        job_store={job.job_id: job},
        vector_store=vectors,
        index_registry=_NoActiveIndexRegistry(),
        default_collection="kb_default",
        persistence_backend="sqlite",
        embedding_model="embedding-3",
        embedding_fingerprint="test-fingerprint",
    ).build()

    document = snapshot.knowledge_bases[0].documents[0]
    assert snapshot.knowledge_bases[0].health == "ready"
    assert document.data_state == "multi_collection"
    assert document.active_chunk_count == 2
    assert document.stored_chunk_count == 4
    assert document.unique_chunk_count == 2
    assert document.retrievable is True


def test_overview_kb_health_uses_runtime_projection_for_staging_only_vectors() -> None:
    kbs = InMemoryKnowledgeRegistry()
    kbs.create("pdf", "测试知识库")
    vectors = InMemoryVectorStore()
    job = _ready_job("staged")
    vectors.upsert(
        "kb_pdf_staging",
        [
            VectorRecord(
                id="staged:prose:1",
                text="暂存切片",
                metadata={"file_id": "staged", "kb_id": "pdf"},
            )
        ],
    )
    runtime = KnowledgeBaseRuntimeService(
        kb_registry=kbs,
        job_store={job.job_id: job},
        vector_store=vectors,
        index_registry=_NoActiveIndexRegistry(),
        default_collection="kb_default",
        persistence_backend="sqlite",
        embedding_model="embedding-3",
        embedding_fingerprint="test-fingerprint",
    )

    payload = OverviewService(
        _EmptySink(),
        _EmptyBadCaseStore(),
        kbs,
        {job.job_id: job},
        vectors,
        kb_runtime_service=runtime,
    ).build()

    health = payload.kb_health[0]
    assert health.status == "staging_only"
    assert health.can_query is False
    assert health.active_chunk_count == 0
    assert health.stored_chunk_count == 1
    assert "激活" in health.action_hint


def _console_env(monkeypatch: pytest.MonkeyPatch, *, runtime: bool) -> None:
    monkeypatch.setenv("FF_V2_UI", "true")
    monkeypatch.setenv("FF_V2_KB_RUNTIME_CONSOLE", str(runtime).lower())
    monkeypatch.setenv("API_KEY", "test-key-123456")
    from app.core import config

    config.get_settings.cache_clear()


def test_runtime_route_is_fail_closed_when_flag_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    _console_env(monkeypatch, runtime=False)
    response = TestClient(app).get("/api/admin/knowledge-bases/runtime", headers=API_KEY_HEADERS)
    assert response.status_code == 503
    assert "FF_V2_KB_RUNTIME_CONSOLE" in response.text


def test_runtime_route_returns_typed_live_snapshot_when_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _console_env(monkeypatch, runtime=True)
    response = TestClient(app).get("/api/admin/knowledge-bases/runtime", headers=API_KEY_HEADERS)
    assert response.status_code == 200
    payload = response.json()
    assert payload["source"] == "runtime_state"
    assert payload["persistenceBackend"] in {"memory", "sqlite"}
    assert {
        "totalKnowledgeBases",
        "healthyKnowledgeBases",
        "indexingKnowledgeBases",
        "attentionDocuments",
    } <= payload["kpis"].keys()


def test_runtime_route_uses_the_formal_runtime_read_capability_boundary() -> None:
    routes = [
        route
        for route in runtime_router.routes
        if getattr(route, "path", "") == "/api/admin/knowledge-bases/runtime"
        and "GET" in getattr(route, "methods", set())
    ]
    assert len(routes) == 1
    route = routes[0]
    dependency_calls = {dependency.call for dependency in route.dependant.dependencies}
    assert require_knowledge_runtime_actor in dependency_calls
    # Included routers may remain nested rather than copying every path into
    # app.routes. Exercise the same ASGI matching used by actual requests.
    request_scope = {
        "type": "http",
        "method": "GET",
        "root_path": "",
        "path": "/api/admin/knowledge-bases/runtime",
    }
    registered = [route for route in app.routes if route.matches(request_scope)[0] is Match.FULL]
    assert len(registered) == 1


def test_runtime_route_rejects_missing_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    _console_env(monkeypatch, runtime=True)
    assert TestClient(app).get("/api/admin/knowledge-bases/runtime").status_code == 401


def test_runtime_route_accepts_an_admin_session_without_a_deployment_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _console_env(monkeypatch, runtime=True)
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    identities = IdentityService(IdentityStore(make_session_factory(engine)))
    identities.bootstrap_admin(
        username="admin",
        display_name="系统管理员",
        password="Admin-password-2026",
    )
    admin = identities.login("admin", "Admin-password-2026").principal
    identities.create_user(
        actor=admin,
        username="viewer",
        display_name="只读用户",
        password="Viewer-password-2026",
        role=UserRole.VIEWER,
    )
    previous_identity_override = app.dependency_overrides.get(get_identity_service)
    app.dependency_overrides[get_identity_service] = lambda: identities
    try:
        admin_client = TestClient(app)
        login = admin_client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "Admin-password-2026"},
        )
        assert login.status_code == 200
        assert admin_client.get("/api/admin/knowledge-bases/runtime").status_code == 200

        viewer_client = TestClient(app)
        viewer_login = viewer_client.post(
            "/api/auth/login",
            json={"username": "viewer", "password": "Viewer-password-2026"},
        )
        assert viewer_login.status_code == 200
        assert viewer_client.get("/api/admin/knowledge-bases/runtime").status_code == 403
    finally:
        if previous_identity_override is None:
            app.dependency_overrides.pop(get_identity_service, None)
        else:
            app.dependency_overrides[get_identity_service] = previous_identity_override


def test_runtime_console_flag_is_mirrored_in_all_configuration_surfaces() -> None:
    repo = Path(__file__).resolve().parents[4]
    assert "FF_V2_KB_RUNTIME_CONSOLE=false" in (repo / ".env.example").read_text(encoding="utf-8")
    assert "kb_runtime_console: false" in (
        repo / "apps/api/config/application.example.yaml"
    ).read_text(encoding="utf-8")
    runtime = local_environment_text(repo)
    local = local_application_config(repo)
    assert "FF_V2_KB_RUNTIME_CONSOLE=true" in runtime
    assert local["feature_flags"]["kb_runtime_console"] is True
