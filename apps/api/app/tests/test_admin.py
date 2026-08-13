from datetime import datetime
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.application.container import Container, get_container
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.domain.ingestion.job_store import InMemoryIngestionJobStore
from app.domain.table_facts.models import TableFact
from app.infrastructure.observability.jsonl_sink import JsonlSink
from app.infrastructure.storage.file_store import FileStore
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
        assert [fact.fact_id for fact in container.table_fact_repo.all("kb1")] == [
            old_fact.fact_id
        ]
    finally:
        app.dependency_overrides.clear()


def test_admin_delete_kb_cascades_jobs_vectors_and_raw_files(tmp_path):
    container = _container_with_text_file(tmp_path)
    _enable_admin(container, api_key=_SECRET)
    headers = {"X-API-Key": _SECRET}
    try:
        deleted = client.delete("/api/admin/kb/kb1", headers=headers)

        assert deleted.status_code == 200
        assert container.kb_registry.get("kb1") is None
        assert container.jobs == {}
        assert container.vector_store.count(container.collection) == 0
        assert not container.file_store.exists("kb1", "f1", suffix=".txt")
    finally:
        app.dependency_overrides.clear()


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
    with patch("app.application.container.get_settings", return_value=settings):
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
