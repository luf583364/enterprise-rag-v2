"""Contract tests for immutable knowledge-base releases and request snapshots."""

from datetime import UTC, datetime, timedelta
from inspect import signature

import pytest
from pydantic import TypeAdapter, ValidationError

from app.domain.knowledge_base.change_jobs import (
    AddDocumentChange,
    DeleteDocumentChange,
    KnowledgeBaseChangeJob,
    KnowledgeBaseChangeSpec,
    RenameDocumentChange,
    ReplaceDocumentChange,
)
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
from app.domain.knowledge_base.ports import (
    KnowledgeBaseChangeJobStore,
    KnowledgeBaseVersionReader,
    KnowledgeBaseVersionWriter,
)
from app.domain.knowledge_base.registry import KnowledgeBase
from app.domain.knowledge_base.releases import (
    KnowledgeBaseActivationEvent,
    KnowledgeBaseProfileDraft,
    KnowledgeBaseProfileIndexVersion,
    KnowledgeBaseProfileVersion,
    KnowledgeBaseRelease,
    ProfileIndexMember,
    validate_release_bindings,
)
from app.domain.knowledge_base.snapshots import (
    MAX_AUTHORIZED_CATALOG_SNAPSHOT_BYTES,
    AuthorizedKnowledgeBaseCatalogSnapshot,
    KnowledgeBaseSnapshotRef,
)


NOW = datetime(2026, 8, 15, 9, 30, tzinfo=UTC)
RETAIN_UNTIL = NOW + timedelta(days=360)
HASH_A = "a" * 64
HASH_B = "b" * 64


def _manifest_item(document_id: str = "doc-1") -> ContentVersionManifestItem:
    return ContentVersionManifestItem(
        document_id=document_id,
        revision_id=f"rev-{document_id}",
        revision_number=1,
        content_hash=HASH_A,
        display_name=f"{document_id}.pdf",
        enabled=True,
    )


def _content_version(kb_id: str = "kb-1") -> KnowledgeBaseContentVersion:
    return KnowledgeBaseContentVersion(
        content_version_id="content-v1",
        kb_id=kb_id,
        version=1,
        status="ready",
        manifest=(_manifest_item(),),
        created_at=NOW,
        retain_until=RETAIN_UNTIL,
    )


def _document_index(kb_id: str = "kb-1") -> KnowledgeBaseDocumentIndexVersion:
    return KnowledgeBaseDocumentIndexVersion(
        document_index_version_id="document-index-v1",
        kb_id=kb_id,
        content_version_id="content-v1",
        version=1,
        status="ready",
        content_manifest_hash=_content_version(kb_id).manifest_hash,
        artifact_hash=HASH_B,
        embedding_fingerprint="embedding-3:dim-2048:v1",
        chunk_count=12,
        created_at=NOW,
        ready_at=NOW,
        retain_until=RETAIN_UNTIL,
    )


def _profile_version(kb_id: str = "kb-1") -> KnowledgeBaseProfileVersion:
    return KnowledgeBaseProfileVersion(
        profile_version_id="profile-v1",
        kb_id=kb_id,
        version=1,
        name="东华能源制度库",
        description="经人工批准的制度与流程知识库画像。",
        routing_terms=("制度", "流程"),
        business_domains=("operations",),
        entity_types=("policy",),
        approved_by="owner-1",
        approved_at=NOW,
        retain_until=RETAIN_UNTIL,
    )


def _table_fact_index(kb_id: str = "kb-1") -> KnowledgeBaseTableFactIndexVersion:
    return KnowledgeBaseTableFactIndexVersion(
        table_fact_index_version_id="table-fact-index-v1",
        kb_id=kb_id,
        content_version_id="content-v1",
        version=1,
        status="ready",
        content_manifest_hash=_content_version(kb_id).manifest_hash,
        artifact_hash=HASH_A,
        fact_count=7,
        created_at=NOW,
        ready_at=NOW,
        retain_until=RETAIN_UNTIL,
    )


def _profile_index() -> KnowledgeBaseProfileIndexVersion:
    return KnowledgeBaseProfileIndexVersion(
        profile_index_version_id="profile-index-shared-v1",
        version=1,
        status="ready",
        members=(
            ProfileIndexMember(kb_id="kb-1", profile_version_id="profile-v1"),
            ProfileIndexMember(kb_id="kb-2", profile_version_id="profile-v2"),
        ),
        artifact_hash=HASH_A,
        embedding_fingerprint="embedding-3:dim-2048:v1",
        created_at=NOW,
        ready_at=NOW,
        retain_until=RETAIN_UNTIL,
    )


def _release(kb_id: str = "kb-1") -> KnowledgeBaseRelease:
    return KnowledgeBaseRelease(
        release_id="kb-release-v1",
        kb_id=kb_id,
        release_number=1,
        status="ready",
        content_version_id="content-v1",
        document_index_version_id="document-index-v1",
        table_fact_index_version_id="table-fact-index-v1",
        profile_version_id="profile-v1",
        profile_index_version_id="profile-index-shared-v1",
        created_at=NOW,
        ready_at=NOW,
        retain_until=RETAIN_UNTIL,
    )


def _snapshot_ref(kb_id: str = "kb-1") -> KnowledgeBaseSnapshotRef:
    return KnowledgeBaseSnapshotRef(
        kb_id=kb_id,
        release_id=f"release-{kb_id}",
        release_number=1,
        content_version_id=f"content-{kb_id}",
        document_index_version_id=f"document-index-{kb_id}",
        table_fact_index_version_id=f"table-index-{kb_id}",
        profile_version_id=f"profile-{kb_id}",
        profile_index_version_id="profile-index-shared-v1",
        release_manifest_hash=HASH_A,
        captured_row_version=3,
    )


def test_document_contracts_are_strict_frozen_and_preserve_stable_document_identity() -> None:
    document = KnowledgeBaseDocument(
        document_id="file-stable-1",
        kb_id="kb-1",
        created_at=NOW,
    )
    revision = DocumentRevision(
        revision_id="revision-2",
        document_id=document.document_id,
        kb_id=document.kb_id,
        revision_number=2,
        content_hash=HASH_A,
        byte_size=42,
        media_type="application/pdf",
        storage_ref="sha256/aa/content",
        created_at=NOW,
        retain_until=RETAIN_UNTIL,
    )

    assert document.document_id == "file-stable-1"
    assert revision.document_id == document.document_id
    with pytest.raises(ValidationError):
        document.document_id = "replacement-id"  # type: ignore[misc]
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        DocumentRevision.model_validate({**revision.model_dump(), "sql": "select 1"})
    with pytest.raises(ValidationError, match="timezone-aware"):
        DocumentRevision.model_validate(
            {**revision.model_dump(), "created_at": datetime(2026, 8, 15, 9, 30)}
        )


def test_existing_registry_identity_has_release_pointer_cas_and_emergency_state() -> None:
    kb = KnowledgeBase(
        kb_id="kb-1",
        name="制度库",
        collection_name="kb_kb-1",
        created_at=NOW,
        updated_at=NOW,
    )

    assert kb.active_release_id is None
    assert kb.row_version == 0
    assert kb.emergency_disabled is False
    assert kb.migration_state == "legacy"
    kb.row_version = 1
    assert kb.row_version == 1
    with pytest.raises(ValidationError, match="legacy"):
        KnowledgeBase(
            kb_id="kb-legacy",
            name="Legacy KB",
            collection_name="kb_default",
            migration_state="legacy",
            active_release_id="release-invalid",
        )
    with pytest.raises(ValidationError, match="release_v1"):
        KnowledgeBase(
            kb_id="kb-release",
            name="Release KB",
            collection_name="kb_release",
            migration_state="release_v1",
        )
    for invalid_release_id in ("", "   "):
        with pytest.raises(ValidationError):
            KnowledgeBase(
                kb_id="kb-release",
                name="Release KB",
                collection_name="kb_release",
                migration_state="release_v1",
                active_release_id=invalid_release_id,
            )


def test_kb_and_document_ids_match_existing_string_64_storage_columns() -> None:
    with pytest.raises(ValidationError, match="at most 64"):
        KnowledgeBaseDocument(document_id="d" * 65, kb_id="kb-1", created_at=NOW)
    with pytest.raises(ValidationError, match="at most 64"):
        KnowledgeBaseDocument(document_id="doc-1", kb_id="k" * 65, created_at=NOW)
    with pytest.raises(ValidationError, match="at most 64"):
        KnowledgeBase(kb_id="k" * 65, name="KB", collection_name="legacy")


def test_content_manifest_requires_sorted_unique_documents_and_has_stable_hash() -> None:
    version = KnowledgeBaseContentVersion(
        content_version_id="content-v2",
        kb_id="kb-1",
        version=2,
        status="ready",
        manifest=(_manifest_item("doc-1"), _manifest_item("doc-2")),
        created_at=NOW,
        retain_until=RETAIN_UNTIL,
    )
    equivalent = KnowledgeBaseContentVersion.model_validate(version.model_dump(mode="json"))

    assert version.manifest_hash == equivalent.manifest_hash
    assert version.contract_hash == equivalent.contract_hash
    with pytest.raises(ValidationError, match="sorted"):
        KnowledgeBaseContentVersion(
            content_version_id="content-v2",
            kb_id="kb-1",
            version=2,
            status="ready",
            manifest=(_manifest_item("doc-2"), _manifest_item("doc-1")),
            created_at=NOW,
            retain_until=RETAIN_UNTIL,
        )
    with pytest.raises(ValidationError, match="unique"):
        KnowledgeBaseContentVersion(
            content_version_id="content-v2",
            kb_id="kb-1",
            version=2,
            status="ready",
            manifest=(_manifest_item(), _manifest_item()),
            created_at=NOW,
            retain_until=RETAIN_UNTIL,
        )

    empty = KnowledgeBaseContentVersion(
        content_version_id="content-empty-v3",
        kb_id="kb-1",
        version=3,
        status="ready",
        manifest=(),
        created_at=NOW,
        retain_until=RETAIN_UNTIL,
    )
    equivalent_empty = KnowledgeBaseContentVersion.model_validate(empty.model_dump(mode="json"))
    assert empty.manifest == ()
    assert empty.manifest_hash == equivalent_empty.manifest_hash
    assert len(empty.manifest_hash) == 64


def test_document_index_and_profile_index_reject_invalid_states_and_unstable_sets() -> None:
    with pytest.raises(ValidationError, match="ready_at"):
        _document_index().model_copy(update={"status": "ready", "ready_at": None}).model_validate(
            {**_document_index().model_dump(), "ready_at": None}
        )
    with pytest.raises(ValidationError, match="sorted and unique"):
        KnowledgeBaseProfileIndexVersion(
            profile_index_version_id="profile-index-shared-v1",
            version=1,
            status="ready",
            members=(
                ProfileIndexMember(kb_id="kb-2", profile_version_id="profile-v2"),
                ProfileIndexMember(kb_id="kb-1", profile_version_id="profile-v1"),
            ),
            artifact_hash=HASH_A,
            embedding_fingerprint="embed-v1",
            created_at=NOW,
            ready_at=NOW,
            retain_until=RETAIN_UNTIL,
        )
    with pytest.raises(ValidationError, match="sorted and unique"):
        KnowledgeBaseProfileIndexVersion.model_validate(
            {
                **_profile_index().model_dump(),
                "members": (
                    ProfileIndexMember(kb_id="kb-1", profile_version_id="profile-v1"),
                    ProfileIndexMember(kb_id="kb-1", profile_version_id="profile-v1"),
                ),
            }
        )
    with pytest.raises(ValidationError, match="ready_at"):
        KnowledgeBaseTableFactIndexVersion(
            table_fact_index_version_id="table-fact-index-v1",
            kb_id="kb-1",
            content_version_id="content-v1",
            version=1,
            status="ready",
            content_manifest_hash=HASH_A,
            artifact_hash=HASH_B,
            fact_count=1,
            created_at=NOW,
            retain_until=RETAIN_UNTIL,
        )


def test_profile_draft_cannot_masquerade_as_an_approved_profile_version() -> None:
    draft = KnowledgeBaseProfileDraft(
        profile_draft_id="draft-1",
        kb_id="kb-1",
        name="候选画像",
        description="模型只可生成候选画像，不能自动批准。",
        routing_terms=("制度",),
        business_domains=("operations",),
        entity_types=("policy",),
        created_at=NOW,
        created_by="profile-suggester-v1",
    )

    assert "approved_by" not in type(draft).model_fields
    with pytest.raises(ValidationError, match="approved_by"):
        KnowledgeBaseProfileVersion.model_validate(
            {
                **draft.model_dump(),
                "profile_version_id": "profile-v1",
                "version": 1,
                "approved_by": "",
                "approved_at": NOW,
            }
        )
    with pytest.raises(ValidationError, match="at most 128"):
        KnowledgeBaseProfileDraft(
            profile_draft_id="draft-long-term",
            kb_id="kb-1",
            name="候选画像",
            description="候选画像。",
            routing_terms=("x" * 129,),
            created_at=NOW,
            created_by="profile-suggester-v1",
        )


def test_release_bindings_are_same_kb_ready_and_table_fact_versioned() -> None:
    release = _release()
    content = _content_version()
    document_index = _document_index()
    table_fact_index = _table_fact_index()
    profile = _profile_version()
    profile_index = _profile_index()

    validate_release_bindings(
        release=release,
        content_version=content,
        document_index_version=document_index,
        table_fact_index_version=table_fact_index,
        profile_version=profile,
        profile_index_version=profile_index,
    )
    assert release.table_fact_index_version_id == "table-fact-index-v1"

    with pytest.raises(ValueError, match="same kb_id"):
        validate_release_bindings(
            release=release,
            content_version=_content_version("kb-other"),
            document_index_version=document_index,
            table_fact_index_version=table_fact_index,
            profile_version=profile,
            profile_index_version=profile_index,
        )
    with pytest.raises(ValueError, match="ready"):
        validate_release_bindings(
            release=release,
            content_version=KnowledgeBaseContentVersion(
                content_version_id="content-v1",
                kb_id="kb-1",
                version=1,
                status="building",
                manifest=(_manifest_item(),),
                created_at=NOW,
                retain_until=RETAIN_UNTIL,
            ),
            document_index_version=document_index,
            table_fact_index_version=table_fact_index,
            profile_version=profile,
            profile_index_version=profile_index,
        )

    wrong_shared_member = KnowledgeBaseProfileIndexVersion(
        profile_index_version_id="profile-index-shared-v2",
        version=2,
        status="ready",
        members=(ProfileIndexMember(kb_id="kb-other", profile_version_id="profile-v1"),),
        artifact_hash=HASH_A,
        embedding_fingerprint="embedding-3:dim-2048:v1",
        created_at=NOW,
        ready_at=NOW,
        retain_until=RETAIN_UNTIL,
    )
    with pytest.raises(ValueError, match="kb/profile"):
        validate_release_bindings(
            release=_release().model_copy(
                update={"profile_index_version_id": "profile-index-shared-v2"}
            ),
            content_version=content,
            document_index_version=document_index,
            table_fact_index_version=table_fact_index,
            profile_version=profile,
            profile_index_version=wrong_shared_member,
        )


def test_release_state_and_activation_event_do_not_mutate_release_activity() -> None:
    release = _release()
    assert "active" not in type(release).model_fields
    assert release.status == "ready"
    event = KnowledgeBaseActivationEvent(
        activation_event_id="activate-1",
        kb_id="kb-1",
        action="activate",
        previous_release_id=None,
        release_id=release.release_id,
        expected_row_version=2,
        resulting_row_version=3,
        actor_id="owner-1",
        reason="initial baseline activation",
        occurred_at=NOW,
        retain_until=RETAIN_UNTIL,
    )
    assert event.resulting_row_version == event.expected_row_version + 1

    with pytest.raises(ValidationError, match="exactly one"):
        KnowledgeBaseActivationEvent.model_validate(
            {**event.model_dump(), "resulting_row_version": 5}
        )
    with pytest.raises(ValidationError, match="previous_release_id"):
        KnowledgeBaseActivationEvent.model_validate({**event.model_dump(), "action": "rollback"})


def test_retain_until_is_aware_and_not_before_each_artifact_baseline() -> None:
    revision = DocumentRevision(
        revision_id="revision-retention",
        document_id="doc-1",
        kb_id="kb-1",
        revision_number=1,
        content_hash=HASH_A,
        byte_size=1,
        media_type="text/plain",
        storage_ref="sha256/aa/content",
        created_at=NOW,
        retain_until=RETAIN_UNTIL,
    )
    event = KnowledgeBaseActivationEvent(
        activation_event_id="activation-retention",
        kb_id="kb-1",
        action="activate",
        previous_release_id=None,
        release_id="release-1",
        expected_row_version=0,
        resulting_row_version=1,
        actor_id="owner-1",
        reason="baseline",
        occurred_at=NOW,
        retain_until=RETAIN_UNTIL,
    )
    retained = (
        revision,
        _content_version(),
        _document_index(),
        _table_fact_index(),
        _profile_version(),
        _profile_index(),
        _release(),
        event,
    )

    for artifact in retained:
        with pytest.raises(ValidationError, match="retain_until"):
            type(artifact).model_validate(
                {
                    **artifact.model_dump(),
                    "retain_until": NOW - timedelta(seconds=1),
                }
            )
        with pytest.raises(ValidationError, match="timezone-aware"):
            type(artifact).model_validate(
                {
                    **artifact.model_dump(),
                    "retain_until": datetime(2027, 8, 10, 9, 30),
                }
            )


@pytest.mark.parametrize(
    "change",
    [
        AddDocumentChange(
            document_id="doc-new",
            revision_id="rev-new",
            content_hash=HASH_A,
            display_name="new.pdf",
        ),
        ReplaceDocumentChange(
            document_id="doc-1",
            base_revision_id="rev-old",
            revision_id="rev-new",
            content_hash=HASH_A,
        ),
        RenameDocumentChange(
            document_id="doc-1",
            display_name="renamed.pdf",
        ),
        DeleteDocumentChange(document_id="doc-1"),
    ],
)
def test_change_spec_is_a_closed_discriminated_union(change: object) -> None:
    adapter = TypeAdapter(KnowledgeBaseChangeSpec)
    payload = change.model_dump(mode="json")  # type: ignore[union-attr]
    assert adapter.validate_python(payload) == change

    invalid = {**payload, "change_type": "execute_sql"}
    with pytest.raises(ValidationError):
        adapter.validate_python(invalid)


def test_change_job_state_machine_is_bounded_and_safe() -> None:
    change = RenameDocumentChange(
        document_id="doc-1",
        display_name="renamed.pdf",
    )
    job = KnowledgeBaseChangeJob(
        change_job_id="change-job-1",
        kb_id="kb-1",
        idempotency_key="rename:kb-1:doc-1:content-v1",
        status="queued",
        change=change,
        attempt_count=0,
        max_attempts=3,
        base_content_version_id="content-v1",
        created_at=NOW,
        updated_at=NOW,
    )
    assert job.change.change_type == "rename_document"
    assert "base_content_version_id" not in RenameDocumentChange.model_fields
    assert "base_content_version_id" not in DeleteDocumentChange.model_fields

    with pytest.raises(ValidationError, match="attempt_count"):
        KnowledgeBaseChangeJob.model_validate({**job.model_dump(), "attempt_count": 4})
    with pytest.raises(ValidationError):
        KnowledgeBaseChangeJob.model_validate(
            {
                **job.model_dump(),
                "status": "failed",
                "attempt_count": 1,
                "error": {"code": "BUILD_FAILED", "message_key": "select * from users"},
            }
        )
    with pytest.raises(ValidationError, match="safe error"):
        KnowledgeBaseChangeJob.model_validate(
            {**job.model_dump(), "status": "failed", "attempt_count": 1}
        )
    with pytest.raises(ValidationError, match="retryable.*max_attempts"):
        KnowledgeBaseChangeJob.model_validate(
            {
                **job.model_dump(),
                "status": "failed",
                "attempt_count": 1,
                "started_at": NOW,
                "completed_at": NOW + timedelta(minutes=1),
                "updated_at": NOW + timedelta(minutes=1),
                "error": {
                    "code": "TEMPORARY_FAILURE",
                    "message_key": "knowledge_base.temporary_failure",
                    "retryable": True,
                },
            }
        )
    exhausted_retry = KnowledgeBaseChangeJob.model_validate(
        {
            **job.model_dump(),
            "status": "failed",
            "attempt_count": 3,
            "started_at": NOW,
            "completed_at": NOW + timedelta(minutes=1),
            "updated_at": NOW + timedelta(minutes=1),
            "error": {
                "code": "TEMPORARY_FAILURE",
                "message_key": "knowledge_base.temporary_failure",
                "retryable": True,
            },
        }
    )
    assert exhausted_retry.error is not None
    assert exhausted_retry.error.retryable is True

    with pytest.raises(ValidationError, match="base_content_version_id"):
        KnowledgeBaseChangeJob.model_validate({**job.model_dump(), "base_content_version_id": None})
    with pytest.raises(ValidationError, match="result"):
        KnowledgeBaseChangeJob.model_validate(
            {**job.model_dump(), "result_content_version_id": "content-v2"}
        )
    with pytest.raises(ValidationError, match="result"):
        KnowledgeBaseChangeJob.model_validate(
            {
                **job.model_dump(),
                "status": "running",
                "started_at": NOW,
                "result_content_version_id": "content-v2",
            }
        )

    cancelled = KnowledgeBaseChangeJob(
        **{
            **job.model_dump(),
            "status": "cancelled",
            "attempt_count": 1,
            "started_at": NOW,
            "completed_at": NOW + timedelta(minutes=1),
            "updated_at": NOW + timedelta(minutes=1),
        }
    )
    assert cancelled.error is None
    assert cancelled.result_content_version_id is None
    with pytest.raises(ValidationError, match="updated_at"):
        KnowledgeBaseChangeJob.model_validate({**cancelled.model_dump(), "updated_at": NOW})
    with pytest.raises(ValidationError, match="result"):
        KnowledgeBaseChangeJob.model_validate(
            {**cancelled.model_dump(), "result_content_version_id": "content-v2"}
        )
    with pytest.raises(ValidationError, match="cannot carry an error"):
        KnowledgeBaseChangeJob.model_validate(
            {
                **cancelled.model_dump(),
                "error": {
                    "code": "CANCELLED",
                    "message_key": "knowledge_base.cancelled",
                },
            }
        )
    with pytest.raises(ValidationError, match="completed_at"):
        KnowledgeBaseChangeJob.model_validate(
            {
                **cancelled.model_dump(),
                "started_at": None,
                "completed_at": NOW - timedelta(minutes=1),
            }
        )
    with pytest.raises(ValidationError, match="completed_at"):
        KnowledgeBaseChangeJob.model_validate(
            {
                **job.model_dump(),
                "status": "failed",
                "attempt_count": 1,
                "completed_at": NOW - timedelta(minutes=1),
                "updated_at": NOW,
                "error": {
                    "code": "BUILD_FAILED",
                    "message_key": "knowledge_base.build_failed",
                },
            }
        )

    add_job = KnowledgeBaseChangeJob(
        change_job_id="change-job-add",
        kb_id="kb-1",
        idempotency_key="add:kb-1:doc-2",
        status="queued",
        change=AddDocumentChange(
            document_id="doc-2",
            revision_id="rev-2",
            content_hash=HASH_A,
            display_name="doc-2.pdf",
        ),
        attempt_count=0,
        max_attempts=3,
        created_at=NOW,
        updated_at=NOW,
    )
    assert add_job.base_content_version_id is None


def test_authorized_catalog_snapshot_is_sorted_bounded_and_rejects_legacy_mix() -> None:
    refs = (_snapshot_ref("kb-1"), _snapshot_ref("kb-2"))
    snapshot = AuthorizedKnowledgeBaseCatalogSnapshot(
        snapshot_id="kb-snapshot-1",
        request_id="req-1",
        trace_id="req-1",
        scope_grant_id="grant-1",
        scope_grant_hash=HASH_A,
        knowledge_bases=refs,
        captured_at=NOW,
        expires_at=NOW + timedelta(minutes=5),
    )

    assert snapshot.serialized_size_bytes <= MAX_AUTHORIZED_CATALOG_SNAPSHOT_BYTES
    assert (
        snapshot.snapshot_hash
        == AuthorizedKnowledgeBaseCatalogSnapshot.model_validate(
            snapshot.model_dump(mode="json")
        ).snapshot_hash
    )
    with pytest.raises(ValidationError, match="sorted"):
        AuthorizedKnowledgeBaseCatalogSnapshot.model_validate(
            {**snapshot.model_dump(), "knowledge_bases": tuple(reversed(refs))}
        )
    with pytest.raises(ValidationError, match="release_v1"):
        KnowledgeBaseSnapshotRef.model_validate(
            {**_snapshot_ref().model_dump(), "migration_state": "legacy"}
        )


def test_authorized_catalog_snapshot_enforces_the_512_kib_hard_limit() -> None:
    long_suffix = "x" * 220
    kb_suffix = "k" * 40
    refs = tuple(
        KnowledgeBaseSnapshotRef(
            kb_id=f"kb-{index:04d}-{kb_suffix}",
            release_id=f"r-{index:04d}-{long_suffix}",
            release_number=1,
            content_version_id=f"c-{index:04d}-{long_suffix}",
            document_index_version_id=f"d-{index:04d}-{long_suffix}",
            table_fact_index_version_id=f"t-{index:04d}-{long_suffix}",
            profile_version_id=f"p-{index:04d}-{long_suffix}",
            profile_index_version_id=f"i-{index:04d}-{long_suffix}",
            release_manifest_hash=HASH_A,
            captured_row_version=1,
        )
        for index in range(1_000)
    )

    with pytest.raises(ValidationError, match="512 KiB"):
        AuthorizedKnowledgeBaseCatalogSnapshot(
            snapshot_id="oversize-snapshot",
            request_id="req-1",
            trace_id="req-1",
            scope_grant_id="grant-1",
            scope_grant_hash=HASH_A,
            knowledge_bases=refs,
            captured_at=NOW,
            expires_at=NOW + timedelta(minutes=5),
        )


def test_contracts_never_expose_physical_collections_connections_or_sql() -> None:
    models = (
        KnowledgeBaseDocument,
        DocumentRevision,
        ContentVersionManifestItem,
        KnowledgeBaseContentVersion,
        KnowledgeBaseDocumentIndexVersion,
        KnowledgeBaseTableFactIndexVersion,
        KnowledgeBaseProfileDraft,
        KnowledgeBaseProfileVersion,
        KnowledgeBaseProfileIndexVersion,
        ProfileIndexMember,
        KnowledgeBaseRelease,
        KnowledgeBaseActivationEvent,
        AddDocumentChange,
        ReplaceDocumentChange,
        RenameDocumentChange,
        DeleteDocumentChange,
        KnowledgeBaseChangeJob,
        KnowledgeBaseSnapshotRef,
        AuthorizedKnowledgeBaseCatalogSnapshot,
    )
    forbidden = {
        "backend_ref",
        "collection",
        "collection_name",
        "database_url",
        "connection",
        "sql",
    }

    for model in models:
        assert forbidden.isdisjoint(model.model_fields)


def test_store_ports_require_explicit_kb_scope_and_do_not_expose_event_only_activation() -> None:
    assert tuple(signature(KnowledgeBaseVersionReader.get_document).parameters) == (
        "self",
        "kb_id",
        "document_id",
    )
    assert tuple(signature(KnowledgeBaseVersionWriter.add_release).parameters) == (
        "self",
        "kb_id",
        "release",
    )
    assert not hasattr(KnowledgeBaseVersionWriter, "add_activation_event")
    assert tuple(signature(KnowledgeBaseChangeJobStore.create).parameters) == (
        "self",
        "kb_id",
        "job",
    )
    assert tuple(signature(KnowledgeBaseChangeJobStore.get).parameters) == (
        "self",
        "kb_id",
        "change_job_id",
    )
    assert tuple(signature(KnowledgeBaseChangeJobStore.get_by_idempotency_key).parameters) == (
        "self",
        "kb_id",
        "idempotency_key",
    )
