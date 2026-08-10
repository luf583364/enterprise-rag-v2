from pathlib import Path
from types import SimpleNamespace

import pytest

from app.application.container import make_state_session_factory
from app.application.index_rebuild_service import IndexRebuildService
from app.core.app_config import AppConfig
from app.core.config import Settings
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.domain.knowledge_base.index_registry import (
    EmbeddingFingerprintMismatch,
    IndexVersionRegistry,
    staging_collection_name,
)
from app.infrastructure.embedding.factory import build_embedding_provider
from app.infrastructure.embedding.providers import ZhipuEmbeddingProvider
from app.infrastructure.observability.evidence_store import SqliteEvidenceStore
from app.infrastructure.persistence.sqlite_registry import SqliteIngestionJobStore
from app.infrastructure.storage.file_store import FileStore
from app.infrastructure.vector.base import VectorRecord
from app.infrastructure.vector.sqlite_store import SqliteVectorStore


class _FakeIngestionService:
    def __init__(self, vector_store: SqliteVectorStore) -> None:
        self._vector_store = vector_store

    def ingest(self, job, path, *, collection, on_stage=None):
        del path, on_stage
        self._vector_store.upsert(
            collection,
            [
                VectorRecord(
                    id=f"{job.file_id}:chunk-1",
                    text=f"东华能源 {job.file_name} 企业资料",
                    metadata={
                        "kb_id": job.kb_id,
                        "file_id": job.file_id,
                        "file_name": job.file_name,
                        "enabled": True,
                    },
                )
            ],
        )
        return SimpleNamespace(chunk_count=1)


class _FailingIngestionService:
    def ingest(self, job, path, *, collection, on_stage=None):
        del path, collection
        job.status = IngestionStatus.failed
        job.stage = "failed"
        job.error = "embedding unavailable"
        if on_stage is not None:
            on_stage(job)
        return SimpleNamespace(chunk_count=0, error=job.error)


def test_rebuild_activate_and_restart_preserve_active_evidence(tmp_path: Path) -> None:
    database_url = f"sqlite:///{tmp_path / 'state.db'}"
    sessions = make_state_session_factory(database_url)
    jobs = SqliteIngestionJobStore(sessions)
    vectors = SqliteVectorStore(sessions)
    registry = IndexVersionRegistry(sessions)
    files = FileStore(tmp_path / "raw")
    job = IngestionJob(
        job_id="job-1",
        kb_id="test-database",
        file_id="file-1",
        file_name="intro.txt",
        content_type="text/plain",
    )
    jobs[job.job_id] = job
    files.save(job.kb_id, job.file_id, b"intro", suffix=".txt")

    version = IndexRebuildService(
        registry=registry,
        ingestion_service=_FakeIngestionService(vectors),
        vector_store=vectors,
        jobs=jobs,
        file_store=files,
        embedding_fingerprint="zhipu:embedding-3",
    ).rebuild(job.kb_id)
    registry.activate(version["index_id"])
    active_collection = registry.active_collection(job.kb_id)
    first_hits = vectors.query(active_collection, "东华能源", top_k=10)

    restarted_sessions = make_state_session_factory(database_url)
    restarted_registry = IndexVersionRegistry(restarted_sessions)
    restarted_vectors = SqliteVectorStore(restarted_sessions)
    restarted_hits = restarted_vectors.query(
        restarted_registry.active_collection(job.kb_id), "东华能源", top_k=10
    )

    assert active_collection == restarted_registry.active_collection(job.kb_id)
    assert [hit.record.model_dump() for hit in restarted_hits] == [
        hit.record.model_dump() for hit in first_hits
    ]
    active = restarted_registry.active_version(job.kb_id)
    assert active is not None
    assert active["embedding_fingerprint"] == "zhipu:embedding-3"
    assert active["validation_json"]["per_file_chunk_counts"] == {"file-1": 1}


def test_rebuild_fails_before_version_creation_when_raw_file_is_missing(tmp_path: Path) -> None:
    sessions = make_state_session_factory(f"sqlite:///{tmp_path / 'state.db'}")
    jobs = SqliteIngestionJobStore(sessions)
    registry = IndexVersionRegistry(sessions)
    vectors = SqliteVectorStore(sessions)
    job = IngestionJob(
        job_id="job-1",
        kb_id="test-database",
        file_id="missing-file",
        file_name="missing.txt",
        content_type="text/plain",
    )
    jobs[job.job_id] = job

    service = IndexRebuildService(
        registry=registry,
        ingestion_service=_FakeIngestionService(vectors),
        vector_store=vectors,
        jobs=jobs,
        file_store=FileStore(tmp_path / "raw"),
        embedding_fingerprint="zhipu:embedding-3",
    )

    with pytest.raises(ValueError, match="raw files missing"):
        service.rebuild(job.kb_id)
    assert registry.list(job.kb_id) == []


def test_rebuild_failure_is_audited_and_restores_source_job(tmp_path: Path) -> None:
    sessions = make_state_session_factory(f"sqlite:///{tmp_path / 'state.db'}")
    jobs = SqliteIngestionJobStore(sessions)
    registry = IndexVersionRegistry(sessions)
    vectors = SqliteVectorStore(sessions)
    files = FileStore(tmp_path / "raw")
    job = IngestionJob(
        job_id="job-1",
        kb_id="test-database",
        file_id="file-1",
        file_name="intro.txt",
        content_type="text/plain",
        status="ready",
    )
    jobs[job.job_id] = job
    files.save(job.kb_id, job.file_id, b"intro", suffix=".txt")

    service = IndexRebuildService(
        registry=registry,
        ingestion_service=_FailingIngestionService(),
        vector_store=vectors,
        jobs=jobs,
        file_store=files,
        embedding_fingerprint="zhipu:embedding-3",
    )

    with pytest.raises(ValueError, match="embedding unavailable"):
        service.rebuild(job.kb_id)

    version = registry.list(job.kb_id)[0]
    assert version["status"] == "failed"
    assert version["validation_json"] == {"error": "embedding unavailable"}
    restored = next(item for item in jobs.values() if item.job_id == job.job_id)
    assert restored.status.value == "ready"
    assert restored.error is None


def test_active_index_rejects_embedding_fingerprint_mismatch(tmp_path: Path) -> None:
    sessions = make_state_session_factory(f"sqlite:///{tmp_path / 'state.db'}")
    registry = IndexVersionRegistry(sessions)
    version = registry.create_version("test-database", embedding_fingerprint="zhipu:embedding-3")
    registry.mark_ready(version["index_id"], chunk_count=1)
    registry.activate(version["index_id"])

    registry.assert_embedding_compatible("test-database", "zhipu:embedding-3")
    with pytest.raises(EmbeddingFingerprintMismatch, match="fingerprint"):
        registry.assert_embedding_compatible("test-database", "local:bge-small")


def test_sqlite_evidence_hash_survives_store_restart(tmp_path: Path) -> None:
    sessions = make_state_session_factory(f"sqlite:///{tmp_path / 'state.db'}")
    store = SqliteEvidenceStore(sessions)
    store.save(
        request_id="req-1",
        release_id=None,
        kb_id="test-database",
        standalone_query="介绍一下东华能源",
        items=[{"citation_id": "c1", "preview_text": "东华能源成立于1996年"}],
        answer_text="固定回答",
    )
    first = store.get("req-1")
    restarted = SqliteEvidenceStore(
        make_state_session_factory(f"sqlite:///{tmp_path / 'state.db'}")
    )

    assert first is not None
    assert restarted.get("req-1")["content_hash"] == first["content_hash"]


def test_fixed_zhipu_config_disables_local_fallback() -> None:
    settings = Settings(app_env="dev", _env_file=None)
    config = AppConfig(
        embedding={
            "allow_fallback": False,
            "provider_order": ["zhipu", "sentence_transformer"],
            "zhipu": {"api_key": "test-key", "model": "embedding-3"},
            "sentence_transformer": {"model_name": "local-model"},
        }
    )

    provider = build_embedding_provider(settings, config)

    assert isinstance(provider, ZhipuEmbeddingProvider)
    assert provider.fingerprint == "zhipu:embedding-3"
    assert staging_collection_name("test-database") == "kb_test-database_staging"


def test_legacy_upload_is_query_visible_until_versioned_index_exists(tmp_path: Path) -> None:
    sessions = make_state_session_factory(f"sqlite:///{tmp_path / 'state.db'}")
    registry = IndexVersionRegistry(sessions)

    assert registry.ingestion_collection("kb1") == "kb_default"

    version = registry.create_version("kb1", embedding_fingerprint="zhipu:embedding-3")
    registry.mark_ready(version["index_id"], chunk_count=1)
    registry.activate(version["index_id"])

    assert registry.ingestion_collection("kb1") == "kb_kb1_staging"


def test_fixed_zhipu_config_does_not_select_local_when_key_is_missing() -> None:
    settings = Settings(app_env="dev", _env_file=None)
    config = AppConfig(
        embedding={
            "allow_fallback": False,
            "provider_order": ["zhipu", "sentence_transformer"],
            "zhipu": {"api_key": "", "model": "embedding-3"},
            "sentence_transformer": {"model_name": "local-model"},
        }
    )

    assert build_embedding_provider(settings, config) is None
