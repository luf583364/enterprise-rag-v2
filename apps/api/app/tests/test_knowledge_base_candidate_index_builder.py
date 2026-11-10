from __future__ import annotations

import hashlib
import inspect
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.application.ingestion.index_rebuild_service import (
    CandidateIndexBuildError,
    FileSystemKnowledgeBaseCandidateIndexArtifactStore,
    KnowledgeBaseCandidateIndexBuilder,
)
from app.application.knowledge_base.knowledge_base_model_task_scope import (
    KnowledgeBaseDocumentModelTaskV1,
)
from app.domain.ingestion.models import IngestionStatus
from app.domain.knowledge_base.documents import (
    ContentVersionManifestItem,
    DocumentRevision,
    KnowledgeBaseContentVersion,
    KnowledgeBaseDocument,
)
from app.domain.knowledge_base.index_registry import (
    KnowledgeBaseDocumentIndexVersion,
    KnowledgeBaseTableFactIndexVersion,
    ModelAccessEmbeddingSnapshotBindingV1,
)
from app.domain.knowledge_base.releases import (
    KnowledgeBaseCandidateIndexPairCandidate,
    KnowledgeBaseWorkflowAuthorizationBinding,
    KnowledgeBaseWorkflowExpectedState,
)
from app.domain.table_facts.models import TableFact
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_knowledge_base_version_store import (
    KnowledgeBaseVersionStoreConflict,
    SqliteKnowledgeBaseVersionStore,
)
from app.infrastructure.persistence.sqlite_registry import SqliteKnowledgeRegistry
from app.infrastructure.vector.base import (
    ScoredRecord,
    VectorCollectionArtifactInspection,
    VectorRecord,
    VectorRecordArtifactInspection,
)
from app.infrastructure.embedding.base import PUBLISHED_EMBEDDING_FINGERPRINT_PREFIX


_NOW = datetime(2026, 8, 16, 1, 0, tzinfo=timezone.utc)
_RETAIN = _NOW + timedelta(days=360)
_RAW = b"candidate source"
_HASH = hashlib.sha256(_RAW).hexdigest()
_AUTHORIZATION = KnowledgeBaseWorkflowAuthorizationBinding(
    actor_id="owner-1",
    kb_id="kb-1",
    action="build_candidate_indexes",
    credential_kind="auth_session",
    auth_session_id="session-1",
)
_EXPECTED_STATE = KnowledgeBaseWorkflowExpectedState(
    active_release_id="active-before-build",
    row_version=7,
)


class _VersionStore:
    def __init__(self, *, revision_hash: str = _HASH) -> None:
        self.document = KnowledgeBaseDocument(
            document_id="doc-1",
            kb_id="kb-1",
            created_at=_NOW,
        )
        self.revision = DocumentRevision(
            revision_id="revision-1",
            document_id="doc-1",
            kb_id="kb-1",
            revision_number=1,
            content_hash=revision_hash,
            byte_size=len(_RAW),
            media_type="text/plain",
            storage_ref=f"sha256/{revision_hash[:2]}/{revision_hash}",
            created_at=_NOW,
            retain_until=_RETAIN,
        )
        self.document_indexes = []
        self.table_indexes = []
        self.active_release_id = "active-before-build"
        self.row_version = 7

    def get_document(self, kb_id: str, document_id: str):
        if (kb_id, document_id) == ("kb-1", "doc-1"):
            return self.document
        return None

    def get_revision(self, kb_id: str, revision_id: str):
        if (kb_id, revision_id) == ("kb-1", "revision-1"):
            return self.revision
        return None

    def get_content_version(self, kb_id: str, content_version_id: str):
        if kb_id != "kb-1":
            return None
        if content_version_id == "content-1":
            return _content()
        if content_version_id == "content-empty":
            return _empty_content()
        return None

    def add_document_index_version(self, kb_id: str, version) -> None:
        raise AssertionError("candidate builder must use the atomic pair writer")

    def add_table_fact_index_version(self, kb_id: str, version) -> None:
        raise AssertionError("candidate builder must use the atomic pair writer")

    def add_candidate_index_versions(self, kb_id: str, document_version, table_version) -> None:
        assert document_version.kb_id == table_version.kb_id == kb_id
        self.document_indexes.append(document_version)
        self.table_indexes.append(table_version)

    def add_candidate_index_candidate(
        self,
        kb_id: str,
        candidate: KnowledgeBaseCandidateIndexPairCandidate,
        *,
        authorization: KnowledgeBaseWorkflowAuthorizationBinding,
        expected_state: KnowledgeBaseWorkflowExpectedState,
    ):
        assert authorization == _AUTHORIZATION
        assert expected_state == _EXPECTED_STATE
        version = (
            max(
                [item.version for item in (*self.document_indexes, *self.table_indexes)],
                default=0,
            )
            + 1
        )
        document = KnowledgeBaseDocumentIndexVersion(
            document_index_version_id=candidate.document_index_version_id,
            kb_id=kb_id,
            content_version_id=candidate.content_version_id,
            version=version,
            status=candidate.status,
            content_manifest_hash=candidate.content_manifest_hash,
            artifact_hash=candidate.document_artifact_hash,
            embedding_fingerprint=candidate.embedding_fingerprint,
            chunk_count=candidate.chunk_count,
            created_at=candidate.created_at,
            ready_at=candidate.ready_at,
            retain_until=candidate.retain_until,
            failure_code=candidate.failure_code,
        )
        table = KnowledgeBaseTableFactIndexVersion(
            table_fact_index_version_id=candidate.table_fact_index_version_id,
            kb_id=kb_id,
            content_version_id=candidate.content_version_id,
            version=version,
            status=candidate.status,
            content_manifest_hash=candidate.content_manifest_hash,
            artifact_hash=candidate.table_fact_artifact_hash,
            fact_count=candidate.fact_count,
            created_at=candidate.created_at,
            ready_at=candidate.ready_at,
            retain_until=candidate.retain_until,
            failure_code=candidate.failure_code,
        )
        self.add_candidate_index_versions(kb_id, document, table)
        return document, table

    def _add_document_index_for_fixture(self, kb_id: str, version) -> None:
        assert kb_id == version.kb_id
        self.document_indexes.append(version)

    def _add_table_fact_index_for_fixture(self, kb_id: str, version) -> None:
        assert kb_id == version.kb_id
        self.table_indexes.append(version)

    def get_document_index_version(self, kb_id: str, version_id: str):
        return next(
            (
                item
                for item in self.document_indexes
                if item.kb_id == kb_id and item.document_index_version_id == version_id
            ),
            None,
        )

    def get_table_fact_index_version(self, kb_id: str, version_id: str):
        return next(
            (
                item
                for item in self.table_indexes
                if item.kb_id == kb_id and item.table_fact_index_version_id == version_id
            ),
            None,
        )


class _BlobStore:
    def __init__(self, payload: bytes = _RAW) -> None:
        self.payload = payload
        self.read_count = 0

    def read_revision_blob(
        self,
        kb_id: str,
        storage_ref: str,
        *,
        expected_content_hash: str,
    ) -> bytes:
        del kb_id, storage_ref, expected_content_hash
        self.read_count += 1
        return self.payload


class _VectorStore:
    def __init__(
        self,
        *,
        partial: bool = False,
        unknown_document: bool = False,
        embedding_fingerprint: str = "fake:embedding-v1",
    ) -> None:
        self.records: dict[str, list[VectorRecord]] = {}
        self.partial = partial
        self.unknown_document = unknown_document
        self.embedding_fingerprint = embedding_fingerprint

    def replace_by_file(
        self,
        collection: str,
        file_id: str,
        records: list[VectorRecord],
        *,
        kb_id: str | None = None,
    ) -> int:
        del file_id, kb_id
        self.records.setdefault(collection, []).extend(
            record.model_copy(deep=True) for record in records
        )
        return len(records)

    def list_by_file(
        self, collection: str, file_id: str, *, kb_id: str | None = None
    ) -> list[VectorRecord]:
        return [
            record
            for record in self.records.get(collection, [])
            if record.metadata.get("file_id") == file_id
            and (kb_id is None or record.metadata.get("kb_id") == kb_id)
        ]

    def query(self, collection: str, text: str, *, top_k: int = 5, where=None):
        del text, top_k
        wanted = (where or {}).get("document_id")
        return [
            ScoredRecord(record=record, score=1.0)
            for record in self.records.get(collection, [])
            if wanted is None or record.metadata.get("document_id") == wanted
        ]

    def inspect_collection(self, collection: str) -> VectorCollectionArtifactInspection:
        rows = list(self.records.get(collection, []))
        inspected = []
        for index, record in enumerate(rows):
            metadata = dict(record.metadata)
            if self.unknown_document:
                metadata["document_id"] = "unknown-doc"
                metadata["file_id"] = "unknown-doc"
            inspected.append(
                VectorRecordArtifactInspection.from_record(
                    record.model_copy(update={"metadata": metadata}),
                    embedded=not self.partial or index > 0,
                    embedding_fingerprint=(
                        self.embedding_fingerprint if not self.partial or index > 0 else None
                    ),
                )
            )
        return VectorCollectionArtifactInspection(
            backend_ref=collection,
            records=tuple(sorted(inspected, key=lambda item: item.record_id)),
        )

    def clear(self, collection: str | None = None) -> int:
        if collection is None:
            count = sum(len(rows) for rows in self.records.values())
            self.records.clear()
            return count
        return len(self.records.pop(collection, []))


class _Ingestion:
    def __init__(
        self,
        vectors: _VectorStore,
        *,
        outside_fact: bool = False,
        on_ingest=None,
    ) -> None:
        self.vectors = vectors
        self.outside_fact = outside_fact
        self.on_ingest = on_ingest

    def ingest(
        self,
        job,
        path,
        *,
        collection,
        publish_facts=False,
        artifact_binding,
    ):
        del path
        assert publish_facts is False
        if self.on_ingest is not None:
            self.on_ingest(job)
        record = VectorRecord(
            id=f"{job.file_id}:chunk-1",
            text="candidate evidence",
            metadata={
                "kb_id": job.kb_id,
                "file_id": job.file_id,
                "document_id": artifact_binding.document_id,
                "revision_id": artifact_binding.revision_id,
                "revision_number": artifact_binding.revision_number,
                "revision_content_hash": artifact_binding.revision_content_hash,
                "content_version_id": artifact_binding.content_version_id,
                "content_manifest_hash": artifact_binding.content_manifest_hash,
                "enabled": True,
            },
        )
        self.vectors.replace_by_file(collection, job.file_id, [record])
        job.status = IngestionStatus.pending_activation
        fact_file_id = "outside-doc" if self.outside_fact else job.file_id
        return SimpleNamespace(
            chunk_count=1,
            error=None,
            unpublished_facts=[
                TableFact(
                    fact_id="fact-1",
                    kb_id=job.kb_id,
                    file_id=fact_file_id,
                    table_id="table-1",
                    row_id="row-1",
                    row_text="fact",
                )
            ],
        )


def _content() -> KnowledgeBaseContentVersion:
    return KnowledgeBaseContentVersion(
        content_version_id="content-1",
        kb_id="kb-1",
        version=1,
        status="ready",
        manifest=(
            ContentVersionManifestItem(
                document_id="doc-1",
                revision_id="revision-1",
                revision_number=1,
                content_hash=_HASH,
                display_name="source.txt",
                enabled=True,
            ),
        ),
        created_at=_NOW,
        retain_until=_RETAIN,
    )


def _empty_content() -> KnowledgeBaseContentVersion:
    return KnowledgeBaseContentVersion(
        content_version_id="content-empty",
        kb_id="kb-1",
        version=2,
        status="ready",
        manifest=(),
        created_at=_NOW,
        retain_until=_RETAIN,
    )


def _builder(
    tmp_path: Path,
    *,
    version_store: _VersionStore | None = None,
    blob_store: _BlobStore | None = None,
    vectors: _VectorStore | None = None,
    outside_fact: bool = False,
    embedding_fingerprint: str = "fake:embedding-v1",
    model_access_embedding_snapshot: ModelAccessEmbeddingSnapshotBindingV1 | None = None,
    resolve_embedding_snapshot_fingerprint=None,
    document_model_scope_factory=None,
    on_ingest=None,
    clock=None,
):
    versions = version_store or _VersionStore()
    vector_store = vectors or _VectorStore(embedding_fingerprint=embedding_fingerprint)
    artifacts = FileSystemKnowledgeBaseCandidateIndexArtifactStore(
        tmp_path / "artifacts",
        vector_store=vector_store,
    )
    return (
        KnowledgeBaseCandidateIndexBuilder(
            version_store=versions,
            blob_store=blob_store or _BlobStore(),
            ingestion_service=_Ingestion(
                vector_store,
                outside_fact=outside_fact,
                on_ingest=on_ingest,
            ),
            vector_store=vector_store,
            artifact_store=artifacts,
            id_factory=lambda prefix: f"{prefix}-server",
            embedding_fingerprint=embedding_fingerprint,
            model_access_embedding_snapshot=model_access_embedding_snapshot,
            resolve_embedding_snapshot_fingerprint=resolve_embedding_snapshot_fingerprint,
            document_model_scope_factory=document_model_scope_factory,
            clock=clock or (lambda: _NOW),
        ),
        versions,
        artifacts,
    )


def _build(
    builder: KnowledgeBaseCandidateIndexBuilder,
    content: KnowledgeBaseContentVersion,
):
    return builder.build(
        kb_id=content.kb_id,
        content_version_id=content.content_version_id,
        expected_content_manifest_hash=content.manifest_hash,
        authorization=_AUTHORIZATION,
        expected_state=_EXPECTED_STATE,
    )


def _published_embedding_binding(
    fingerprint: str,
) -> ModelAccessEmbeddingSnapshotBindingV1:
    return ModelAccessEmbeddingSnapshotBindingV1(
        model_access_snapshot_id="model-snapshot-1",
        network_mode="connected",
        model_entry_id="embedding-model-1",
        model_revision=3,
        embedding_fingerprint=fingerprint,
    )


def test_published_candidate_requires_immutable_embedding_snapshot(tmp_path: Path) -> None:
    fingerprint = f"{PUBLISHED_EMBEDDING_FINGERPRINT_PREFIX}{'a' * 64}"

    with pytest.raises(ValueError, match="immutable model snapshot"):
        _builder(tmp_path, embedding_fingerprint=fingerprint)


def test_embedding_snapshot_mismatch_fails_before_reading_source_blob(tmp_path: Path) -> None:
    fingerprint = f"{PUBLISHED_EMBEDDING_FINGERPRINT_PREFIX}{'a' * 64}"
    blobs = _BlobStore()
    builder, _, _ = _builder(
        tmp_path,
        blob_store=blobs,
        embedding_fingerprint=fingerprint,
        model_access_embedding_snapshot=_published_embedding_binding(fingerprint),
        resolve_embedding_snapshot_fingerprint=lambda _binding: "different-space",
    )

    with pytest.raises(CandidateIndexBuildError) as raised:
        _build(builder, _content())

    assert raised.value.code == "CANDIDATE_EMBEDDING_SNAPSHOT_MISMATCH"
    assert blobs.read_count == 0


def test_published_candidate_binds_real_vector_fingerprint_to_snapshot(tmp_path: Path) -> None:
    fingerprint = f"{PUBLISHED_EMBEDDING_FINGERPRINT_PREFIX}{'a' * 64}"
    binding = _published_embedding_binding(fingerprint)
    builder, _, _ = _builder(
        tmp_path,
        embedding_fingerprint=fingerprint,
        model_access_embedding_snapshot=binding,
        resolve_embedding_snapshot_fingerprint=lambda _binding: fingerprint,
    )

    result = _build(builder, _content())

    assert result.document_artifact.embedding_fingerprint == fingerprint
    assert result.document_artifact.model_access_embedding_snapshot == binding


def test_published_candidate_rejects_vector_rows_from_another_space(tmp_path: Path) -> None:
    fingerprint = f"{PUBLISHED_EMBEDDING_FINGERPRINT_PREFIX}{'a' * 64}"
    vectors = _VectorStore(embedding_fingerprint="different-space")
    builder, _, _ = _builder(
        tmp_path,
        vectors=vectors,
        embedding_fingerprint=fingerprint,
        model_access_embedding_snapshot=_published_embedding_binding(fingerprint),
        resolve_embedding_snapshot_fingerprint=lambda _binding: fingerprint,
    )

    with pytest.raises(CandidateIndexBuildError) as raised:
        _build(builder, _content())

    assert raised.value.code == "DOCUMENT_INDEX_EMBEDDING_FINGERPRINT_MISMATCH"


def test_candidate_ingestion_uses_verified_document_model_task_scope(tmp_path: Path) -> None:
    active = False
    seen: list[KnowledgeBaseDocumentModelTaskV1] = []

    @contextmanager
    def model_scope(task: KnowledgeBaseDocumentModelTaskV1):
        nonlocal active
        seen.append(task)
        active = True
        try:
            yield
        finally:
            active = False

    def assert_scope(_job) -> None:
        assert active is True

    builder, _, _ = _builder(
        tmp_path,
        document_model_scope_factory=model_scope,
        on_ingest=assert_scope,
    )

    _build(builder, _content())

    assert len(seen) == 2
    assert seen[0] == seen[1]
    task = seen[0]
    assert task.kb_id == "kb-1"
    assert task.content_version_id == "content-1"
    assert task.content_manifest_hash == _content().manifest_hash
    assert task.document_id == "doc-1"
    assert task.revision_id == "revision-1"
    assert task.source.kind == "document"
    assert task.source.source_id == "doc-1"
    assert task.source.version == "revision-1"
    assert task.source.content_hash == _HASH
    assert task.authorization == _AUTHORIZATION
    assert task.expected_state == _EXPECTED_STATE
    assert active is False


def test_candidate_model_scope_is_not_entered_before_blob_hash_verification(
    tmp_path: Path,
) -> None:
    entered: list[KnowledgeBaseDocumentModelTaskV1] = []

    @contextmanager
    def model_scope(task: KnowledgeBaseDocumentModelTaskV1):
        entered.append(task)
        yield

    builder, _, _ = _builder(
        tmp_path,
        blob_store=_BlobStore(b"drift"),
        document_model_scope_factory=model_scope,
    )

    with pytest.raises(CandidateIndexBuildError) as raised:
        _build(builder, _content())

    assert raised.value.code == "REVISION_BLOB_HASH_DRIFT"
    assert entered == []


def test_candidate_indexes_bind_ready_immutable_manifest_and_are_reinspectable(
    tmp_path: Path,
) -> None:
    builder, versions, artifacts = _builder(tmp_path)

    result = _build(builder, _content())

    assert result.document_index_version.status == "ready"
    assert result.table_fact_index_version.status == "ready"
    assert result.document_artifact.chunk_count == 1
    assert result.document_artifact.embedded_chunk_count == 1
    assert result.document_artifact.document_ids == ("doc-1",)
    assert result.document_artifact.unknown_document_ids == ()
    assert result.document_artifact.smoke_document_ids == ("doc-1",)
    assert result.table_fact_artifact.document_ids == ("doc-1",)
    assert artifacts.get_document_index_artifact("kb-1", "document-index-server") == (
        result.document_artifact
    )
    assert artifacts.get_document_chunk_counts("kb-1", "document-index-server") == {"doc-1": 1}
    assert artifacts.get_table_fact_index_artifact("kb-1", "table-fact-index-server") == (
        result.table_fact_artifact
    )
    assert "backend_ref" not in result.document_artifact.model_dump()
    assert versions.active_release_id == "active-before-build"


def test_empty_content_version_builds_ready_zero_artifacts_and_restarts_from_disk(
    tmp_path: Path,
) -> None:
    builder, versions, artifacts = _builder(tmp_path)

    result = _build(builder, _empty_content())
    restarted = FileSystemKnowledgeBaseCandidateIndexArtifactStore(
        tmp_path / "artifacts",
        vector_store=builder.vector_store,
    )

    assert result.document_index_version.chunk_count == 0
    assert result.table_fact_index_version.fact_count == 0
    assert restarted.get_document_index_artifact("kb-1", "document-index-server") == (
        result.document_artifact
    )
    assert restarted.get_table_fact_index_artifact("kb-1", "table-fact-index-server") == (
        result.table_fact_artifact
    )
    assert versions.active_release_id == "active-before-build"


def test_build_surface_rejects_manifest_drift_and_hides_server_owned_fields(
    tmp_path: Path,
) -> None:
    builder, versions, _artifacts = _builder(tmp_path)
    with pytest.raises(ValueError, match="CONTENT_VERSION_BINDING_MISMATCH"):
        builder.build(
            kb_id="kb-1",
            content_version_id="content-1",
            expected_content_manifest_hash="0" * 64,
            authorization=_AUTHORIZATION,
            expected_state=_EXPECTED_STATE,
        )
    parameters = inspect.signature(KnowledgeBaseCandidateIndexBuilder.build).parameters
    for name in (
        "document_index_version_id",
        "table_fact_index_version_id",
        "index_version",
        "embedding_fingerprint",
        "retain_until",
    ):
        assert name not in parameters
    assert versions.document_indexes == []


def test_reinspection_detects_vector_artifact_drift_without_exposing_backend_ref(
    tmp_path: Path,
) -> None:
    vectors = _VectorStore()
    builder, _versions, artifacts = _builder(tmp_path, vectors=vectors)
    result = _build(builder, _content())
    collection = next(iter(vectors.records))
    vectors.records[collection][0].text = "tampered evidence"

    with pytest.raises(ValueError, match="DOCUMENT_INDEX_ARTIFACT_HASH_MISMATCH"):
        artifacts.get_document_index_artifact("kb-1", "document-index-server")
    assert "backend_ref" not in result.document_artifact.model_dump()


@pytest.mark.parametrize(
    ("case", "expected_code"),
    [
        ("revision_hash", "MANIFEST_REVISION_MISMATCH"),
        ("blob_hash", "REVISION_BLOB_HASH_DRIFT"),
        ("partial", "DOCUMENT_INDEX_PARTIAL_EMBEDDING"),
        ("unknown", "DOCUMENT_INDEX_UNKNOWN_DOCUMENT"),
        ("outside_fact", "TABLE_FACT_INDEX_UNKNOWN_DOCUMENT"),
    ],
)
def test_candidate_index_failures_are_terminal_and_never_change_active_pointer(
    tmp_path: Path,
    case: str,
    expected_code: str,
) -> None:
    versions = _VersionStore(revision_hash="b" * 64) if case == "revision_hash" else _VersionStore()
    blob_store = _BlobStore(b"drift") if case == "blob_hash" else _BlobStore()
    vectors = _VectorStore(partial=case == "partial", unknown_document=case == "unknown")
    builder, versions, _artifacts = _builder(
        tmp_path,
        version_store=versions,
        blob_store=blob_store,
        vectors=vectors,
        outside_fact=case == "outside_fact",
    )

    with pytest.raises(ValueError, match=expected_code):
        _build(builder, _content())

    assert versions.document_indexes[-1].status == "failed"
    assert versions.document_indexes[-1].failure_code == expected_code
    assert versions.table_indexes[-1].status == "failed"
    assert versions.table_indexes[-1].failure_code == expected_code
    assert versions.active_release_id == "active-before-build"


class _SequenceClock:
    def __init__(self, *values: datetime) -> None:
        self._values = iter(values)

    def __call__(self) -> datetime:
        return next(self._values)


def test_candidate_build_uses_injected_clock_for_deadline(tmp_path: Path) -> None:
    builder, versions, _artifacts = _builder(
        tmp_path,
        clock=_SequenceClock(_NOW, _NOW + timedelta(hours=4, microseconds=1)),
    )

    with pytest.raises(ValueError, match="CANDIDATE_INDEX_BUILD_DEADLINE_EXCEEDED"):
        _build(builder, _content())

    assert versions.document_indexes[-1].status == "failed"
    assert versions.table_indexes[-1].status == "failed"
    assert versions.document_indexes[-1].created_at == _NOW


class _FailFirstAtomicPairStore(_VersionStore):
    def __init__(self) -> None:
        super().__init__()
        self.failed = False

    def add_candidate_index_candidate(
        self,
        kb_id: str,
        candidate: KnowledgeBaseCandidateIndexPairCandidate,
        *,
        authorization: KnowledgeBaseWorkflowAuthorizationBinding,
        expected_state: KnowledgeBaseWorkflowExpectedState,
    ):
        if candidate.status == "ready" and not self.failed:
            self.failed = True
            raise RuntimeError("forced second-row transaction failure")
        return super().add_candidate_index_candidate(
            kb_id,
            candidate,
            authorization=authorization,
            expected_state=expected_state,
        )


def test_atomic_pair_failure_never_leaves_a_single_ready_terminal(tmp_path: Path) -> None:
    versions = _FailFirstAtomicPairStore()
    builder, versions, _artifacts = _builder(tmp_path, version_store=versions)

    with pytest.raises(RuntimeError, match="forced second-row transaction failure"):
        _build(builder, _content())

    assert versions.document_indexes == []
    assert versions.table_indexes == []


def test_sqlite_pair_writer_rolls_back_document_when_table_insert_conflicts(
    tmp_path: Path,
) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'atomic-pair.db'}")
    init_db(engine)
    sessions = make_session_factory(engine)
    store = SqliteKnowledgeBaseVersionStore(sessions)
    SqliteKnowledgeRegistry(sessions).create("kb-1", "One")
    versions = _VersionStore()
    store.add_document("kb-1", versions.document)
    store.add_revision("kb-1", versions.revision)
    store.add_content_version("kb-1", _content())
    existing_table = KnowledgeBaseTableFactIndexVersion(
        table_fact_index_version_id="existing-table-index",
        kb_id="kb-1",
        content_version_id="content-1",
        version=99,
        status="ready",
        content_manifest_hash=_content().manifest_hash,
        artifact_hash="e" * 64,
        fact_count=0,
        created_at=_NOW,
        ready_at=_NOW,
        retain_until=_RETAIN,
    )
    store.add_table_fact_index_version("kb-1", existing_table)
    document = KnowledgeBaseDocumentIndexVersion(
        document_index_version_id="document-pair-rollback",
        kb_id="kb-1",
        content_version_id="content-1",
        version=99,
        status="ready",
        content_manifest_hash=_content().manifest_hash,
        artifact_hash="d" * 64,
        embedding_fingerprint="fake:embedding-v1",
        chunk_count=1,
        created_at=_NOW,
        ready_at=_NOW,
        retain_until=_RETAIN,
    )
    conflicting_table = existing_table.model_copy(
        update={"table_fact_index_version_id": "table-pair-conflict"}
    )

    with pytest.raises(KnowledgeBaseVersionStoreConflict, match="candidate index pair"):
        store.add_candidate_index_versions("kb-1", document, conflicting_table)

    assert store.get_document_index_version("kb-1", "document-pair-rollback") is None
    assert store.get_table_fact_index_version("kb-1", "existing-table-index") == existing_table


def test_descriptor_publish_is_create_once_and_conflict_preserves_winner(tmp_path: Path) -> None:
    builder, _versions, artifacts = _builder(tmp_path)
    result = _build(builder, _content())
    conflicting = result.document_artifact.model_copy(update={"artifact_hash": "f" * 64})
    vector_inspection = builder.vector_store.inspect_collection(
        next(iter(builder.vector_store.records))
    )

    with pytest.raises(ValueError, match="CANDIDATE_INDEX_ARTIFACT_CONFLICT"):
        artifacts.write_document_index_artifact(
            document_index_version_id="document-index-server",
            inspection=conflicting,
            vector_inspection=vector_inspection,
        )

    assert artifacts.get_document_index_artifact("kb-1", "document-index-server") == (
        result.document_artifact
    )


def test_concurrent_descriptor_publish_has_one_immutable_winner(tmp_path: Path) -> None:
    builder, _versions, artifacts = _builder(tmp_path)
    result = _build(builder, _content())
    first = result.document_artifact
    second = first.model_copy(update={"smoke_document_ids": ()})
    vector_inspection = builder.vector_store.inspect_collection(
        next(iter(builder.vector_store.records))
    )
    barrier = threading.Barrier(2)

    def publish(inspection) -> str:
        barrier.wait()
        try:
            artifacts.write_document_index_artifact(
                document_index_version_id="document-index-concurrent",
                inspection=inspection,
                vector_inspection=vector_inspection,
            )
        except CandidateIndexBuildError as exc:
            assert exc.code == "CANDIDATE_INDEX_ARTIFACT_CONFLICT"
            return "conflict"
        return "published"

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(publish, (first, second)))

    assert sorted(outcomes) == ["conflict", "published"]
    assert artifacts.get_document_index_artifact("kb-1", "document-index-concurrent") in {
        first,
        second,
    }
