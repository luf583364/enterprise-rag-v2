from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.domain.knowledge_base.documents import (
    ContentVersionManifestItem,
    DocumentRevision,
    KnowledgeBaseContentVersion,
    KnowledgeBaseDocument,
)
from app.domain.knowledge_base.index_registry import (
    KnowledgeBaseDocumentIndexVersion,
    KnowledgeBaseTableFactIndexVersion,
)
from app.domain.knowledge_base.releases import (
    KnowledgeBaseProfileIndexVersion,
    KnowledgeBaseProfileVersion,
    KnowledgeBaseRelease,
    ProfileIndexMember,
)


NOW = datetime(2026, 8, 16, 8, tzinfo=UTC)
READY = NOW + timedelta(minutes=20)
RETAIN = READY + timedelta(days=360)
HASH_A = "a" * 64
HASH_B = "b" * 64
HASH_C = "c" * 64
HASH_D = "d" * 64


class _Store:
    def __init__(self) -> None:
        self.documents = {
            "doc-a": KnowledgeBaseDocument(document_id="doc-a", kb_id="kb-1", created_at=NOW),
            "doc-b": KnowledgeBaseDocument(document_id="doc-b", kb_id="kb-1", created_at=NOW),
        }
        self.revisions = {
            "rev-a": DocumentRevision(
                revision_id="rev-a",
                document_id="doc-a",
                kb_id="kb-1",
                revision_number=1,
                content_hash=HASH_A,
                byte_size=10,
                media_type="text/plain",
                storage_ref=f"sha256/{HASH_A[:2]}/{HASH_A}",
                created_at=NOW,
                retain_until=RETAIN,
            ),
            "rev-b": DocumentRevision(
                revision_id="rev-b",
                document_id="doc-b",
                kb_id="kb-1",
                revision_number=2,
                content_hash=HASH_B,
                byte_size=20,
                media_type="text/plain",
                storage_ref=f"sha256/{HASH_B[:2]}/{HASH_B}",
                created_at=NOW,
                retain_until=RETAIN,
            ),
        }
        self.content = KnowledgeBaseContentVersion(
            content_version_id="content-1",
            kb_id="kb-1",
            version=1,
            status="ready",
            manifest=(
                ContentVersionManifestItem(
                    document_id="doc-a",
                    revision_id="rev-a",
                    revision_number=1,
                    content_hash=HASH_A,
                    display_name="a.txt",
                    enabled=True,
                ),
                ContentVersionManifestItem(
                    document_id="doc-b",
                    revision_id="rev-b",
                    revision_number=2,
                    content_hash=HASH_B,
                    display_name="b.txt",
                    enabled=True,
                ),
            ),
            created_at=NOW,
            retain_until=RETAIN,
        )
        self.document_index = KnowledgeBaseDocumentIndexVersion(
            document_index_version_id="document-index-1",
            kb_id="kb-1",
            content_version_id="content-1",
            version=1,
            status="ready",
            content_manifest_hash=self.content.manifest_hash,
            artifact_hash=HASH_C,
            embedding_fingerprint="embed-v1",
            chunk_count=4,
            created_at=NOW,
            ready_at=READY,
            retain_until=RETAIN,
        )
        self.table_index = KnowledgeBaseTableFactIndexVersion(
            table_fact_index_version_id="table-index-1",
            kb_id="kb-1",
            content_version_id="content-1",
            version=1,
            status="ready",
            content_manifest_hash=self.content.manifest_hash,
            artifact_hash=HASH_D,
            fact_count=1,
            created_at=NOW,
            ready_at=READY,
            retain_until=RETAIN,
        )
        self.profile = KnowledgeBaseProfileVersion(
            profile_version_id="profile-1",
            kb_id="kb-1",
            version=1,
            name="approved",
            description="approved by a human owner",
            approved_by="owner-1",
            approved_at=NOW,
            retain_until=RETAIN,
        )
        self.profile_index = KnowledgeBaseProfileIndexVersion(
            profile_index_version_id="profile-index-1",
            version=1,
            status="ready",
            members=(ProfileIndexMember(kb_id="kb-1", profile_version_id="profile-1"),),
            artifact_hash=HASH_A,
            embedding_fingerprint="embed-v1",
            created_at=NOW,
            ready_at=READY,
            retain_until=RETAIN,
        )

    def get_content_version(self, kb_id, object_id):
        return self.content if (kb_id, object_id) == ("kb-1", "content-1") else None

    def get_document_index_version(self, kb_id, object_id):
        return self.document_index if (kb_id, object_id) == ("kb-1", "document-index-1") else None

    def get_table_fact_index_version(self, kb_id, object_id):
        return self.table_index if (kb_id, object_id) == ("kb-1", "table-index-1") else None

    def get_profile_version(self, kb_id, object_id):
        return self.profile if (kb_id, object_id) == ("kb-1", "profile-1") else None

    def get_profile_index_version(self, object_id):
        return self.profile_index if object_id == "profile-index-1" else None

    def get_document(self, kb_id, object_id):
        return self.documents.get(object_id) if kb_id == "kb-1" else None

    def get_revision(self, kb_id, object_id):
        return self.revisions.get(object_id) if kb_id == "kb-1" else None


class _Inspector:
    def __init__(self) -> None:
        from app.application.knowledge_base.knowledge_base_release_validator import (
            DocumentIndexArtifactInspection,
            TableFactIndexArtifactInspection,
        )

        self.document = DocumentIndexArtifactInspection(
            kb_id="kb-1",
            content_version_id="content-1",
            content_manifest_hash=HASH_A,
            artifact_hash=HASH_C,
            chunk_count=4,
            embedded_chunk_count=4,
            document_ids=("doc-a", "doc-b"),
            unknown_document_ids=(),
            smoke_document_ids=("doc-a",),
        )
        self.table = TableFactIndexArtifactInspection(
            kb_id="kb-1",
            content_version_id="content-1",
            content_manifest_hash=HASH_A,
            artifact_hash=HASH_D,
            fact_count=1,
            document_ids=("doc-b",),
            unknown_document_ids=(),
        )

    def bind_manifest(self, manifest_hash: str) -> None:
        self.document = self.document.model_copy(update={"content_manifest_hash": manifest_hash})
        self.table = self.table.model_copy(update={"content_manifest_hash": manifest_hash})

    def get_document_index_artifact(self, kb_id, object_id):
        return self.document

    def get_table_fact_index_artifact(self, kb_id, object_id):
        return self.table


class _ProfileArtifactInspector:
    def __init__(self, store: _Store) -> None:
        from app.application.knowledge_base.knowledge_base_profile_index_builder import (
            ProfileIndexArtifactMember,
            PublishedProfileIndexArtifact,
        )

        self.artifact = PublishedProfileIndexArtifact(
            artifact_hash=store.profile_index.artifact_hash,
            embedded_member_count=1,
            members=(
                ProfileIndexArtifactMember(
                    kb_id=store.profile.kb_id,
                    profile_version_id=store.profile.profile_version_id,
                    profile_hash=store.profile.profile_hash,
                ),
            ),
            embedding_fingerprint=store.profile_index.embedding_fingerprint,
            backend_ref="private://profile-index/profile-index-1",
        )

    def inspect(self, *, profile_index_version_id: str):
        assert profile_index_version_id == "profile-index-1"
        return self.artifact


def _release(**updates) -> KnowledgeBaseRelease:
    values = dict(
        release_id="release-1",
        kb_id="kb-1",
        release_number=1,
        status="ready",
        content_version_id="content-1",
        document_index_version_id="document-index-1",
        table_fact_index_version_id="table-index-1",
        profile_version_id="profile-1",
        profile_index_version_id="profile-index-1",
        created_at=NOW,
        ready_at=READY,
        retain_until=RETAIN,
    )
    values.update(updates)
    return KnowledgeBaseRelease(**values)


def _validator(
    store: _Store,
    inspector: _Inspector,
    profile_inspector: _ProfileArtifactInspector | None = None,
):
    from app.application.knowledge_base.knowledge_base_release_validator import (
        KnowledgeBaseReleaseValidator,
    )

    if (
        inspector.document.content_manifest_hash == HASH_A
        and inspector.table.content_manifest_hash == HASH_A
    ):
        inspector.bind_manifest(store.content.manifest_hash)
    return KnowledgeBaseReleaseValidator(
        store=store,
        artifact_inspector=inspector,
        profile_artifact_inspector=profile_inspector or _ProfileArtifactInspector(store),
    )


def test_validator_accepts_complete_ready_lineage() -> None:
    store = _Store()
    inspector = _Inspector()

    result = _validator(store, inspector).validate(_release())

    assert result.content_version == store.content
    assert result.document_index_version == store.document_index
    assert result.table_fact_index_version == store.table_index
    assert result.profile_index_version == store.profile_index


@pytest.mark.parametrize(
    ("mutation", "code"),
    [
        ("revision_hash", "REVISION_BINDING_MISMATCH"),
        ("missing_revision", "REVISION_NOT_FOUND"),
        ("partial_embedding", "DOCUMENT_INDEX_EMBEDDING_INCOMPLETE"),
        ("unknown_document", "DOCUMENT_INDEX_UNKNOWN_DOCUMENT"),
        ("artifact_hash", "DOCUMENT_INDEX_ARTIFACT_MISMATCH"),
        ("embedding_fingerprint", "DOCUMENT_INDEX_EMBEDDING_FINGERPRINT_MISMATCH"),
        ("cross_index_fingerprint", "RELEASE_EMBEDDING_FINGERPRINT_MISMATCH"),
        ("published_without_snapshot", "DOCUMENT_INDEX_EMBEDDING_SNAPSHOT_MISSING"),
        ("manifest_hash", "DOCUMENT_INDEX_MANIFEST_MISMATCH"),
        ("table_unknown_document", "TABLE_FACT_INDEX_UNKNOWN_DOCUMENT"),
        ("table_artifact_hash", "TABLE_FACT_INDEX_ARTIFACT_MISMATCH"),
        ("smoke_unknown", "DOCUMENT_INDEX_SMOKE_TEST_FAILED"),
        ("deadline", "RELEASE_BUILD_DEADLINE_EXCEEDED"),
    ],
)
def test_validator_rejects_incomplete_or_drifted_artifacts(mutation: str, code: str) -> None:
    store = _Store()
    inspector = _Inspector()
    release = _release()
    inspector.bind_manifest(store.content.manifest_hash)

    if mutation == "revision_hash":
        store.revisions["rev-a"] = store.revisions["rev-a"].model_copy(
            update={"content_hash": HASH_B}
        )
    elif mutation == "missing_revision":
        del store.revisions["rev-a"]
    elif mutation == "partial_embedding":
        inspector.document = inspector.document.model_copy(update={"embedded_chunk_count": 3})
    elif mutation == "unknown_document":
        inspector.document = inspector.document.model_copy(
            update={"unknown_document_ids": ("doc-x",)}
        )
    elif mutation == "artifact_hash":
        inspector.document = inspector.document.model_copy(update={"artifact_hash": HASH_A})
    elif mutation == "embedding_fingerprint":
        inspector.document = inspector.document.model_copy(
            update={"embedding_fingerprint": "different-space"}
        )
    elif mutation == "cross_index_fingerprint":
        store.document_index = store.document_index.model_copy(
            update={"embedding_fingerprint": "embed-v2"}
        )
        inspector.document = inspector.document.model_copy(
            update={"embedding_fingerprint": "embed-v2"}
        )
    elif mutation == "published_without_snapshot":
        fingerprint = f"model-access-embedding.v1:{HASH_A}"
        store.document_index = store.document_index.model_copy(
            update={"embedding_fingerprint": fingerprint}
        )
        store.profile_index = store.profile_index.model_copy(
            update={"embedding_fingerprint": fingerprint}
        )
        inspector.document = inspector.document.model_copy(
            update={"embedding_fingerprint": fingerprint}
        )
    elif mutation == "manifest_hash":
        inspector.document = inspector.document.model_copy(update={"content_manifest_hash": HASH_A})
    elif mutation == "table_unknown_document":
        inspector.table = inspector.table.model_copy(update={"unknown_document_ids": ("doc-x",)})
    elif mutation == "table_artifact_hash":
        inspector.table = inspector.table.model_copy(update={"artifact_hash": HASH_A})
    elif mutation == "smoke_unknown":
        inspector.document = inspector.document.model_copy(
            update={"smoke_document_ids": ("doc-x",)}
        )
    elif mutation == "deadline":
        release = _release(ready_at=NOW + timedelta(hours=4, seconds=1))

    with pytest.raises(ValueError, match=code):
        _validator(store, inspector).validate(release)


@pytest.mark.parametrize("state", ["building", "failed"])
def test_validator_rejects_non_ready_release_inputs(state: str) -> None:
    store = _Store()
    inspector = _Inspector()
    if state == "building":
        store.document_index = store.document_index.model_copy(
            update={"status": "building", "artifact_hash": None, "ready_at": None}
        )
    else:
        store.document_index = store.document_index.model_copy(
            update={
                "status": "failed",
                "artifact_hash": None,
                "ready_at": None,
                "failure_code": "BUILD_FAILED",
            }
        )

    with pytest.raises(ValueError, match="RELEASE_BINDINGS_NOT_READY"):
        _validator(store, inspector).validate(_release())


@pytest.mark.parametrize("field", ["tombstoned_at", "emergency_disabled"])
def test_validator_rejects_unavailable_manifest_document(field: str) -> None:
    store = _Store()
    inspector = _Inspector()
    value = READY if field == "tombstoned_at" else True
    store.documents["doc-a"] = store.documents["doc-a"].model_copy(update={field: value})

    with pytest.raises(ValueError, match="RELEASE_DOCUMENT_UNAVAILABLE"):
        _validator(store, inspector).validate(_release())


def test_validator_requires_exact_shared_profile_member_and_same_kb() -> None:
    store = _Store()
    inspector = _Inspector()
    store.profile_index = store.profile_index.model_copy(
        update={"members": (ProfileIndexMember(kb_id="kb-other", profile_version_id="profile-1"),)}
    )

    with pytest.raises(ValueError, match="RELEASE_BINDING_MISMATCH"):
        _validator(store, inspector).validate(_release())


def test_validator_reinspects_exact_profile_artifact_members() -> None:
    from app.application.knowledge_base.knowledge_base_profile_index_builder import (
        ProfileIndexArtifactMember,
    )

    store = _Store()
    inspector = _Inspector()
    profile_inspector = _ProfileArtifactInspector(store)
    profile_inspector.artifact = type(profile_inspector.artifact)(
        artifact_hash=profile_inspector.artifact.artifact_hash,
        embedded_member_count=profile_inspector.artifact.embedded_member_count,
        members=(
            ProfileIndexArtifactMember(
                kb_id="kb-1",
                profile_version_id="profile-1",
                profile_hash=HASH_B,
            ),
        ),
        embedding_fingerprint=profile_inspector.artifact.embedding_fingerprint,
        backend_ref=profile_inspector.artifact.backend_ref,
    )

    with pytest.raises(ValueError, match="PROFILE_INDEX_ARTIFACT_MISMATCH"):
        _validator(store, inspector, profile_inspector).validate(_release())


@pytest.mark.parametrize("artifact_kind", ["document", "table"])
def test_validator_computes_unknown_documents_from_actual_artifact_set(
    artifact_kind: str,
) -> None:
    store = _Store()
    inspector = _Inspector()
    inspector.bind_manifest(store.content.manifest_hash)
    if artifact_kind == "document":
        inspector.document = inspector.document.model_copy(
            update={
                "document_ids": ("doc-a", "doc-b", "doc-x"),
                "unknown_document_ids": (),
            }
        )
        code = "DOCUMENT_INDEX_UNKNOWN_DOCUMENT"
    else:
        inspector.table = inspector.table.model_copy(
            update={"document_ids": ("doc-b", "doc-x"), "unknown_document_ids": ()}
        )
        code = "TABLE_FACT_INDEX_UNKNOWN_DOCUMENT"

    with pytest.raises(ValueError, match=code):
        _validator(store, inspector).validate(_release())


def test_empty_manifest_allows_zero_chunk_zero_fact_ready_candidate() -> None:
    store = _Store()
    store.content = store.content.model_copy(update={"manifest": ()})
    manifest_hash = store.content.manifest_hash
    store.document_index = store.document_index.model_copy(
        update={
            "content_manifest_hash": manifest_hash,
            "chunk_count": 0,
        }
    )
    store.table_index = store.table_index.model_copy(
        update={
            "content_manifest_hash": manifest_hash,
            "fact_count": 0,
        }
    )
    inspector = _Inspector()
    inspector.document = inspector.document.model_copy(
        update={
            "content_manifest_hash": manifest_hash,
            "chunk_count": 0,
            "embedded_chunk_count": 0,
            "document_ids": (),
            "unknown_document_ids": (),
            "smoke_document_ids": (),
        }
    )
    inspector.table = inspector.table.model_copy(
        update={
            "content_manifest_hash": manifest_hash,
            "fact_count": 0,
            "document_ids": (),
            "unknown_document_ids": (),
        }
    )

    result = _validator(store, inspector).validate(_release())

    assert result.document_artifact.chunk_count == 0
    assert result.table_fact_artifact.fact_count == 0
