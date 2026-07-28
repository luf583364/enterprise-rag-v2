from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.application.knowledge_base_runtime_service import KnowledgeBaseRuntimeService
from app.application.overview_service import OverviewService
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.domain.knowledge_base.registry import InMemoryKnowledgeRegistry
from app.infrastructure.vector.base import VectorRecord
from app.infrastructure.vector.memory_store import InMemoryVectorStore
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


def test_runtime_console_flag_is_mirrored_in_all_configuration_surfaces() -> None:
    repo = Path(__file__).resolve().parents[4]
    assert "FF_V2_KB_RUNTIME_CONSOLE=false" in (repo / ".env.example").read_text(encoding="utf-8")
    assert "kb_runtime_console: false" in (
        repo / "apps/api/config/application.example.yaml"
    ).read_text(encoding="utf-8")
    runtime = local_environment_text(repo)
    local = local_application_config(repo)
    if runtime is not None:
        assert "FF_V2_KB_RUNTIME_CONSOLE=true" in runtime
    if local is not None:
        assert local["feature_flags"]["kb_runtime_console"] is True
