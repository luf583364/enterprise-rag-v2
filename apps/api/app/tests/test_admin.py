from datetime import UTC, datetime, timedelta
import hashlib
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.api.admin import _prepare_idempotency_key
from app.application.bootstrap.container import Container, get_container
from app.application.knowledge_base.knowledge_base_change_service import KnowledgeBaseChangeService
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.domain.ingestion.job_store import InMemoryIngestionJobStore
from app.domain.knowledge_base.errors import (
    KnowledgeBaseBaselineRequiredError,
    KnowledgeBaseReleaseError,
)
from app.domain.knowledge_base.documents import (
    ContentVersionManifestItem,
    DocumentRevision,
    KnowledgeBaseDocument,
)
from app.domain.table_facts.models import TableFact
from app.infrastructure.observability.jsonl_sink import JsonlSink
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_knowledge_base_change_store import (
    SqliteKnowledgeBaseChangeStore,
)
from app.infrastructure.persistence.sqlite_registry import (
    SqliteIngestionJobStore,
    SqliteKnowledgeRegistry,
)
from app.infrastructure.storage.file_store import FileStore
from app.infrastructure.vector.base import VectorRecord
from app.main import app

client = TestClient(app)

_SECRET = "admin-secret"


def test_admin_requires_flag_then_api_key():
    # flag off → 503 (feature disabled), regardless of key.
    assert client.get("/api/admin/kb").status_code == 503

    container = _test_container()
    _enable_admin(container, api_key=_SECRET)
    try:
        assert client.get("/api/admin/kb").status_code == 401  # flag on, no key
        assert client.get("/api/admin/kb", headers={"X-API-Key": "wrong"}).status_code == 401
        ok = client.get("/api/admin/kb", headers={"X-API-Key": _SECRET})
        assert ok.status_code == 200
        assert ok.json() == []
    finally:
        app.dependency_overrides.clear()


def test_admin_kb_create_list_and_files_roundtrip():
    container = _test_container()
    _enable_admin(container, api_key=_SECRET)
    headers = {"X-API-Key": _SECRET}
    try:
        created = client.post(
            "/api/admin/kb", json={"kb_id": "kb1", "name": "KB One"}, headers=headers
        )
        assert created.status_code == 201
        assert created.json()["kb_id"] == "kb1"
        assert created.json()["owner_actor_id"] == "legacy-api-key"
        assert created.json()["owner_display_name"] == "Deployment administrator"
        assert created.json()["created_at"]
        assert created.json()["updated_at"]

        kbs = client.get("/api/admin/kb", headers=headers).json()
        assert [kb["kb_id"] for kb in kbs] == ["kb1"]
        assert kbs[0]["owner_actor_id"] == "legacy-api-key"
        assert kbs[0]["created_at"] == created.json()["created_at"]
        assert kbs[0]["updated_at"]

        files = client.get("/api/admin/kb/kb1/files", headers=headers)
        assert files.status_code == 200
        assert files.json() == []

        assert client.get("/api/admin/kb/missing/files", headers=headers).status_code == 404

        summary = client.get("/api/admin/summary", headers=headers).json()
        assert summary["kb_count"] == 1
    finally:
        app.dependency_overrides.clear()


def test_admin_kb_created_at_falls_back_to_first_file_upload_for_legacy_rows(tmp_path):
    container = _container_with_text_file(tmp_path)
    kb = container.kb_registry.get("kb1")
    assert kb is not None
    kb.created_at = None
    kb.updated_at = None
    _enable_admin(container, api_key=_SECRET)
    headers = {"X-API-Key": _SECRET}
    try:
        kbs = client.get("/api/admin/kb", headers=headers).json()

        assert _parse_iso(kbs[0]["created_at"]) == container.jobs["j1"].created_at
        assert _parse_iso(kbs[0]["updated_at"]) == container.jobs["j1"].created_at
    finally:
        app.dependency_overrides.clear()


def test_admin_file_lifecycle_download_chunks_and_reprocess(tmp_path):
    container = _container_with_text_file(tmp_path)
    _enable_admin(container, api_key=_SECRET)
    headers = {"X-API-Key": _SECRET}
    try:
        files = client.get("/api/admin/kb/kb1/files", headers=headers).json()
        assert files[0]["enabled"] is True
        assert files[0]["chunk_count"] >= 1
        assert files[0]["size_bytes"] == len(
            b"admin lifecycle chunk text for retrieval and quality preview"
        )
        assert files[0]["status"] == IngestionStatus.ready.value
        assert files[0]["stage"] == IngestionStatus.ready.value
        assert files[0]["progress"] == 100
        assert files[0]["uploaded_at"]
        assert files[0]["created_at"] == files[0]["uploaded_at"]
        assert files[0]["updated_at"]
        uploaded_at = files[0]["uploaded_at"]

        chunks = client.get("/api/admin/files/f1/chunks", headers=headers).json()
        assert chunks["file_id"] == "f1"
        assert chunks["chunks"]
        assert chunks["quality_stats"]["kept"] >= 1

        downloaded = client.get("/api/admin/files/f1/download", headers=headers)
        assert downloaded.status_code == 200
        assert downloaded.content.startswith(b"admin lifecycle")
        assert str(tmp_path) not in str(downloaded.headers)

        container.table_fact_repo.add_many([_table_fact("f1")])
        assert container.table_fact_repo.all("kb1")

        disabled = client.post(
            "/api/admin/files/f1/enable?enabled=false",
            headers=headers,
        )
        assert disabled.status_code == 200
        assert container.jobs["j1"].enabled is False
        assert container.file_store.is_enabled("kb1", "f1") is False
        assert disabled.json()["fields"]["vectors_updated"] == str(files[0]["chunk_count"])
        assert container.vector_store.count(container.collection) == files[0]["chunk_count"]
        assert container.table_fact_repo.all("kb1")
        assert all(
            record.metadata["enabled"] is False
            for record in container.vector_store.list_by_file(container.collection, "f1")
        )
        disabled_pack = container.retrieval_planner.plan("新创碳谷生产什么型号", "kb1")
        assert disabled_pack.table_fact_hits == 0
        assert container.retrieval_planner.plan("admin lifecycle", "kb1").vector_hits == 0

        enabled = client.post("/api/admin/files/f1/enable?enabled=true", headers=headers)
        assert enabled.status_code == 200
        assert container.jobs["j1"].enabled is True
        assert container.file_store.is_enabled("kb1", "f1") is True
        assert enabled.json()["fields"]["vectors_updated"] == str(files[0]["chunk_count"])
        assert container.vector_store.count(container.collection) == files[0]["chunk_count"]
        assert all(
            record.metadata["enabled"] is True
            for record in container.vector_store.list_by_file(container.collection, "f1")
        )
        enabled_pack = container.retrieval_planner.plan("新创碳谷生产什么型号", "kb1")
        assert enabled_pack.table_fact_hits == 1
        assert container.retrieval_planner.plan("admin lifecycle", "kb1").vector_hits >= 1

        reprocessed = client.post("/api/admin/files/f1/reprocess", headers=headers)
        assert reprocessed.status_code == 200
        assert reprocessed.json()["fields"]["status"] == IngestionStatus.ready.value
        files_after_reprocess = client.get("/api/admin/kb/kb1/files", headers=headers).json()
        assert files_after_reprocess[0]["uploaded_at"] == uploaded_at
        assert files_after_reprocess[0]["created_at"] == uploaded_at
        assert files_after_reprocess[0]["updated_at"]
        assert files_after_reprocess[0]["status"] == IngestionStatus.ready.value
        assert files_after_reprocess[0]["stage"] == IngestionStatus.ready.value
        assert files_after_reprocess[0]["progress"] == 100

        deleted = client.delete("/api/admin/files/f1", headers=headers)
        assert deleted.status_code == 200
        assert "j1" not in container.jobs
        assert not container.file_store.exists("kb1", "f1", suffix=".txt")
    finally:
        app.dependency_overrides.clear()


def test_admin_reprocess_persists_terminal_state_to_copying_job_store(tmp_path):
    container = _container_with_text_file(tmp_path)
    copied_jobs = _CopyingJobStore()
    copied_jobs["j1"] = container.jobs["j1"]
    container.jobs = copied_jobs
    _enable_admin(container, api_key=_SECRET)
    headers = {"X-API-Key": _SECRET}
    try:
        response = client.post("/api/admin/files/f1/reprocess", headers=headers)

        assert response.status_code == 200
        assert container.jobs["j1"].status is IngestionStatus.ready
        assert container.jobs["j1"].stage == IngestionStatus.ready.value
        assert container.jobs["j1"].progress == 100
    finally:
        app.dependency_overrides.clear()


def test_admin_reprocess_failure_restores_job_quality_vectors_and_facts(tmp_path):
    container = _container_with_text_file(tmp_path)
    old_job = container.jobs["j1"].model_copy(deep=True)
    old_quality = dict(container.file_quality_stats["f1"])
    old_records = [
        record.model_copy(deep=True)
        for record in container.vector_store.list_by_file(container.collection, "f1")
    ]
    old_fact = _table_fact("f1")
    container.table_fact_repo.add_many([old_fact])
    container.ingestion_service._retrieval_verifier = _FailingVerifier()
    _enable_admin(container, api_key=_SECRET)
    headers = {"X-API-Key": _SECRET}
    try:
        response = client.post("/api/admin/files/f1/reprocess", headers=headers)

        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "reprocess_failed"
        restored = container.jobs["j1"]
        assert restored.status is old_job.status
        assert restored.enabled is old_job.enabled
        assert restored.content_hash == old_job.content_hash
        assert container.file_store.is_enabled("kb1", "f1") is old_job.enabled
        assert container.file_quality_stats["f1"] == old_quality
        assert [
            record.model_dump()
            for record in container.vector_store.list_by_file(container.collection, "f1")
        ] == [record.model_dump() for record in old_records]
        assert [fact.fact_id for fact in container.table_fact_repo.all("kb1")] == [old_fact.fact_id]
    finally:
        app.dependency_overrides.clear()


def test_admin_delete_kb_retains_files_but_blocks_access_and_id_reuse(tmp_path):
    container = _container_with_text_file(tmp_path)
    _enable_admin(container, api_key=_SECRET)
    headers = {"X-API-Key": _SECRET}
    try:
        assert client.post("/api/admin/kb/kb1/archive").status_code == 401
        assert container.document_available("kb1", "f1")
        vectors = container.vector_store.count(container.collection)
        deleted = client.delete("/api/admin/kb/kb1", headers=headers)

        assert deleted.status_code == 200
        assert container.kb_registry.get("kb1") is None
        assert "j1" in container.jobs
        assert container.vector_store.count(container.collection) == vectors
        assert container.file_store.exists("kb1", "f1", suffix=".txt")
        assert not container.document_available("kb1", "f1")
        assert client.get("/api/admin/kb", headers=headers).json() == []
        assert client.get("/api/admin/summary", headers=headers).json()["file_count"] == 0
        assert client.get("/api/admin/files/f1", headers=headers).status_code == 404
        assert client.post("/api/admin/kb/kb1/archive", headers=headers).status_code == 404
        assert (
            client.post(
                "/api/admin/kb", json={"kb_id": "kb1", "name": "Other"}, headers=headers
            ).status_code
            == 409
        )
    finally:
        app.dependency_overrides.clear()


def test_archive_restore_and_purge_are_scoped_and_retryable(tmp_path, monkeypatch):
    from app.infrastructure.persistence.sqlite_knowledge_base_purge import SqliteKnowledgeBasePurge
    from app.infrastructure.persistence.tables import EvidenceRow, KnowledgeBasePurgeRow, OutboxRow

    container = _container_with_text_file(tmp_path)
    engine = make_engine(f"sqlite:///{(tmp_path / 'archive.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    registry = container.kb_registry = SqliteKnowledgeRegistry(sessions)
    registry.create("kb1", "First")
    registry.create("kb2", "Second")
    files = container.file_store
    files.save("kb2", "f1", b"keep", suffix=".txt")
    jobs = SqliteIngestionJobStore(sessions)
    jobs["j1"] = container.jobs["j1"]
    container.jobs = jobs
    container.knowledge_base_purge = SqliteKnowledgeBasePurge(sessions, files, None, None)
    _enable_admin(container, api_key=_SECRET)
    headers = {"X-API-Key": _SECRET}
    root = "/api/admin/kb/kb1"
    body = {"confirm_kb_id": "kb1", "row_version": 1}

    def purge():
        return client.post(root + "/purge", headers=headers, json=body)

    try:
        assert purge().status_code == 409
        assert client.post(root + "/archive", headers=headers).status_code == 200
        archived = client.get("/api/admin/kb/archived", headers=headers).json()
        assert archived[0]["row_version"] == 1
        assert client.post(root + "/restore", headers=headers, json={"row_version": 1}).is_success
        assert registry.get("kb1") and files.read("kb1", "f1")
        assert client.post(root + "/archive", headers=headers).is_success
        assert purge().status_code == 409
        body["row_version"] = 3
        body["confirm_kb_id"] = "kb2"
        assert purge().status_code == 409
        body["confirm_kb_id"] = "kb1"
        with sessions() as session:
            session.add(EvidenceRow(request_id="protected", kb_id="kb1"))
            session.commit()
        assert "证据" in purge().json()["detail"]
        assert files.read("kb1", "f1")
        with sessions() as session:
            session.delete(session.get(EvidenceRow, "protected"))
            session.commit()
        with monkeypatch.context() as patcher:
            patcher.setattr(files, "clear_kb_state", lambda _: (_ for _ in ()).throw(OSError()))
            assert purge().status_code == 503
        assert registry.archived()[0][1] is True
        assert not registry.restore("kb1", 3)
        extra = files.save("kb1", "new-file", b"outside the original plan", suffix=".txt")
        assert purge().status_code == 409
        assert extra.read_bytes() == b"outside the original plan"
        extra.unlink()
        assert purge().status_code == 200
        assert purge().status_code == 409
        assert registry.archived() == []
        assert registry.get("kb1") is None
        assert files.read("kb1", "f1") is None
        assert files.read("kb2", "f1") == b"keep"
        assert "j1" not in jobs
        with sessions() as session:
            assert session.get(KnowledgeBasePurgeRow, "kb1").completed_at
            assert session.query(OutboxRow).one().payload_json["query_type"] == "admin_kb_purge"
        assert (
            client.post(
                "/api/admin/kb",
                headers=headers,
                json={
                    "kb_id": "kb1",
                    "name": "Reused",
                },
            ).status_code
            == 409
        )
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_admin_vector_collections_and_clear_writes_audit(tmp_path):
    container = _container_with_text_file(tmp_path)
    container.observability_sink = JsonlSink(tmp_path / "logs")
    _enable_admin(container, api_key=_SECRET)
    headers = {"X-API-Key": _SECRET}
    try:
        collections = client.get("/api/admin/vector/collections", headers=headers)
        assert collections.status_code == 200
        assert collections.json()[0]["vector_count"] >= 1

        cleared = client.post("/api/admin/vector/clear", headers=headers)
        assert cleared.status_code == 200
        assert container.vector_store.count(container.collection) == 0
        audit = container.observability_sink.read_audit()
        assert audit[-1].query_id == "vector_clear"
        assert audit[-1].outcome == "ok"
    finally:
        app.dependency_overrides.clear()


def test_admin_file_uses_staging_records_for_chunk_count_and_lifecycle(tmp_path):
    container = _container_with_text_file(tmp_path)
    staging_collection = "kb_kb1_staging"
    source_records = container.vector_store.list_by_file(container.collection, "f1")
    container.vector_store.delete_by_file(container.collection, "f1")
    container.vector_store.upsert(staging_collection, source_records)
    container.ingestion_service._collection_resolver = lambda _kb_id: staging_collection
    _enable_admin(container, api_key=_SECRET)
    headers = {"X-API-Key": _SECRET}
    try:
        files = client.get("/api/admin/kb/kb1/files", headers=headers).json()
        assert files[0]["chunk_count"] == len(source_records)

        chunks = client.get("/api/admin/files/f1/chunks", headers=headers).json()
        assert len(chunks["chunks"]) == len(source_records)

        disabled = client.post("/api/admin/files/f1/enable?enabled=false", headers=headers)
        assert disabled.status_code == 200
        assert all(
            record.metadata["enabled"] is False
            for record in container.vector_store.list_by_file(staging_collection, "f1")
        )

        deleted = client.delete("/api/admin/files/f1", headers=headers)
        assert deleted.status_code == 200
        assert container.vector_store.list_by_file(staging_collection, "f1") == []
    finally:
        app.dependency_overrides.clear()


def test_admin_release_delete_creates_tombstone_change_without_deleting_legacy_data(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
):
    container = _container_with_text_file(tmp_path)
    container.table_fact_repo.add_many([_table_fact("f1")])
    store = _FakeDocumentStore({("kb1", "f1")})
    service = _FakeDeleteChangeService(store)
    _enable_release_admin(container, service=service, store=store)
    _enable_admin(container, api_key=_SECRET)
    headers = {"X-API-Key": _SECRET}
    raw_before = container.file_store.read("kb1", "f1")
    vectors_before = [
        record.model_dump()
        for record in container.vector_store.list_by_file(container.collection, "f1")
    ]
    facts_before = [fact.model_dump() for fact in container.table_fact_repo.all("kb1")]
    job_before = container.jobs["j1"].model_copy(deep=True)

    def forbidden_delete(*_args, **_kwargs):
        raise AssertionError("release delete called a destructive legacy operation")

    monkeypatch.setattr(container.vector_store, "delete_by_file", forbidden_delete)
    monkeypatch.setattr(container.table_fact_repo, "delete_by_file", forbidden_delete)
    monkeypatch.setattr(container.file_store, "delete", forbidden_delete)
    monkeypatch.setattr(container.jobs, "pop", forbidden_delete)
    try:
        response = client.delete("/api/admin/files/f1", headers=headers)

        assert response.status_code == 200
        assert response.json()["fields"] == {
            "change_job_id": "change-delete-1",
            "content_version_id": "content-delete-1",
            "status": "succeeded",
        }
        assert len(service.calls) == 1
        assert service.calls[0][:2] == ("kb1", "f1")
        assert service.calls[0][2]
        assert response.headers["idempotency-key"] == service.calls[0][2]
        assert store.lookups == [("kb1", "f1")]
        assert container.file_store.read("kb1", "f1") == raw_before
        assert [
            record.model_dump()
            for record in container.vector_store.list_by_file(container.collection, "f1")
        ] == vectors_before
        assert [fact.model_dump() for fact in container.table_fact_repo.all("kb1")] == facts_before
        assert container.jobs["j1"] == job_before
    finally:
        app.dependency_overrides.clear()


def test_admin_release_delete_real_sqlite_tombstones_without_physical_deletion(tmp_path):
    container = _container_with_text_file(tmp_path)
    container.table_fact_repo.add_many([_table_fact("f1")])
    engine = make_engine(f"sqlite:///{(tmp_path / 'release-state.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    registry = SqliteKnowledgeRegistry(sessions)
    registry.create("kb1", "KB One")
    store = SqliteKnowledgeBaseChangeStore(sessions)
    ids = iter(
        [
            "seed-change-job",
            "f1",
            "seed-revision",
            "seed-content-version",
            "delete-change-job",
            "delete-content-version",
        ]
    )
    service = KnowledgeBaseChangeService(
        store,
        container.file_store,
        id_factory=lambda: next(ids),
        retention_days=360,
    )
    raw_before = container.file_store.read("kb1", "f1")
    assert raw_before is not None
    seeded = service.add_document(
        "kb1",
        idempotency_key="seed-admin-delete",
        content=raw_before,
        display_name="source.txt",
        media_type="text/plain",
    )
    assert seeded.status == "succeeded"
    assert seeded.change.document_id == "f1"
    persisted_jobs = SqliteIngestionJobStore(sessions)
    persisted_jobs["j1"] = container.jobs["j1"]
    container.jobs = persisted_jobs

    _enable_release_admin(container, service=service, store=store)
    _enable_admin(container, api_key=_SECRET)
    raw_file_count_before = sum(1 for path in (tmp_path / "raw").rglob("*") if path.is_file())
    vector_count_before = container.vector_store.count(container.collection)
    fact_count_before = len(container.table_fact_repo.all("kb1"))
    job_count_before = len(container.jobs)
    try:
        assert container.document_available("kb1", "f1") is True

        response = client.delete(
            "/api/admin/files/f1",
            headers={
                "X-API-Key": _SECRET,
                "Idempotency-Key": "sqlite-delete-key",
            },
        )

        assert response.status_code == 200
        assert response.json()["fields"]["status"] == "succeeded"
        document = store.get_document("kb1", "f1")
        assert document is not None and document.tombstoned_at is not None
        assert container.document_available("kb1", "f1") is False
        assert container.file_store.read("kb1", "f1") == raw_before
        assert sum(1 for path in (tmp_path / "raw").rglob("*") if path.is_file()) == (
            raw_file_count_before
        )
        assert container.vector_store.count(container.collection) == vector_count_before
        assert len(container.table_fact_repo.all("kb1")) == fact_count_before
        assert len(container.jobs) == job_count_before
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_admin_release_reprocess_real_sqlite_creates_candidate_revision(tmp_path):
    container = _container_with_text_file(tmp_path)
    engine = make_engine(f"sqlite:///{(tmp_path / 'release-reprocess.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    registry = SqliteKnowledgeRegistry(sessions)
    registry.create("kb1", "KB One")
    store = SqliteKnowledgeBaseChangeStore(sessions)
    ids = iter(
        [
            "seed-change-job",
            "f1",
            "seed-revision",
            "seed-content-version",
            "replace-change-job",
            "replace-revision",
            "replace-content-version",
        ]
    )
    service = KnowledgeBaseChangeService(
        store,
        container.file_store,
        id_factory=lambda: next(ids),
        retention_days=360,
    )
    raw_before = container.file_store.read("kb1", "f1")
    assert raw_before is not None
    seeded = service.add_document(
        "kb1",
        idempotency_key="seed-admin-reprocess",
        content=raw_before,
        display_name="source.txt",
        media_type="text/plain",
    )
    assert seeded.status == "succeeded"
    first_content_version = store.get_content_version("kb1", seeded.result_content_version_id or "")
    assert first_content_version is not None

    _enable_release_admin(container, service=service, store=store)
    _enable_admin(container, api_key=_SECRET)
    vector_count_before = container.vector_store.count(container.collection)
    try:
        response = client.post(
            "/api/admin/files/f1/reprocess?kb_id=kb1",
            headers={
                "X-API-Key": _SECRET,
                "Idempotency-Key": "sqlite-reprocess-key",
            },
        )

        assert response.status_code == 200
        assert response.json()["fields"] == {
            "change_job_id": "replace-change-job",
            "content_version_id": "replace-content-version",
            "status": "succeeded",
        }
        replacement = store.get_content_version("kb1", "replace-content-version")
        assert replacement is not None
        assert replacement.manifest[0].revision_number == 2
        assert (
            replacement.manifest[0].content_hash == first_content_version.manifest[0].content_hash
        )
        assert container.file_store.read("kb1", "f1") == raw_before
        assert container.vector_store.count(container.collection) == vector_count_before
        kb = registry.get("kb1")
        assert kb is not None
        assert kb.active_release_id is None
        assert kb.row_version == 0
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_admin_release_delete_rejects_cross_source_kb_scope_ambiguity(tmp_path):
    container = _container_with_text_file(tmp_path)
    container.kb_registry.create("kb2", "KB Two")
    store = _FakeDocumentStore({("kb2", "f1")})
    service = _FakeDeleteChangeService(store)
    _enable_release_admin(container, service=service, store=store)
    _enable_admin(container, api_key=_SECRET)
    try:
        response = client.delete("/api/admin/files/f1", headers={"X-API-Key": _SECRET})

        assert response.status_code == 409
        assert response.json()["detail"]["code"] == ("KNOWLEDGE_BASE_DOCUMENT_SCOPE_AMBIGUOUS")
        assert service.calls == []
        assert container.file_store.read("kb1", "f1") is not None
        assert "j1" in container.jobs
    finally:
        app.dependency_overrides.clear()


def test_admin_release_delete_falls_back_to_unambiguous_legacy_job(tmp_path):
    container = _container_with_text_file(tmp_path)
    store = _FakeDocumentStore(set())
    service = _FakeDeleteChangeService(store)
    _enable_release_admin(container, service=service, store=store)
    _enable_admin(container, api_key=_SECRET)
    try:
        response = client.delete(
            "/api/admin/files/f1",
            headers={
                "X-API-Key": _SECRET,
                "Idempotency-Key": "admin-delete-replay-1",
            },
        )

        assert response.status_code == 200
        assert service.calls[0][:2] == ("kb1", "f1")
        assert service.calls[0][2] == "admin-delete-replay-1"
        assert response.headers["idempotency-key"] == "admin-delete-replay-1"
        assert "j1" in container.jobs
    finally:
        app.dependency_overrides.clear()


def test_admin_release_delete_replays_caller_idempotency_key_without_legacy_mutation(tmp_path):
    container = _container_with_text_file(tmp_path)
    store = _FakeDocumentStore({("kb1", "f1")})
    service = _FakeDeleteChangeService(store)
    _enable_release_admin(container, service=service, store=store)
    _enable_admin(container, api_key=_SECRET)
    headers = {
        "X-API-Key": _SECRET,
        "Idempotency-Key": "admin-delete-replay-1",
    }
    try:
        first = client.delete("/api/admin/files/f1", headers=headers)
        second = client.delete("/api/admin/files/f1", headers=headers)

        assert first.status_code == second.status_code == 200
        assert first.json() == second.json()
        assert first.headers["idempotency-key"] == "admin-delete-replay-1"
        assert second.headers["idempotency-key"] == "admin-delete-replay-1"
        assert [call[2] for call in service.calls] == [
            "admin-delete-replay-1",
            "admin-delete-replay-1",
        ]
        assert container.file_store.read("kb1", "f1") is not None
        assert "j1" in container.jobs
    finally:
        app.dependency_overrides.clear()


def test_admin_release_reprocess_creates_versioned_replace_without_legacy_mutation(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
):
    container = _container_with_text_file(tmp_path)
    store = _FakeDocumentStore({("kb1", "f1")})
    service = _FakeDeleteChangeService(store)
    _enable_release_admin(container, service=service, store=store)
    _enable_admin(container, api_key=_SECRET)
    raw_before = container.file_store.read("kb1", "f1")
    vectors_before = [
        record.model_dump()
        for record in container.vector_store.list_by_file(container.collection, "f1")
    ]
    job_before = container.jobs["j1"].model_copy(deep=True)

    def forbidden_mutation(*_args, **_kwargs):
        raise AssertionError("release reprocess reached a legacy mutation")

    for target, name in (
        (container.file_store, "set_enabled"),
        (container.vector_store, "delete_by_file"),
        (container.vector_store, "set_file_enabled"),
        (container.table_fact_repo, "delete_by_file"),
        (container.ingestion_service, "ingest"),
        (container.jobs, "pop"),
    ):
        monkeypatch.setattr(target, name, forbidden_mutation)
    try:
        response = client.post(
            "/api/admin/files/f1/reprocess",
            headers={
                "X-API-Key": _SECRET,
                "Idempotency-Key": "admin-reprocess-1",
            },
        )

        assert response.status_code == 200
        assert response.headers["idempotency-key"] == "admin-reprocess-1"
        assert response.json()["detail"] == "created reprocess change for file f1"
        assert response.json()["fields"] == {
            "change_job_id": "change-replace-1",
            "content_version_id": "content-replace-1",
            "status": "succeeded",
        }
        assert service.replace_calls == [
            ("kb1", "f1", "admin-reprocess-1", raw_before, "text/plain")
        ]
        assert container.file_store.read("kb1", "f1") == raw_before
        assert [
            record.model_dump()
            for record in container.vector_store.list_by_file(container.collection, "f1")
        ] == vectors_before
        assert container.jobs["j1"] == job_before
    finally:
        app.dependency_overrides.clear()


def test_admin_release_reprocess_repairs_unversioned_legacy_job(tmp_path):
    container = _container_with_text_file(tmp_path)
    store = _FakeDocumentStore(set())
    service = _FakeDeleteChangeService(store)
    _enable_release_admin(container, service=service, store=store)
    _enable_admin(container, api_key=_SECRET)
    try:
        response = client.post(
            "/api/admin/files/f1/reprocess?kb_id=kb1",
            headers={
                "X-API-Key": _SECRET,
                "Idempotency-Key": "legacy-repair-1",
            },
        )

        assert response.status_code == 200
        assert response.headers["idempotency-key"] == "legacy-repair-1"
        assert response.json()["detail"] == "reprocessed file f1"
        assert response.json()["fields"]["status"] == IngestionStatus.ready.value
        assert container.jobs["j1"].status is IngestionStatus.ready
        assert (
            container.jobs["j1"].content_hash
            == hashlib.sha256(container.file_store.read("kb1", "f1") or b"").hexdigest()
        )
        assert service.replace_calls == []
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "job_overrides",
    [
        {"kb_id": "kb-other"},
        {"idempotency_key": "other-key"},
        {
            "change": SimpleNamespace(
                change_type="rename_document",
                document_id="f1",
            )
        },
        {
            "change": SimpleNamespace(
                change_type="delete_document",
                document_id="other-file",
            )
        },
    ],
)
def test_admin_release_delete_rejects_unbound_change_job_result(
    tmp_path,
    job_overrides,
):
    container = _container_with_text_file(tmp_path)
    store = _FakeDocumentStore({("kb1", "f1")})
    service = _FakeDeleteChangeService(store, job_overrides=job_overrides)
    _enable_release_admin(container, service=service, store=store)
    _enable_admin(container, api_key=_SECRET)
    headers = {
        "X-API-Key": _SECRET,
        "Idempotency-Key": "bound-delete-key",
    }
    try:
        response = client.delete("/api/admin/files/f1", headers=headers)

        assert response.status_code == 503
        assert response.json()["detail"] == {
            "code": "KNOWLEDGE_BASE_RELEASE_PIPELINE_UNAVAILABLE",
            "message": "knowledge base release pipeline unavailable",
        }
        assert response.headers["idempotency-key"] == "bound-delete-key"
        assert len(service.calls) == 1
        assert container.file_store.read("kb1", "f1") is not None
        assert "j1" in container.jobs
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("control", ["\x00", "\t", "\n", "\r", "\x1f", "\x7f"])
def test_admin_idempotency_key_rejects_control_characters(control):
    with pytest.raises(HTTPException) as caught:
        _prepare_idempotency_key(f"safe{control}unsafe")

    assert caught.value.status_code == 422
    assert caught.value.detail["code"] == "INVALID_IDEMPOTENCY_KEY"


@pytest.mark.parametrize("ambiguous_source", ["version_store", "legacy_jobs"])
def test_admin_release_delete_rejects_ambiguous_kb_scope(tmp_path, ambiguous_source):
    container = _container_with_text_file(tmp_path)
    container.kb_registry.create("kb2", "KB Two")
    if ambiguous_source == "version_store":
        store = _FakeDocumentStore({("kb1", "f1"), ("kb2", "f1")})
    else:
        store = _FakeDocumentStore(set())
        container.jobs["j2"] = IngestionJob(
            job_id="j2",
            kb_id="kb2",
            file_id="f1",
            file_name="other.txt",
            content_type="text/plain",
        )
    service = _FakeDeleteChangeService(store)
    _enable_release_admin(container, service=service, store=store)
    _enable_admin(container, api_key=_SECRET)
    try:
        response = client.delete("/api/admin/files/f1", headers={"X-API-Key": _SECRET})

        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "KNOWLEDGE_BASE_DOCUMENT_SCOPE_AMBIGUOUS"
        assert service.calls == []
        assert container.file_store.read("kb1", "f1") is not None
        assert "j1" in container.jobs
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("missing_dependency", ["service", "store"])
def test_admin_release_delete_fails_closed_when_dependency_is_missing(
    tmp_path,
    missing_dependency,
):
    container = _container_with_text_file(tmp_path)
    store = _FakeDocumentStore({("kb1", "f1")})
    service = _FakeDeleteChangeService(store)
    _enable_release_admin(container, service=service, store=store)
    setattr(container, f"knowledge_base_change_{missing_dependency}", None)
    _enable_admin(container, api_key=_SECRET)
    try:
        response = client.delete("/api/admin/files/f1", headers={"X-API-Key": _SECRET})

        assert response.status_code == 503
        assert response.json()["detail"] == {
            "code": "KNOWLEDGE_BASE_RELEASE_PIPELINE_UNAVAILABLE",
            "message": "knowledge base release pipeline unavailable",
        }
        assert service.calls == []
        assert container.file_store.read("kb1", "f1") is not None
        assert "j1" in container.jobs
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("delete", "/api/admin/kb/kb1"),
        ("post", "/api/admin/kb/kb1/archive"),
        ("post", "/api/admin/vector/clear"),
    ],
)
def test_admin_release_pipeline_archives_kb_and_rejects_vector_clear_without_legacy_mutation(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
    method,
    path,
):
    container = _container_with_text_file(tmp_path)
    container.observability_sink = JsonlSink(tmp_path / "logs")
    store = _FakeDocumentStore({("kb1", "f1")})
    service = _FakeDeleteChangeService(store)
    _enable_release_admin(container, service=service, store=store)
    _enable_admin(container, api_key=_SECRET)
    vectors_before = container.vector_store.count(container.collection)

    def forbidden_mutation(*_args, **_kwargs):
        raise AssertionError("unsafe release-pipeline operation reached a legacy mutation")

    for target, name in (
        (container.file_store, "delete"),
        (container.file_store, "delete_kb"),
        (container.file_store, "set_enabled"),
        (container.vector_store, "clear"),
        (container.vector_store, "delete_by_file"),
        (container.vector_store, "set_file_enabled"),
        (container.table_fact_repo, "delete_by_file"),
        (container.ingestion_service, "ingest"),
        (container.jobs, "pop"),
    ):
        monkeypatch.setattr(target, name, forbidden_mutation)
    try:
        response = getattr(client, method)(path, headers={"X-API-Key": _SECRET})

        if path == "/api/admin/vector/clear":
            assert response.status_code == 409
            assert response.json()["detail"]["code"] == (
                "KNOWLEDGE_BASE_RELEASE_PIPELINE_UNSUPPORTED_OPERATION"
            )
            assert container.kb_registry.get("kb1") is not None
        else:
            assert response.status_code == 200
            assert response.json()["fields"]["kb_id"] == "kb1"
            assert container.kb_registry.get("kb1") is None
            assert container.observability_sink.read_audit()[-1].query_type == "admin_kb_archive"
        assert container.jobs["j1"].enabled is True
        assert container.file_store.is_enabled("kb1", "f1") is True
        assert container.file_store.read("kb1", "f1") is not None
        assert container.vector_store.count(container.collection) == vectors_before
        assert service.calls == []
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("enabled", [False, True])
def test_admin_release_pipeline_creates_versioned_enable_change(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
    enabled: bool,
):
    container = _container_with_text_file(tmp_path)
    store = _FakeDocumentStore({("kb1", "f1")})
    service = _FakeDeleteChangeService(store)
    _enable_release_admin(container, service=service, store=store)
    _enable_admin(container, api_key=_SECRET)

    def forbidden_legacy_mutation(*_args, **_kwargs):
        raise AssertionError("release enable change reached a legacy mutation")

    monkeypatch.setattr(container.file_store, "set_enabled", forbidden_legacy_mutation)
    monkeypatch.setattr(container.vector_store, "set_file_enabled", forbidden_legacy_mutation)
    try:
        response = client.post(
            f"/api/admin/files/f1/enable?enabled={str(enabled).lower()}&kb_id=kb1",
            headers={"X-API-Key": _SECRET, "Idempotency-Key": f"enabled-{enabled}"},
        )

        assert response.status_code == 200
        assert response.headers["Idempotency-Key"] == f"enabled-{enabled}"
        assert response.json()["fields"] == {
            "change_job_id": "change-enabled-1",
            "content_version_id": "content-enabled-1",
            "status": "succeeded",
        }
        assert service.enable_calls == [("kb1", "f1", f"enabled-{enabled}", enabled)]
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    ("error", "expected_code"),
    [
        (KnowledgeBaseBaselineRequiredError(), "KNOWLEDGE_BASE_BASELINE_REQUIRED"),
        (
            KnowledgeBaseReleaseError("SECRET_INTERNAL_DOMAIN_CODE"),
            "KNOWLEDGE_BASE_CHANGE_FAILED",
        ),
    ],
)
def test_admin_release_delete_exposes_only_allowlisted_domain_codes(
    tmp_path,
    error,
    expected_code,
):
    container = _container_with_text_file(tmp_path)
    store = _FakeDocumentStore({("kb1", "f1")})
    service = _FakeDeleteChangeService(store, error=error)
    _enable_release_admin(container, service=service, store=store)
    _enable_admin(container, api_key=_SECRET)
    try:
        response = client.delete("/api/admin/files/f1", headers={"X-API-Key": _SECRET})

        assert response.status_code == 409
        assert response.json()["detail"] == {
            "code": expected_code,
            "message": "knowledge base change rejected",
        }
        assert "SECRET_INTERNAL_DOMAIN_CODE" not in response.text
        assert container.file_store.read("kb1", "f1") is not None
        assert "j1" in container.jobs
    finally:
        app.dependency_overrides.clear()


def _container_with_text_file(tmp_path) -> Container:
    container = _test_container()
    container.file_store = FileStore(tmp_path / "raw")
    container.kb_registry.create("kb1", "KB One")
    text = b"admin lifecycle chunk text for retrieval and quality preview"
    path = container.file_store.save("kb1", "f1", text, suffix=".txt")
    job = IngestionJob(
        job_id="j1",
        kb_id="kb1",
        file_id="f1",
        file_name="source.txt",
        content_type="text/plain",
    )
    container.jobs[job.job_id] = job
    result = container.ingestion_service.ingest(job, str(path))
    assert result.job.status is IngestionStatus.ready
    assert result.quality_stats is not None
    container.file_quality_stats[job.file_id] = result.quality_stats
    return container


def _table_fact(file_id: str) -> TableFact:
    return TableFact(
        fact_id=f"{file_id}:row1",
        kb_id="kb1",
        file_id=file_id,
        table_id="t1",
        row_id="row1",
        company="新创碳谷",
        product_model="T700",
        row_text="新创碳谷 T700",
    )


def _enable_admin(container: Container, *, api_key: str) -> None:
    app.dependency_overrides[require_flag("ui")] = lambda: None
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[get_settings] = lambda: Settings(
        api_key=api_key, admin_role="admin", persistence_backend="memory", _env_file=None
    )


def _test_container() -> Container:
    settings = Settings(
        api_key=_SECRET,
        admin_role="admin",
        persistence_backend="memory",
        _env_file=None,
    )
    with (
        patch.dict("os.environ", {"FF_V2_KNOWLEDGE_BASE_RELEASE_PIPELINE": "false"}),
        patch("app.application.bootstrap.container.get_settings", return_value=settings),
    ):
        return Container()


def _parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class _CopyingJobStore(InMemoryIngestionJobStore):
    """Models durable stores, which persist values rather than references."""

    def __setitem__(self, job_id: str, job: IngestionJob) -> None:
        super().__setitem__(job_id, job.model_copy(deep=True))


class _FailingVerifier:
    def verify(self, _request):
        raise RuntimeError("forced admin verification failure")


class _FakeDocumentStore:
    def __init__(self, documents: set[tuple[str, str]]) -> None:
        self.documents = documents
        self.lookups: list[tuple[str, str]] = []

    def get_document(self, kb_id: str, document_id: str):
        self.lookups.append((kb_id, document_id))
        if (kb_id, document_id) not in self.documents:
            return None
        return SimpleNamespace(kb_id=kb_id, document_id=document_id)


class _FakeReleaseReadStore:
    def __init__(self, *, kb_id: str, item: object, revision: object) -> None:
        self.kb_id = kb_id
        self.item = item
        self.revision = revision
        self.document = KnowledgeBaseDocument(
            kb_id=kb_id,
            document_id=item.document_id,
            created_at=revision.created_at,
        )
        self.content_version = SimpleNamespace(
            kb_id=kb_id,
            content_version_id="content-active-1",
            manifest=(item,),
            manifest_hash="a" * 64,
        )

    def inspect_head(self, kb_id: str):
        assert kb_id == self.kb_id
        return SimpleNamespace(kb_id=kb_id, content_version=self.content_version)

    def get_document(self, kb_id: str, document_id: str):
        if kb_id != self.kb_id or document_id != self.item.document_id:
            return None
        return self.document

    def get_revision(self, kb_id: str, revision_id: str):
        if kb_id != self.kb_id or revision_id != self.revision.revision_id:
            return None
        return self.revision


class _FakeReleaseVersionStore:
    def __init__(self, *, kb_id: str, content_version: object) -> None:
        self.kb_id = kb_id
        self.content_version = content_version

    def get_active_release(self, kb_id: str):
        if kb_id != self.kb_id:
            return None
        return SimpleNamespace(
            kb_id=kb_id,
            status="ready",
            content_version_id=self.content_version.content_version_id,
            document_index_version_id="document-index-active-1",
        )

    def get_content_version(self, kb_id: str, content_version_id: str):
        if kb_id != self.kb_id or content_version_id != self.content_version.content_version_id:
            return None
        return self.content_version


class _FakeReleaseArtifactReader:
    def __init__(self, *, kb_id: str, document_id: str, backend_ref: str) -> None:
        self.kb_id = kb_id
        self.document_id = document_id
        self.backend_ref = backend_ref

    def resolve_document_index_artifact(self, kb_id: str, document_index_version_id: str):
        assert kb_id == self.kb_id
        assert document_index_version_id == "document-index-active-1"
        return (
            SimpleNamespace(
                kb_id=kb_id,
                content_version_id="content-active-1",
                document_ids=(self.document_id,),
            ),
            self.backend_ref,
        )


class _FakeDeleteChangeService:
    def __init__(
        self,
        store: _FakeDocumentStore,
        *,
        error: Exception | None = None,
        job_overrides: dict[str, object] | None = None,
    ) -> None:
        self.store = store
        self.error = error
        self.job_overrides = job_overrides or {}
        self.calls: list[tuple[str, str, str]] = []
        self.replace_calls: list[tuple[str, str, str, bytes, str]] = []
        self.enable_calls: list[tuple[str, str, str, bool]] = []

    def delete_document(
        self,
        kb_id: str,
        document_id: str,
        *,
        idempotency_key: str,
    ):
        self.calls.append((kb_id, document_id, idempotency_key))
        if self.error is not None:
            raise self.error
        result = {
            "change_job_id": "change-delete-1",
            "result_content_version_id": "content-delete-1",
            "status": "succeeded",
            "kb_id": kb_id,
            "idempotency_key": idempotency_key,
            "change": SimpleNamespace(
                change_type="delete_document",
                document_id=document_id,
            ),
        }
        result.update(self.job_overrides)
        return SimpleNamespace(**result)

    def replace_document(
        self,
        kb_id: str,
        document_id: str,
        *,
        idempotency_key: str,
        content: bytes,
        media_type: str,
    ):
        self.replace_calls.append((kb_id, document_id, idempotency_key, content, media_type))
        return SimpleNamespace(
            change_job_id="change-replace-1",
            result_content_version_id="content-replace-1",
            status="succeeded",
            kb_id=kb_id,
            idempotency_key=idempotency_key,
            change=SimpleNamespace(
                change_type="replace_document",
                document_id=document_id,
                content_hash=hashlib.sha256(content).hexdigest(),
            ),
        )

    def set_document_enabled(
        self,
        kb_id: str,
        document_id: str,
        *,
        idempotency_key: str,
        enabled: bool,
    ):
        self.enable_calls.append((kb_id, document_id, idempotency_key, enabled))
        return SimpleNamespace(
            change_job_id="change-enabled-1",
            result_content_version_id="content-enabled-1",
            status="succeeded",
            kb_id=kb_id,
            idempotency_key=idempotency_key,
            change=SimpleNamespace(
                change_type="set_document_enabled",
                document_id=document_id,
                enabled=enabled,
            ),
        )


def _enable_release_admin(
    container: Container,
    *,
    service: object,
    store: object,
) -> None:
    container.knowledge_base_release_pipeline_enabled = True
    container.knowledge_base_change_service = service
    container.knowledge_base_change_store = store


def test_admin_can_preview_exact_candidate_without_active_release_or_index_writes(
    tmp_path, monkeypatch
):
    container = _container_with_text_file(tmp_path)
    document_id = "candidate-document"
    payload = ("Candidate document text for preview. " * 10).encode()
    blob = container.file_store.save_revision_blob("kb1", payload)
    now = datetime.now(UTC)
    item = ContentVersionManifestItem(
        document_id=document_id,
        revision_id="candidate-revision",
        revision_number=1,
        content_hash=blob.content_hash,
        display_name="candidate.txt",
        enabled=True,
    )
    revision = DocumentRevision(
        kb_id="kb1",
        document_id=document_id,
        revision_id=item.revision_id,
        revision_number=1,
        content_hash=blob.content_hash,
        byte_size=len(payload),
        media_type="text/plain",
        storage_ref=blob.storage_ref,
        created_at=now,
        retain_until=now + timedelta(days=360),
    )
    store = _FakeReleaseReadStore(kb_id="kb1", item=item, revision=revision)
    _enable_release_admin(container, store=store, service=object())
    container.knowledge_base_version_store = SimpleNamespace(get_active_release=lambda _: None)
    container.knowledge_base_candidate_artifact_reader = object()

    def unexpected_write(*args, **kwargs):
        pytest.fail("candidate preview attempted to write or resolve table facts")

    monkeypatch.setattr(container.vector_store, "upsert", unexpected_write)
    monkeypatch.setattr(
        container.ingestion_service._evidence_builder, "_build_facts", unexpected_write
    )
    base = f"/api/admin/files/{document_id}/chunks"
    headers = {"X-API-Key": _SECRET}
    _enable_admin(container, api_key=_SECRET)
    try:
        assert client.get(base, params={"kb_id": "kb1"}, headers=headers).status_code == 409
        params = {"kb_id": "kb1", "candidate_revision_id": revision.revision_id}
        assert client.get(base, params=params).status_code == 401
        assert (
            client.get(
                base, params={**params, "candidate_revision_id": "stale"}, headers=headers
            ).status_code
            == 404
        )
        preview = client.get(base, params=params, headers=headers)
        assert preview.status_code == 200, preview.json()
        assert preview.headers["cache-control"] == "no-store"
        (chunk,) = preview.json()["chunks"]
        assert chunk["text_preview"] == payload.decode().strip()
    finally:
        app.dependency_overrides.clear()


def test_admin_release_document_actions_use_scoped_revision_and_active_artifact(tmp_path):
    container = _container_with_text_file(tmp_path)
    document_id = "release-document-1"
    payload = b"release-backed source bytes"
    content_hash = hashlib.sha256(payload).hexdigest()
    blob = container.file_store.save_revision_blob(
        "kb1",
        payload,
        expected_content_hash=content_hash,
    )
    now = datetime.now(UTC)
    item = ContentVersionManifestItem(
        document_id=document_id,
        revision_id="revision-active-1",
        revision_number=1,
        content_hash=content_hash,
        display_name="release-source.txt",
        enabled=True,
    )
    revision = DocumentRevision(
        kb_id="kb1",
        document_id=document_id,
        revision_id=item.revision_id,
        revision_number=item.revision_number,
        content_hash=content_hash,
        byte_size=len(payload),
        media_type="text/plain",
        storage_ref=blob.storage_ref,
        created_at=now,
        retain_until=now + timedelta(days=360),
    )
    store = _FakeReleaseReadStore(kb_id="kb1", item=item, revision=revision)
    service = _FakeDeleteChangeService(store)
    backend_ref = "release-active-artifact"
    container.vector_store.upsert(
        backend_ref,
        [
            VectorRecord(
                id="release-chunk-1",
                text="release backed chunk",
                metadata={
                    "kb_id": "kb1",
                    "file_id": document_id,
                    "document_id": document_id,
                    "revision_id": item.revision_id,
                    "revision_number": item.revision_number,
                    "revision_content_hash": content_hash,
                    "content_version_id": store.content_version.content_version_id,
                    "content_manifest_hash": store.content_version.manifest_hash,
                    "enabled": True,
                    "chunk_type": "text",
                    "page": 1,
                },
            )
        ],
    )
    _enable_release_admin(container, service=service, store=store)
    container.knowledge_base_version_store = _FakeReleaseVersionStore(
        kb_id="kb1",
        content_version=store.content_version,
    )
    container.knowledge_base_candidate_artifact_reader = _FakeReleaseArtifactReader(
        kb_id="kb1",
        document_id=document_id,
        backend_ref=backend_ref,
    )
    _enable_admin(container, api_key=_SECRET)
    headers = {"X-API-Key": _SECRET}
    try:
        downloaded = client.get(
            f"/api/admin/files/{document_id}/download?kb_id=kb1",
            headers=headers,
        )
        assert downloaded.status_code == 200
        assert downloaded.content == payload
        assert "release-source.txt" in downloaded.headers["content-disposition"]

        chunks = client.get(
            f"/api/admin/files/{document_id}/chunks?kb_id=kb1",
            headers=headers,
        )
        assert chunks.status_code == 200
        assert chunks.json()["chunks"] == [
            {
                "chunk_id": "release-chunk-1",
                "text_preview": "release backed chunk",
                "chunk_type": "text",
                "page": 1,
                "source_span": None,
            }
        ]

        reprocessed = client.post(
            f"/api/admin/files/{document_id}/reprocess?kb_id=kb1",
            headers={**headers, "Idempotency-Key": "release-reprocess-scoped"},
        )
        assert reprocessed.status_code == 200
        assert service.replace_calls == [
            (
                "kb1",
                document_id,
                "release-reprocess-scoped",
                payload,
                "text/plain",
            )
        ]

        deleted = client.delete(
            f"/api/admin/files/{document_id}?kb_id=kb1",
            headers={**headers, "Idempotency-Key": "release-delete-scoped"},
        )
        assert deleted.status_code == 200
        assert service.calls == [("kb1", document_id, "release-delete-scoped")]
    finally:
        app.dependency_overrides.clear()
