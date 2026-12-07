from pathlib import Path
import hashlib
from types import SimpleNamespace

import pytest

from app.application.bootstrap.container import make_state_session_factory
from app.application.ingestion.index_rebuild_service import IndexRebuildService
from app.core.app_config import AppConfig
from app.core.config import Settings
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.domain.table_facts.models import TableFact
from app.domain.table_facts.repository import InMemoryTableFactRepository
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
    def __init__(
        self,
        vector_store: SqliteVectorStore,
        facts: InMemoryTableFactRepository | None = None,
    ) -> None:
        self._vector_store = vector_store
        self._facts = facts
        self.seen_jobs = []

    def ingest(self, job, path, *, collection, publish_facts=False, on_stage=None):
        del path, on_stage
        assert publish_facts is False
        self.seen_jobs.append(job.model_copy(deep=True))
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
        pending = []
        if self._facts is not None:
            pending = [
                TableFact(
                    fact_id=f"{job.file_id}:fact",
                    kb_id=job.kb_id,
                    file_id=job.file_id,
                    table_id="table-1",
                    row_id="row-1",
                    row_text=f"new fact for {job.file_name}",
                )
            ]
        job.status = IngestionStatus.pending_activation
        job.stage = IngestionStatus.pending_activation.value
        job.progress = 100
        return SimpleNamespace(chunk_count=1, unpublished_facts=pending)

    def publish_table_facts(self, *, kb_id, facts):
        assert self._facts is not None
        old = self._facts.all(kb_id)
        for file_id in {fact.file_id for fact in [*old, *facts]}:
            self._facts.delete_by_file(file_id)
        self._facts.add_many(facts)

        def rollback():
            for file_id in {fact.file_id for fact in [*old, *facts]}:
                self._facts.delete_by_file(file_id)
            self._facts.add_many(old)

        return SimpleNamespace(rollback=rollback)


class _FailingIngestionService:
    def ingest(self, job, path, *, collection, publish_facts=False, on_stage=None):
        del path, collection
        assert publish_facts is False
        job.status = IngestionStatus.failed
        job.stage = "failed"
        job.error = "embedding unavailable"
        if on_stage is not None:
            on_stage(job)
        return SimpleNamespace(chunk_count=0, error=job.error)


class _ZeroHitVectorStore(SqliteVectorStore):
    def query(self, collection, text, *, top_k=5, where=None):
        del collection, text, top_k, where
        return []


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


def test_rebuild_preserves_knowledge_metadata_and_persists_fact_sidecar(tmp_path: Path) -> None:
    sessions = make_state_session_factory(f"sqlite:///{tmp_path / 'state.db'}")
    jobs = SqliteIngestionJobStore(sessions)
    vectors = SqliteVectorStore(sessions)
    registry = IndexVersionRegistry(sessions)
    files = FileStore(tmp_path / "raw")
    facts = InMemoryTableFactRepository()
    job = IngestionJob(
        job_id="job-1",
        kb_id="kb-1",
        file_id="file-1",
        file_name="catalog.xlsx",
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        knowledge_metadata={"product_master_id": "pm-1", "document_type": "catalog"},
    )
    jobs[job.job_id] = job
    files.save(job.kb_id, job.file_id, b"fixture", suffix=".xlsx")
    ingestion = _FakeIngestionService(vectors, facts)

    version = IndexRebuildService(
        registry=registry,
        ingestion_service=ingestion,
        vector_store=vectors,
        jobs=jobs,
        file_store=files,
    ).rebuild(job.kb_id)

    assert ingestion.seen_jobs[0].knowledge_metadata == job.knowledge_metadata
    stored = jobs.get(job.job_id)
    assert stored is not None
    assert stored.knowledge_metadata == job.knowledge_metadata
    artifact = version["validation_json"]["table_facts_artifact"]
    assert artifact["count"] == 1
    assert len(artifact["sha256"]) == 64
    assert facts.all(job.kb_id) == []


def test_activate_publishes_sidecar_facts_and_marks_jobs_ready(tmp_path: Path) -> None:
    sessions = make_state_session_factory(f"sqlite:///{tmp_path / 'state.db'}")
    jobs = SqliteIngestionJobStore(sessions)
    vectors = SqliteVectorStore(sessions)
    registry = IndexVersionRegistry(sessions)
    files = FileStore(tmp_path / "raw")
    facts = InMemoryTableFactRepository()
    old_fact = TableFact(
        fact_id="old-fact",
        kb_id="kb-1",
        file_id="file-1",
        table_id="old-table",
        row_id="old-row",
        row_text="old fact",
    )
    facts.add_many([old_fact])
    job = IngestionJob(
        job_id="job-1",
        kb_id="kb-1",
        file_id="file-1",
        file_name="catalog.xlsx",
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    jobs[job.job_id] = job
    files.save(job.kb_id, job.file_id, b"fixture", suffix=".xlsx")
    ingestion = _FakeIngestionService(vectors, facts)
    service = IndexRebuildService(
        registry=registry,
        ingestion_service=ingestion,
        vector_store=vectors,
        jobs=jobs,
        file_store=files,
    )
    version = service.rebuild(job.kb_id)

    activated = service.activate(version)

    assert activated["status"] == "active"
    assert [fact.fact_id for fact in facts.all(job.kb_id)] == ["file-1:fact"]
    stored = jobs.get(job.job_id)
    assert stored is not None
    assert stored.status is IngestionStatus.ready


def test_activate_job_write_failure_restores_facts_jobs_and_leaves_registry_ready(
    tmp_path: Path,
) -> None:
    sessions = make_state_session_factory(f"sqlite:///{tmp_path / 'state.db'}")
    durable_jobs = SqliteIngestionJobStore(sessions)
    vectors = SqliteVectorStore(sessions)
    registry = IndexVersionRegistry(sessions)
    files = FileStore(tmp_path / "raw")
    facts = InMemoryTableFactRepository()
    old_fact = TableFact(
        fact_id="old-fact",
        kb_id="kb-1",
        file_id="file-1",
        table_id="old-table",
        row_id="old-row",
        row_text="old fact",
    )
    facts.add_many([old_fact])
    job = IngestionJob(
        job_id="job-1",
        kb_id="kb-1",
        file_id="file-1",
        file_name="catalog.xlsx",
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    durable_jobs[job.job_id] = job
    files.save(job.kb_id, job.file_id, b"fixture", suffix=".xlsx")
    ingestion = _FakeIngestionService(vectors, facts)
    builder = IndexRebuildService(
        registry=registry,
        ingestion_service=ingestion,
        vector_store=vectors,
        jobs=durable_jobs,
        file_store=files,
    )
    version = builder.rebuild(job.kb_id)

    class _FailReadyWrite:
        def __init__(self, delegate):
            self.delegate = delegate
            self.failed = False

        def values(self):
            return self.delegate.values()

        def __setitem__(self, job_id, value):
            if value.status is IngestionStatus.ready and not self.failed:
                self.failed = True
                raise RuntimeError("forced ready job persistence failure")
            self.delegate[job_id] = value

    activating = IndexRebuildService(
        registry=registry,
        ingestion_service=ingestion,
        vector_store=vectors,
        jobs=_FailReadyWrite(durable_jobs),
        file_store=files,
    )

    with pytest.raises(RuntimeError, match="forced ready job persistence failure"):
        activating.activate(version)

    assert registry.list(job.kb_id)[0]["status"] == "ready"
    assert [fact.fact_id for fact in facts.all(job.kb_id)] == ["old-fact"]
    restored = durable_jobs.get(job.job_id)
    assert restored is not None
    assert restored.status is IngestionStatus.pending_activation


def test_activate_rejects_source_hash_drift_and_only_snapshot_jobs_are_eligible(
    tmp_path: Path,
) -> None:
    sessions = make_state_session_factory(f"sqlite:///{tmp_path / 'state.db'}")
    jobs = SqliteIngestionJobStore(sessions)
    vectors = SqliteVectorStore(sessions)
    registry = IndexVersionRegistry(sessions)
    files = FileStore(tmp_path / "raw")
    facts = InMemoryTableFactRepository()
    raw = b"fixture"
    job = IngestionJob(
        job_id="job-1",
        kb_id="kb-1",
        file_id="file-1",
        file_name="catalog.xlsx",
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        content_hash=hashlib.sha256(raw).hexdigest(),
    )
    jobs[job.job_id] = job
    files.save(job.kb_id, job.file_id, raw, suffix=".xlsx")
    ingestion = _FakeIngestionService(vectors, facts)
    service = IndexRebuildService(
        registry=registry,
        ingestion_service=ingestion,
        vector_store=vectors,
        jobs=jobs,
        file_store=files,
    )
    version = service.rebuild(job.kb_id)
    files.save(job.kb_id, job.file_id, b"changed", suffix=".xlsx")

    with pytest.raises(ValueError, match="INDEX_SOURCE_SNAPSHOT_DRIFT"):
        service.activate(version)

    assert registry.list(job.kb_id)[0]["status"] == "ready"
    assert facts.all(job.kb_id) == []


def test_fact_sidecar_uses_hashed_controlled_path_for_untrusted_index_id(tmp_path: Path) -> None:
    sessions = make_state_session_factory(f"sqlite:///{tmp_path / 'state.db'}")
    jobs = SqliteIngestionJobStore(sessions)
    vectors = SqliteVectorStore(sessions)
    files = FileStore(tmp_path / "raw")
    job = IngestionJob(
        job_id="job-1",
        kb_id="kb-1",
        file_id="file-1",
        file_name="catalog.xlsx",
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    jobs[job.job_id] = job
    files.save(job.kb_id, job.file_id, b"fixture", suffix=".xlsx")

    class _HostileRegistry:
        def active_collection(self, _kb_id):
            return "old"

        def create_version(self, kb_id, *, embedding_fingerprint=""):
            return {"index_id": "../../escape", "kb_id": kb_id, "collection": "new"}

        def mark_ready(self, index_id, *, chunk_count, validation):
            self.row = {
                "index_id": index_id,
                "kb_id": "kb-1",
                "collection": "new",
                "status": "ready",
                "validation_json": validation,
            }

        def mark_failed(self, index_id, *, error):
            raise AssertionError(error)

        def list(self, _kb_id):
            return [self.row]

    registry = _HostileRegistry()
    facts = InMemoryTableFactRepository()
    version = IndexRebuildService(
        registry=registry,
        ingestion_service=_FakeIngestionService(vectors, facts),
        vector_store=vectors,
        jobs=jobs,
        file_store=files,
    ).rebuild(job.kb_id)

    ref = version["validation_json"]["table_facts_artifact"]["ref"]
    assert ".." not in ref
    assert ref.startswith("index_versions/")
    assert not (tmp_path / "escape").exists()


def test_rebuild_failure_never_changes_active_table_facts(tmp_path: Path) -> None:
    sessions = make_state_session_factory(f"sqlite:///{tmp_path / 'state.db'}")
    jobs = SqliteIngestionJobStore(sessions)
    vectors = SqliteVectorStore(sessions)
    registry = IndexVersionRegistry(sessions)
    files = FileStore(tmp_path / "raw")
    facts = InMemoryTableFactRepository()
    old_fact = TableFact(
        fact_id="old-fact",
        kb_id="kb-1",
        file_id="file-1",
        table_id="old-table",
        row_id="old-row",
        row_text="old fact",
    )
    facts.add_many([old_fact])
    for number in (1, 2):
        job = IngestionJob(
            job_id=f"job-{number}",
            kb_id="kb-1",
            file_id=f"file-{number}",
            file_name=f"catalog-{number}.xlsx",
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        jobs[job.job_id] = job
        files.save(job.kb_id, job.file_id, b"fixture", suffix=".xlsx")

    class _FailSecond(_FakeIngestionService):
        def ingest(self, job, path, *, collection, publish_facts=False, on_stage=None):
            if job.file_id == "file-2":
                return SimpleNamespace(chunk_count=0, error="forced second-file failure")
            return super().ingest(
                job,
                path,
                collection=collection,
                publish_facts=publish_facts,
                on_stage=on_stage,
            )

    with pytest.raises(ValueError, match="forced second-file failure"):
        IndexRebuildService(
            registry=registry,
            ingestion_service=_FailSecond(vectors, facts),
            vector_store=vectors,
            jobs=jobs,
            file_store=files,
        ).rebuild("kb-1")

    assert [fact.fact_id for fact in facts.all("kb-1")] == ["old-fact"]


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


def test_rebuild_zero_sample_hits_fails_and_preserves_active_index(tmp_path: Path) -> None:
    sessions = make_state_session_factory(f"sqlite:///{tmp_path / 'state.db'}")
    jobs = SqliteIngestionJobStore(sessions)
    registry = IndexVersionRegistry(sessions)
    vectors = _ZeroHitVectorStore(sessions)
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
    active = registry.create_version(job.kb_id)
    registry.mark_ready(active["index_id"], chunk_count=1)
    registry.activate(active["index_id"])

    service = IndexRebuildService(
        registry=registry,
        ingestion_service=_FakeIngestionService(vectors),
        vector_store=vectors,
        jobs=jobs,
        file_store=files,
    )

    with pytest.raises(ValueError, match="REBUILD_RETRIEVAL_VERIFICATION_FAILED"):
        service.rebuild(job.kb_id)

    assert registry.active_collection(job.kb_id) == active["collection"]
    assert registry.list(job.kb_id)[0]["status"] == "failed"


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
