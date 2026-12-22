from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.application.orchestration.answer_service import (
    AnswerService,
    AuthorizedResourceRetrievalError,
)
from app.application.orchestration.artifact_resolver import (
    KnowledgeBaseSnapshotDocumentLineageInspection,
    ResolvedKnowledgeBaseRetrievalArtifacts,
    authorized_knowledge_base_snapshot_codec,
)
from app.application.ingestion.index_rebuild_service import (
    FileSystemKnowledgeBaseCandidateIndexArtifactStore,
    default_knowledge_base_candidate_artifact_root,
)
from app.application.knowledge_base.knowledge_base_snapshot_artifact_resolver import (
    DescriptorKnowledgeBaseSnapshotArtifactResolver,
)
from app.application.knowledge_base.retrieval_service import RetrievalService
from app.application.conversation.chat_service import _record_knowledge_base_snapshot_lineage
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.agent_run.state_v2 import AgentRunStatePatchV2
from app.domain.knowledge_base.snapshots import (
    AuthorizedKnowledgeBaseCatalogSnapshot,
    KnowledgeBaseSnapshotRef,
)
from app.domain.knowledge_base.documents import (
    ContentVersionManifestItem,
    KnowledgeBaseContentVersion,
)
from app.domain.knowledge_base.index_registry import (
    DocumentIndexArtifactInspectionV1,
    KnowledgeBaseDocumentIndexVersion,
    KnowledgeBaseTableFactIndexVersion,
    TableFactIndexArtifactInspectionV1,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.observability.lineage import LineageProjection, TraceLineageRecorder
from app.domain.retrieval.planner import RetrievalIndexBinding, RetrievalPlanner
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.infrastructure.vector.base import (
    ScoredRecord,
    VectorCollectionArtifactInspection,
    VectorRecord,
    VectorStore,
)

NOW = datetime(2026, 8, 16, 10, 0, tzinfo=UTC)
HASH_A = "a" * 64
CONTENT_HASH = "b" * 64


class FakeVectorStore(VectorStore):
    def __init__(self) -> None:
        self.calls: list[str] = []

    def query(self, collection, text, *, top_k=5, where=None):
        self.calls.append(collection)
        kb_id = str((where or {}).get("kb_id") or "")
        release_number = int(str(collection).rsplit("-", 1)[-1])
        return [
            ScoredRecord(
                record=VectorRecord(
                    id=f"chunk-{collection}",
                    text=f"evidence from {collection}",
                    metadata={
                        "kb_id": kb_id,
                        "file_id": "doc-1",
                        "document_id": "doc-1",
                        "revision_id": "revision-1",
                        "revision_content_hash": CONTENT_HASH,
                        "content_version_id": f"content-{kb_id}-{release_number}",
                        "enabled": True,
                    },
                ),
                score=1.0,
            )
        ]

    def query_identifiers(self, collection, text, *, top_k=5, where=None):
        return []

    def upsert(self, collection, records):
        raise NotImplementedError

    def replace_by_file(self, collection, file_id, records, *, kb_id=None):
        raise NotImplementedError

    def delete_by_file(self, collection, file_id, *, kb_id=None):
        raise NotImplementedError

    def update_file_name(self, collection, file_id, file_name, *, kb_id=None):
        raise NotImplementedError

    def set_file_enabled(self, collection, file_id, enabled, *, kb_id=None):
        raise NotImplementedError

    def count(self, collection):
        return 0

    def list_by_file(self, collection, file_id, *, kb_id=None):
        return []

    def inspect_collection(self, collection):
        return VectorCollectionArtifactInspection(backend_ref=collection, records=())

    def collections(self):
        return {}

    def clear(self, collection=None):
        return 0


class FakePinnedArtifactResolver:
    def __init__(self) -> None:
        self.calls: list[KnowledgeBaseSnapshotRef] = []
        self.fail_kb_id: str | None = None

    def resolve_knowledge_base_snapshot(
        self, snapshot_ref: KnowledgeBaseSnapshotRef
    ) -> ResolvedKnowledgeBaseRetrievalArtifacts:
        self.calls.append(snapshot_ref)
        if snapshot_ref.kb_id == self.fail_kb_id:
            raise RuntimeError("backend secret")
        return ResolvedKnowledgeBaseRetrievalArtifacts(
            snapshot_ref=snapshot_ref,
            document_index_binding=RetrievalIndexBinding(
                collection=f"collection-release-{snapshot_ref.release_number}",
                index_version=snapshot_ref.document_index_version_id,
            ),
            document_chunk_ids=(f"chunk-collection-release-{snapshot_ref.release_number}",),
            table_fact_index_version_id=snapshot_ref.table_fact_index_version_id,
            table_facts=(),
            content_version_manifest=(
                ContentVersionManifestItem(
                    document_id="doc-1",
                    revision_id="revision-1",
                    revision_number=1,
                    content_hash=CONTENT_HASH,
                    display_name="manual.pdf",
                    enabled=True,
                ),
            ),
        )

    def inspect_snapshot_document_lineage(
        self, snapshot_ref: KnowledgeBaseSnapshotRef
    ) -> KnowledgeBaseSnapshotDocumentLineageInspection:
        return KnowledgeBaseSnapshotDocumentLineageInspection(
            snapshot_ref=snapshot_ref,
            content_manifest_hash="c" * 64,
            content_version_manifest=(
                ContentVersionManifestItem(
                    document_id="doc-1",
                    revision_id="revision-1",
                    revision_number=1,
                    content_hash=CONTENT_HASH,
                    display_name="manual.pdf",
                    enabled=True,
                ),
            ),
        )


def test_flag_on_planner_refuses_kb_default_when_pinned_artifacts_are_missing() -> None:
    vector = FakeVectorStore()
    planner = RetrievalPlanner(
        InMemoryTableFactRepository(),
        vector,
        collection="kb_default",
        require_pinned_artifacts=True,
    )

    with pytest.raises(ValueError, match="pinned retrieval artifacts are required"):
        planner.plan("制度", "kb-a")

    assert vector.calls == []


def test_exclusions_filter_before_scoring_without_changing_the_release():
    from dataclasses import replace

    class Filtered(FakeVectorStore):
        def query(self, collection, text, *, top_k=5, where=None):
            assert where["file_id_in"] == ("doc-1",)
            return super().query(collection, text, top_k=top_k, where=where)

    class TwoFiles(FakePinnedArtifactResolver):
        def resolve_knowledge_base_snapshot(self, snapshot_ref):
            full = super().resolve_knowledge_base_snapshot(snapshot_ref)
            (keep,) = full.content_version_manifest
            removed = keep.model_copy(update={"document_id": "doc-2", "revision_id": "r2"})
            return replace(full, content_version_manifest=(keep, removed))

    ref = _snapshot_ref("kb-a", 12)
    assert "excluded_document_ids" not in ref.model_dump()
    narrowed = ref.model_copy(update={"excluded_document_ids": ("doc-2",)})
    assert narrowed.ref_hash != ref.ref_hash
    retrieval = RetrievalService(
        RetrievalPlanner(InMemoryTableFactRepository(), Filtered(), collection="test"),
        knowledge_base_artifact_resolver=TwoFiles(),
    )
    result = retrieval.retrieve("policy", "kb-a", snapshot_ref=narrowed)
    assert [item.file_id for item in result.items] == ["doc-1"]


def test_request_a_remains_pinned_to_release_12_while_new_request_b_uses_13() -> None:
    active_calls: list[str | None] = []

    def forbidden_active_resolver(kb_id: str | None) -> RetrievalIndexBinding:
        active_calls.append(kb_id)
        raise AssertionError("active resolver must not run for a pinned request")

    vector = FakeVectorStore()
    artifact_resolver = FakePinnedArtifactResolver()
    retrieval = RetrievalService(
        RetrievalPlanner(
            InMemoryTableFactRepository(),
            vector,
            collection="kb_default",
            index_binding_resolver=forbidden_active_resolver,
        ),
        knowledge_base_artifact_resolver=artifact_resolver,
    )
    request_a_ref = _snapshot_ref("kb-a", 12)

    pack_a_before = retrieval.retrieve("制度", "kb-a", snapshot_ref=request_a_ref)
    # Release 13 becomes active outside request A. Its immutable ref is captured
    # only by a new request B; A must never re-resolve the mutable pointer.
    request_b_ref = _snapshot_ref("kb-a", 13)
    pack_a_after = retrieval.retrieve("制度", "kb-a", snapshot_ref=request_a_ref)
    pack_b = retrieval.retrieve("制度", "kb-a", snapshot_ref=request_b_ref)

    assert active_calls == []
    assert vector.calls == [
        "collection-release-12",
        "collection-release-12",
        "collection-release-13",
    ]
    assert pack_a_before.index_version == request_a_ref.document_index_version_id
    assert pack_a_after.index_version == request_a_ref.document_index_version_id
    assert pack_b.index_version == request_b_ref.document_index_version_id


def test_pinned_multi_kb_retrieval_is_all_or_nothing_and_rejects_model_scope_escape() -> None:
    vector = FakeVectorStore()
    resolver = FakePinnedArtifactResolver()
    retrieval = RetrievalService(
        RetrievalPlanner(
            InMemoryTableFactRepository(),
            vector,
            collection="kb_default",
            index_binding_resolver=lambda _kb_id: (_ for _ in ()).throw(
                AssertionError("active resolver used")
            ),
        ),
        knowledge_base_artifact_resolver=resolver,
    )
    answer = AnswerService(retrieval)
    snapshot = _snapshot((_snapshot_ref("kb-a", 12), _snapshot_ref("kb-b", 7)))

    with pytest.raises(AuthorizedResourceRetrievalError):
        answer.answer(
            "制度",
            "kb-a",
            resource_ids=("kb-a", "kb-model-invented"),
            knowledge_base_snapshot=snapshot,
        )

    resolver.fail_kb_id = "kb-b"
    with pytest.raises(AuthorizedResourceRetrievalError) as captured:
        answer.answer(
            "制度",
            "kb-a",
            resource_ids=("kb-a", "kb-b"),
            knowledge_base_snapshot=snapshot,
        )
    assert captured.value.failed_resource_count == 1
    assert "backend secret" not in str(captured.value)


def test_snapshot_state_and_trace_store_only_payload_free_ref_hash_count() -> None:
    snapshot = _snapshot((_snapshot_ref("kb-a", 12),))
    codec = authorized_knowledge_base_snapshot_codec()
    ref = codec.to_ref(snapshot)
    patch = AgentRunStatePatchV2(
        agent_run_id="run-1",
        expected_revision=1,
        source_node="execution",
        idempotency_key="bind-kb-snapshot",
        knowledge_base_snapshot_ref=ref,
        updated_at=NOW,
    )

    assert patch.knowledge_base_snapshot_ref == ArtifactRef(
        artifact_id=snapshot.snapshot_id,
        revision=1,
        artifact_hash=snapshot.snapshot_hash,
    )
    with pytest.raises(ValidationError):
        AgentRunStatePatchV2(
            agent_run_id="run-1",
            expected_revision=1,
            source_node="execution",
            idempotency_key="payload-must-not-enter-state",
            knowledge_base_snapshot_ref=snapshot,
            updated_at=NOW,
        )

    sink = _Sink()
    recorder = TraceLineageRecorder(sink, request_id="request-1")
    recorder.record(
        "resource.catalog.snapshot.bound",
        LineageProjection(
            schema="authorized_kb_catalog_snapshot",
            hash=f"sha256:{snapshot.snapshot_hash}",
            ref=f"kb_snapshot:{snapshot.snapshot_id}",
            count=1,
            reason="AUTHORIZED_KB_SNAPSHOT_BOUND",
        ),
    )
    attributes = sink.spans[0].attributes
    assert attributes["ref"] == f"kb_snapshot:{snapshot.snapshot_id}"
    assert attributes["count"] == 1
    assert "kb-a" not in str(attributes)


def test_chat_lineage_projection_uses_only_snapshot_ref_hash_and_count() -> None:
    snapshot = _snapshot((_snapshot_ref("kb-a", 12),))
    ref = authorized_knowledge_base_snapshot_codec().to_ref(snapshot)
    sink = _Sink()
    recorder = TraceLineageRecorder(sink, request_id="request-1")

    _record_knowledge_base_snapshot_lineage(
        recorder,
        SimpleNamespace(
            knowledge_base_snapshot_ref=ref,
            knowledge_base_snapshot=snapshot,
            duration_ms=7,
        ),
    )

    assert len(sink.spans) == 1
    span = sink.spans[0]
    assert span.name == "resource.catalog.snapshot.bound"
    assert span.attributes == {
        "schema": "authorized_kb_catalog_snapshot",
        "version": 1,
        "hash": f"sha256:{snapshot.snapshot_hash}",
        "ref": f"kb_snapshot:{snapshot.snapshot_id}",
        "count": 1,
        "reason": "AUTHORIZED_KB_SNAPSHOT_BOUND",
    }
    assert "kb-a" not in str(span.attributes)


def test_snapshot_lineage_preserves_replay_and_legacy_execution_lineage() -> None:
    snapshot = _snapshot((_snapshot_ref("kb-a", 12),))
    ref = authorized_knowledge_base_snapshot_codec().to_ref(snapshot)
    sink = _Sink()
    recorder = TraceLineageRecorder(sink, request_id="request-1")

    _record_knowledge_base_snapshot_lineage(
        recorder,
        SimpleNamespace(
            knowledge_base_snapshot_ref=ref,
            knowledge_base_snapshot=snapshot,
            duration_ms=7,
        ),
    )
    recorder.record(
        "replay.snapshot.created",
        LineageProjection(
            schema="replay_snapshot",
            hash=f"sha256:{'b' * 64}",
            ref="replay_snapshot:replay-1",
            reason="RESTRICTED_REPLAY_CAPTURED",
        ),
    )
    recorder.record(
        "legacy.execution.adapted",
        LineageProjection(
            schema="legacy_execution",
            ref="execution:chat",
            reason="LEGACY_ADAPTED",
        ),
    )

    assert [span.name for span in sink.spans] == [
        "resource.catalog.snapshot.bound",
        "replay.snapshot.created",
        "legacy.execution.adapted",
    ]
    assert sink.spans[1].parent_span_id == sink.spans[0].span_id
    assert sink.spans[2].parent_span_id == sink.spans[1].span_id


def test_concrete_descriptor_resolver_revalidates_db_versions_and_immutable_payload(
    tmp_path,
) -> None:
    snapshot_ref = _snapshot_ref("kb-a", 12)
    content_manifest_hash = canonical_sha256([])
    document_artifact_hash = canonical_sha256(
        {
            "schema_version": "knowledge-base-document-index-artifact.v1",
            "kb_id": "kb-a",
            "content_version_id": snapshot_ref.content_version_id,
            "content_manifest_hash": content_manifest_hash,
            "records": [],
        }
    )
    table_artifact_hash = canonical_sha256(
        {
            "schema_version": "knowledge-base-table-fact-index-artifact.v1",
            "kb_id": "kb-a",
            "content_version_id": snapshot_ref.content_version_id,
            "content_manifest_hash": content_manifest_hash,
            "facts": [],
        }
    )
    document_inspection = DocumentIndexArtifactInspectionV1(
        kb_id="kb-a",
        content_version_id=snapshot_ref.content_version_id,
        content_manifest_hash=content_manifest_hash,
        artifact_hash=document_artifact_hash,
        chunk_count=0,
        embedded_chunk_count=0,
    )
    table_inspection = TableFactIndexArtifactInspectionV1(
        kb_id="kb-a",
        content_version_id=snapshot_ref.content_version_id,
        content_manifest_hash=content_manifest_hash,
        artifact_hash=table_artifact_hash,
        fact_count=0,
    )
    vector = FakeVectorStore()
    descriptor_store = FileSystemKnowledgeBaseCandidateIndexArtifactStore(
        tmp_path,
        vector_store=vector,
    )
    descriptor_store.write_document_index_artifact(
        document_index_version_id=snapshot_ref.document_index_version_id,
        inspection=document_inspection,
        vector_inspection=VectorCollectionArtifactInspection(
            backend_ref="immutable-release-12",
            records=(),
        ),
    )
    descriptor_store.write_table_fact_index_artifact(
        table_fact_index_version_id=snapshot_ref.table_fact_index_version_id,
        inspection=table_inspection,
        facts=[],
    )
    versions = _VersionReader(
        KnowledgeBaseContentVersion(
            content_version_id=snapshot_ref.content_version_id,
            kb_id="kb-a",
            version=12,
            status="ready",
            manifest=(),
            created_at=NOW,
            retain_until=NOW + timedelta(days=360),
        ),
        KnowledgeBaseDocumentIndexVersion(
            document_index_version_id=snapshot_ref.document_index_version_id,
            kb_id="kb-a",
            content_version_id=snapshot_ref.content_version_id,
            version=12,
            status="ready",
            content_manifest_hash=content_manifest_hash,
            artifact_hash=document_artifact_hash,
            embedding_fingerprint="embedding-v1",
            chunk_count=0,
            created_at=NOW,
            ready_at=NOW,
            retain_until=NOW + timedelta(days=360),
        ),
        KnowledgeBaseTableFactIndexVersion(
            table_fact_index_version_id=snapshot_ref.table_fact_index_version_id,
            kb_id="kb-a",
            content_version_id=snapshot_ref.content_version_id,
            version=12,
            status="ready",
            content_manifest_hash=content_manifest_hash,
            artifact_hash=table_artifact_hash,
            fact_count=0,
            created_at=NOW,
            ready_at=NOW,
            retain_until=NOW + timedelta(days=360),
        ),
    )
    resolver = DescriptorKnowledgeBaseSnapshotArtifactResolver(descriptor_store, versions)

    resolved = resolver.resolve_knowledge_base_snapshot(snapshot_ref)

    assert resolved.document_index_binding.collection == "immutable-release-12"
    assert resolved.table_facts == ()
    assert default_knowledge_base_candidate_artifact_root().name == (
        "knowledge_base_candidate_indexes"
    )
    versions.document = versions.document.model_copy(update={"artifact_hash": "d" * 64})
    with pytest.raises(Exception, match="ARTIFACT_BINDING_MISMATCH"):
        resolver.resolve_knowledge_base_snapshot(snapshot_ref)


class _Sink:
    def __init__(self) -> None:
        self.spans = []

    def record_span(self, span) -> None:
        self.spans.append(span)


class _VersionReader:
    def __init__(self, content, document, table) -> None:
        self.content = content
        self.document = document
        self.table = table

    def get_content_version(self, kb_id, content_version_id):
        return self.content

    def get_document_index_version(self, kb_id, document_index_version_id):
        return self.document

    def get_table_fact_index_version(self, kb_id, table_fact_index_version_id):
        return self.table


def _snapshot_ref(kb_id: str, release_number: int) -> KnowledgeBaseSnapshotRef:
    return KnowledgeBaseSnapshotRef(
        kb_id=kb_id,
        release_id=f"release-{kb_id}-{release_number}",
        release_number=release_number,
        content_version_id=f"content-{kb_id}-{release_number}",
        document_index_version_id=f"document-index-{kb_id}-{release_number}",
        table_fact_index_version_id=f"table-index-{kb_id}-{release_number}",
        profile_version_id=f"profile-{kb_id}-{release_number}",
        profile_index_version_id=f"profile-index-{release_number}",
        release_manifest_hash=HASH_A,
        captured_row_version=release_number,
    )


def _snapshot(refs: tuple[KnowledgeBaseSnapshotRef, ...]) -> AuthorizedKnowledgeBaseCatalogSnapshot:
    return AuthorizedKnowledgeBaseCatalogSnapshot(
        snapshot_id=f"snapshot-{refs[0].release_number}",
        request_id="request-1",
        trace_id="request-1",
        scope_grant_id="grant-1",
        scope_grant_hash=HASH_A,
        knowledge_bases=refs,
        captured_at=NOW,
        expires_at=NOW + timedelta(minutes=5),
    )
