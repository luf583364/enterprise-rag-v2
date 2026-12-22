from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.exc import OperationalError

from app.application.knowledge_base.knowledge_base_change_service import KnowledgeBaseChangeService
from app.domain.ingestion.models import IngestionJob
from app.domain.knowledge_base.change_jobs import ReplaceDocumentChange
from app.domain.knowledge_base.errors import (
    KnowledgeBaseBaselineRequiredError,
    KnowledgeBaseChangeConflict,
    KnowledgeBaseChangeError,
    KnowledgeBaseChangeIdempotencyConflict,
    KnowledgeBaseDuplicateContentError,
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
from app.domain.observability.models import AuditRecord
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_knowledge_base_change_store import (
    SqliteKnowledgeBaseChangeStore,
)
from app.infrastructure.persistence.sqlite_knowledge_base_version_store import (
    SqliteKnowledgeBaseVersionStore,
)
from app.infrastructure.persistence.sqlite_registry import (
    SqliteIngestionJobStore,
    SqliteKnowledgeRegistry,
)
from app.infrastructure.persistence.tables import (
    DocumentRevisionRow,
    KnowledgeBaseChangeJobRow,
    KnowledgeBaseContentVersionRow,
    KnowledgeBaseDocumentRow,
    KnowledgeBaseRow,
    OutboxRow,
)
from app.tests.test_sqlite_knowledge_base_version_store import _add_profile_index_fixture
from app.infrastructure.storage.file_store import FileStore


NOW = datetime(2026, 8, 16, 1, 0, tzinfo=timezone.utc)
RETAIN_UNTIL = NOW + timedelta(days=360)
RETRYABLE_REVISION_BLOB_CODES = (
    "REVISION_BLOB_DIRECTORY_CREATE_FAILED",
    "REVISION_BLOB_TEMP_CREATE_FAILED",
    "REVISION_BLOB_TEMP_WRITE_FAILED",
    "REVISION_BLOB_TEMP_CLEANUP_FAILED",
    "REVISION_BLOB_PUBLISH_FAILED",
    "REVISION_BLOB_READ_FAILED",
    "REVISION_BLOB_PATH_RESOLUTION_FAILED",
    "REVISION_BLOB_PATH_INSPECTION_FAILED",
    "REVISION_BLOB_ROOT_RESOLUTION_FAILED",
)
NONRETRYABLE_REVISION_BLOB_CODES = (
    "REVISION_BLOB_BYTES_REQUIRED",
    "REVISION_BLOB_CHANGED_DURING_READ",
    "REVISION_BLOB_CONTENT_CONFLICT",
    "REVISION_BLOB_CONTENT_HASH_MISMATCH",
    "REVISION_BLOB_EXPECTED_HASH_MISMATCH",
    "REVISION_BLOB_EXTERNAL_LINK_CONFLICT",
    "REVISION_BLOB_INVALID_HASH",
    "REVISION_BLOB_INVALID_KB_SCOPE",
    "REVISION_BLOB_INVALID_STORAGE_REF",
    "REVISION_BLOB_LINKED_PATH_FORBIDDEN",
    "REVISION_BLOB_NOT_FOUND",
    "REVISION_BLOB_PATH_ESCAPE",
    "REVISION_BLOB_REFERENCE_HASH_MISMATCH",
    "REVISION_BLOB_TARGET_DISAPPEARED",
    "REVISION_BLOB_UNSAFE_FILE_IDENTITY",
)


def test_first_add_and_followup_add_create_linear_immutable_content_versions(
    tmp_path: Path,
) -> None:
    runtime = _runtime(tmp_path)

    first = runtime.service.add_document(
        "kb-1",
        idempotency_key="add-one",
        content=b"first document",
        display_name="one.txt",
        media_type="text/plain",
    )
    second = runtime.service.add_document(
        "kb-1",
        idempotency_key="add-two",
        content=b"second document",
        display_name="two.txt",
        media_type="text/plain",
    )

    assert first.status == second.status == "succeeded"
    assert first.base_content_version_id is None
    assert second.base_content_version_id is None
    first_version = runtime.versions.get_content_version(
        "kb-1", first.result_content_version_id or ""
    )
    second_version = runtime.versions.get_content_version(
        "kb-1", second.result_content_version_id or ""
    )
    assert first_version is not None and second_version is not None
    assert first_version.status == second_version.status == "ready"
    assert first_version.version == 1
    assert second_version.version == 2
    assert len(first_version.manifest) == 1
    assert len(second_version.manifest) == 2
    assert second_version.manifest == tuple(
        sorted(second_version.manifest, key=lambda item: item.document_id)
    )
    inherited = next(
        item for item in second_version.manifest if item.document_id == first.change.document_id
    )
    assert inherited == first_version.manifest[0]
    assert runtime.registry.get("kb-1").active_release_id is None  # type: ignore[union-attr]


def test_duplicate_content_hash_in_same_kb_is_rejected_before_any_new_write(
    tmp_path: Path,
) -> None:
    runtime = _runtime(tmp_path)
    first = _add(runtime, key="first", content=b"same document bytes")
    before = runtime.store.get_by_idempotency_key("kb-1", "duplicate")

    with pytest.raises(KnowledgeBaseDuplicateContentError):
        runtime.service.add_document(
            "kb-1",
            idempotency_key="duplicate",
            content=b"same document bytes",
            display_name="renamed-copy.txt",
            media_type="text/plain",
        )

    assert before is None
    assert runtime.store.get_by_idempotency_key("kb-1", "duplicate") is None
    head = runtime.store.inspect_head("kb-1")
    assert head.content_version is not None
    assert head.content_version.content_version_id == first.result_content_version_id
    assert len(head.content_version.manifest) == 1


def test_replace_preserves_document_identity_and_prior_version(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    added = _add(runtime, key="add")
    before = runtime.versions.get_content_version("kb-1", added.result_content_version_id or "")
    assert before is not None

    replaced = runtime.service.replace_document(
        "kb-1",
        added.change.document_id,
        idempotency_key="replace",
        content=b"replacement bytes",
        media_type="text/markdown",
    )

    after = runtime.versions.get_content_version("kb-1", replaced.result_content_version_id or "")
    assert after is not None
    assert replaced.status == "succeeded"
    assert replaced.change.document_id == added.change.document_id
    assert replaced.change.revision_id != added.change.revision_id
    assert replaced.change.base_revision_id == added.change.revision_id
    assert after.manifest[0].revision_number == 2
    assert after.manifest[0].display_name == before.manifest[0].display_name
    assert runtime.versions.get_content_version("kb-1", before.content_version_id) == before
    old_revision = runtime.versions.get_revision("kb-1", added.change.revision_id)
    new_revision = runtime.versions.get_revision("kb-1", replaced.change.revision_id)
    assert old_revision is not None and new_revision is not None
    assert (
        runtime.blobs.read_revision_blob(
            "kb-1",
            old_revision.storage_ref,
            expected_content_hash=old_revision.content_hash,
        )
        == b"initial bytes"
    )
    assert (
        runtime.blobs.read_revision_blob(
            "kb-1",
            new_revision.storage_ref,
            expected_content_hash=new_revision.content_hash,
        )
        == b"replacement bytes"
    )


def test_rename_creates_content_version_without_creating_revision(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    added = _add(runtime, key="add")
    revision_count = _count(runtime, DocumentRevisionRow)

    renamed = runtime.service.rename_document(
        "kb-1",
        added.change.document_id,
        idempotency_key="rename",
        display_name="renamed.txt",
    )

    version = runtime.versions.get_content_version("kb-1", renamed.result_content_version_id or "")
    assert version is not None
    assert version.manifest[0].display_name == "renamed.txt"
    assert version.manifest[0].revision_id == added.change.revision_id
    assert _count(runtime, DocumentRevisionRow) == revision_count


def test_set_document_enabled_creates_reversible_content_versions(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    added = _add(runtime, key="add")
    revision_count = _count(runtime, DocumentRevisionRow)

    disabled = runtime.service.set_document_enabled(
        "kb-1",
        added.change.document_id,
        idempotency_key="disable",
        enabled=False,
    )

    disabled_version = runtime.versions.get_content_version(
        "kb-1", disabled.result_content_version_id or ""
    )
    assert disabled.status == "succeeded", disabled
    assert disabled.change.change_type == "set_document_enabled"
    assert disabled.change.enabled is False
    assert disabled_version is not None
    assert disabled_version.manifest[0].enabled is False
    assert disabled_version.manifest[0].revision_id == added.change.revision_id
    assert _count(runtime, DocumentRevisionRow) == revision_count

    replay = runtime.service.set_document_enabled(
        "kb-1",
        added.change.document_id,
        idempotency_key="disable",
        enabled=False,
    )
    assert replay == disabled
    with pytest.raises(KnowledgeBaseChangeIdempotencyConflict):
        runtime.service.set_document_enabled(
            "kb-1",
            added.change.document_id,
            idempotency_key="disable",
            enabled=True,
        )

    enabled = runtime.service.set_document_enabled(
        "kb-1",
        added.change.document_id,
        idempotency_key="enable",
        enabled=True,
    )
    enabled_version = runtime.versions.get_content_version(
        "kb-1", enabled.result_content_version_id or ""
    )
    assert enabled_version is not None
    assert enabled_version.manifest[0].enabled is True
    assert enabled_version.manifest[0].revision_id == added.change.revision_id


def test_archive_restore_and_permanent_delete_are_scoped_and_retryable(tmp_path: Path) -> None:
    from unittest.mock import patch

    from app.infrastructure.persistence.sqlite_knowledge_base_purge import (
        PurgeBlocked,
        SqliteKnowledgeBasePurge,
    )
    from app.infrastructure.persistence.tables import KnowledgeBaseFilePurgeRow, VectorRecordRow

    rt = _runtime(tmp_path)
    first = _add(rt, key="one", content=b"one").change.document_id
    second = _add(rt, key="two", content=b"two").change.document_id
    cleanup = SqliteKnowledgeBasePurge(rt.sessions, rt.blobs, None, None)
    rt.service.delete_document("kb-1", first, idempotency_key="archive")
    (archived,) = rt.service.list_deleted_files("kb-1", offset=0, limit=20)
    assert archived.document_id == first
    restored = rt.service.restore_document(
        "kb-1",
        first,
        source_content_version_id=archived.source_content_version_id,
        idempotency_key="restore",
    )
    assert restored.status == "succeeded"
    assert rt.store.get_deleted_file("kb-1", first) is None
    rt.service.delete_document("kb-1", first, idempotency_key="again")
    latest = rt.store.get_deleted_file("kb-1", first)
    assert latest and latest.source_content_version_id != archived.source_content_version_id
    with pytest.raises(PurgeBlocked):
        cleanup.purge_file(
            "kb-1", first, archived.source_content_version_id, latest.display_name, "admin"
        )
    args = ("kb-1", first, latest.source_content_version_id, latest.display_name, "admin")
    original = rt.blobs.save_revision_blob("kb-1", b"one").path
    sibling = rt.blobs.save_revision_blob("kb-1", b"two").path
    with rt.sessions() as session:
        for doc in (first, second):
            session.add(
                VectorRecordRow(
                    collection="test", kb_id="kb-1", record_id=doc, file_id=doc, text=doc
                )
            )
        session.commit()
    with patch(
        "app.infrastructure.persistence.sqlite_knowledge_base_purge.datetime", wraps=datetime
    ) as clock:
        clock.now.return_value = NOW + timedelta(days=1)
        with pytest.raises(PurgeBlocked, match="保留"):
            cleanup.purge_file(*args)
        assert original.read_bytes() == b"one" and rt.store.get_deleted_file("kb-1", first)
        clock.now.return_value = NOW + timedelta(days=370)
        with patch.object(Path, "unlink", side_effect=OSError("busy")), pytest.raises(OSError):
            cleanup.purge_file(*args)
        assert rt.store.get_deleted_file("kb-1", first) is None
        (pending,) = rt.store.list_deleted_files("kb-1", offset=0, limit=20)
        assert pending == latest.model_copy(update={"purging": True})
        cleanup.purge_file(*args)
    assert not original.exists() and sibling.read_bytes() == b"two"
    assert not rt.store.list_deleted_files("kb-1", offset=0, limit=20)
    with rt.sessions() as session:
        assert session.get(KnowledgeBaseFilePurgeRow, ("kb-1", first)).completed_at
        assert session.scalars(select(VectorRecordRow.file_id)).all() == [second]


def test_delete_tombstones_immediately_and_keeps_history_and_blob(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    first = _add(runtime, key="one", content=b"one")
    second = _add(runtime, key="two", content=b"two")
    first_revision = runtime.versions.get_revision("kb-1", first.change.revision_id)
    assert first_revision is not None

    deleted = runtime.service.delete_document(
        "kb-1", first.change.document_id, idempotency_key="delete-one"
    )

    document = runtime.versions.get_document("kb-1", first.change.document_id)
    version = runtime.versions.get_content_version("kb-1", deleted.result_content_version_id or "")
    assert document is not None and document.tombstoned_at == NOW
    assert version is not None
    assert [item.document_id for item in version.manifest] == [second.change.document_id]
    assert (
        runtime.blobs.read_revision_blob(
            "kb-1",
            first_revision.storage_ref,
            expected_content_hash=first_revision.content_hash,
        )
        == b"one"
    )
    assert (
        runtime.versions.get_content_version("kb-1", deleted.base_content_version_id or "")
        is not None
    )

    last = runtime.service.delete_document(
        "kb-1", second.change.document_id, idempotency_key="delete-two"
    )
    empty = runtime.versions.get_content_version("kb-1", last.result_content_version_id or "")
    assert empty is not None and empty.manifest == ()


def test_idempotent_replay_returns_same_job_and_conflicting_payload_is_rejected(
    tmp_path: Path,
) -> None:
    runtime = _runtime(tmp_path)
    first = _add(runtime, key="same-key", content=b"same")
    counts = _release_counts(runtime)

    replay = _add(runtime, key="same-key", content=b"same")

    assert replay == first
    assert _release_counts(runtime) == counts
    with pytest.raises(KnowledgeBaseChangeIdempotencyConflict):
        _add(runtime, key="same-key", content=b"different")
    assert _release_counts(runtime) == counts


def test_idempotency_binding_survives_outbox_retention_cleanup(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    first = _add(runtime, key="retained-binding", content=b"same")
    counts = _release_counts(runtime)
    with runtime.sessions.begin() as session:
        session.execute(delete(OutboxRow))

    assert _add(runtime, key="retained-binding", content=b"same") == first
    assert _release_counts(runtime) == counts
    with pytest.raises(KnowledgeBaseChangeIdempotencyConflict):
        _add(runtime, key="retained-binding", content=b"different")
    assert _release_counts(runtime) == counts


def test_idempotency_fingerprint_binds_media_type_even_before_first_success(
    tmp_path: Path,
) -> None:
    runtime = _runtime(
        tmp_path,
        store_type=_FailOnceChangeStore,
        blobs=_MemoryRevisionBlobStore(),
    )
    running = _add(runtime, key="media-bound", content=b"same bytes")
    assert running.status == "running"

    with pytest.raises(KnowledgeBaseChangeIdempotencyConflict):
        runtime.service.add_document(
            "kb-1",
            idempotency_key="media-bound",
            content=b"same bytes",
            display_name="source.txt",
            media_type="text/markdown",
        )

    unchanged = runtime.store.get_by_idempotency_key("kb-1", "media-bound")
    assert unchanged == running
    assert unchanged is not None and unchanged.attempt_count == 1


@pytest.mark.parametrize("blocked_state", ["emergency", "deleted"])
def test_terminal_idempotent_replay_precedes_current_kb_admission_state(
    tmp_path: Path,
    blocked_state: str,
) -> None:
    runtime = _runtime(tmp_path / blocked_state, blobs=_MemoryRevisionBlobStore())
    first = _add(runtime, key="terminal-replay", content=b"stable terminal result")
    assert first.status == "succeeded"
    counts = _release_counts(runtime)
    with runtime.sessions.begin() as session:
        kb = session.get(KnowledgeBaseRow, "kb-1")
        assert kb is not None
        if blocked_state == "emergency":
            kb.emergency_disabled = True
        else:
            kb.status = "deleted"

    assert _add(runtime, key="terminal-replay", content=b"stable terminal result") == first
    with pytest.raises(KnowledgeBaseChangeIdempotencyConflict):
        _add(runtime, key="terminal-replay", content=b"different payload")
    assert _release_counts(runtime) == counts


def test_emergency_disabled_kb_rejects_change_before_any_write(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    kb = runtime.registry.get("kb-1")
    assert kb is not None
    with runtime.sessions.begin() as session:
        row = session.get(KnowledgeBaseRow, "kb-1")
        row.emergency_disabled = True

    with pytest.raises(KnowledgeBaseChangeError, match="EMERGENCY_DISABLED"):
        _add(runtime, key="blocked-emergency")

    assert _release_counts(runtime) == (0, 0, 0, 0)
    assert not (tmp_path / "raw").exists()


def test_commit_rechecks_emergency_state_after_preflight_without_lineage_writes(
    tmp_path: Path,
) -> None:
    runtime = _runtime(
        tmp_path,
        store_type=_EmergencyBeforeCommitChangeStore,
        blobs=_MemoryRevisionBlobStore(),
    )

    job = _add(runtime, key="emergency-race", content=b"must not reach lineage")

    assert job.status == "failed"
    assert job.error is not None
    assert job.error.code == "KNOWLEDGE_BASE_EMERGENCY_DISABLED"
    assert job.error.retryable is False
    assert _release_counts(runtime) == (1, 0, 0, 0)
    assert _attempt_audits(runtime)[0]["reason"] == ("KNOWLEDGE_BASE_EMERGENCY_DISABLED")
    assert "must not reach lineage" not in str(_release_audits(runtime))


def test_document_admission_state_distinguishes_all_fail_closed_inputs(
    tmp_path: Path,
) -> None:
    runtime = _runtime(tmp_path)

    missing_kb = runtime.store.inspect_document_admission_state("missing-kb", "missing-doc")
    assert missing_kb.kb_status is None
    assert missing_kb.migration_state is None
    assert missing_kb.kb_emergency_disabled is False
    assert missing_kb.document_status == "missing"
    assert missing_kb.document_emergency_disabled is False

    legacy_missing = runtime.store.inspect_document_admission_state("kb-1", "missing-doc")
    assert legacy_missing.kb_status == "active"
    assert legacy_missing.migration_state == "legacy"
    assert legacy_missing.kb_emergency_disabled is False
    assert legacy_missing.document_status == "missing"
    assert legacy_missing.document_emergency_disabled is False

    added = _add(runtime, key="admission-document")
    with runtime.sessions.begin() as session:
        document = session.get(
            KnowledgeBaseDocumentRow,
            ("kb-1", added.change.document_id),
        )
        assert document is not None
        document.tombstoned_at = NOW.isoformat()
        document.emergency_disabled = True
        kb = session.get(KnowledgeBaseRow, "kb-1")
        assert kb is not None
        kb.status = "deleted"
        kb.emergency_disabled = True

    disabled = runtime.store.inspect_document_admission_state("kb-1", added.change.document_id)
    assert disabled.kb_status == "deleted"
    assert disabled.migration_state == "legacy"
    assert disabled.kb_emergency_disabled is True
    assert disabled.document_status == "tombstoned"
    assert disabled.document_emergency_disabled is True

    _activate_release_v1(runtime, "kb-release")

    release_missing = runtime.store.inspect_document_admission_state("kb-release", "missing-doc")
    assert release_missing.kb_status == "active"
    assert release_missing.migration_state == "release_v1"
    assert release_missing.document_status == "missing"


def test_nonempty_legacy_without_baseline_fails_before_blob_job_or_version(
    tmp_path: Path,
) -> None:
    runtime = _runtime(tmp_path)
    SqliteIngestionJobStore(runtime.sessions)["legacy-job"] = IngestionJob(
        job_id="legacy-job",
        kb_id="kb-1",
        file_id="legacy-file",
        file_name="legacy.txt",
        content_type="text/plain",
        content_hash="a" * 64,
    )

    with pytest.raises(KnowledgeBaseBaselineRequiredError):
        _add(runtime, key="blocked", content=b"must not persist")

    assert _release_counts(runtime) == (0, 0, 0, 0)
    assert not (tmp_path / "raw").exists()


def test_create_bound_rechecks_legacy_baseline_race_before_job_or_outbox(
    tmp_path: Path,
) -> None:
    runtime = _runtime(tmp_path, store_type=_LegacyBeforeCreateBoundChangeStore)

    with pytest.raises(KnowledgeBaseBaselineRequiredError):
        _add(runtime, key="legacy-race", content=b"must not publish")

    assert _release_counts(runtime) == (0, 0, 0, 0)
    assert _release_audits(runtime) == []
    assert not (tmp_path / "raw").exists()


def test_retryable_attempt_stays_running_then_retries_and_succeeds(tmp_path: Path) -> None:
    runtime = _runtime(
        tmp_path,
        store_type=_FailOnceChangeStore,
        blobs=_MemoryRevisionBlobStore(),
    )

    first = _add(runtime, key="retry", content=b"retry bytes")

    assert first.status == "running"
    assert first.attempt_count == 1
    assert first.error is None and first.completed_at is None
    assert _count(runtime, KnowledgeBaseDocumentRow) == 0
    assert _count(runtime, DocumentRevisionRow) == 0
    assert _count(runtime, KnowledgeBaseContentVersionRow) == 0
    audit = _attempt_audits(runtime)
    assert audit[0]["reason"] == "KNOWLEDGE_BASE_CHANGE_TEMPORARY_FAILURE"
    assert AuditRecord.model_validate(audit[0]).query_type == "release_op"
    assert "injected raw internal details" not in str(audit)
    assert "\\" not in str(audit)
    assert "secret" not in str(audit).lower()
    all_audits = _release_audits(runtime)
    assert {item["query_id"] for item in all_audits} == {
        "knowledge_base_change_request_bound",
        "knowledge_base_change_attempt",
    }
    assert all(AuditRecord.model_validate(item) for item in all_audits)
    assert "source.txt" not in str(all_audits)
    assert "text/plain" not in str(all_audits)
    assert "retry bytes" not in str(all_audits)

    retried = _add(runtime, key="retry", content=b"retry bytes")

    assert retried.status == "succeeded"
    assert retried.attempt_count == 2
    assert retried.error is None
    assert _count(runtime, KnowledgeBaseContentVersionRow) == 1


def test_sqlalchemy_operational_failure_is_retryable_sanitized_and_replayable(
    tmp_path: Path,
) -> None:
    runtime = _runtime(
        tmp_path,
        store_type=_FailOnceOperationalChangeStore,
        blobs=_MemoryRevisionBlobStore(),
    )

    first = _add(runtime, key="sqlalchemy-retry", content=b"retry after database lock")

    assert first.status == "running"
    assert first.attempt_count == 1
    assert first.error is None and first.completed_at is None
    assert _release_counts(runtime) == (1, 0, 0, 0)
    audits = _release_audits(runtime)
    assert _attempt_audits(runtime)[0]["reason"] == ("KNOWLEDGE_BASE_CHANGE_TEMPORARY_FAILURE")
    serialized = str(audits).lower()
    assert "update knowledge_base_documents" not in serialized
    assert "tenant\\secret.db" not in serialized
    assert "database is locked" not in serialized
    assert "super-secret" not in serialized

    retried = _add(runtime, key="sqlalchemy-retry", content=b"retry after database lock")

    assert retried.status == "succeeded"
    assert retried.attempt_count == 2
    assert retried.error is None
    assert _release_counts(runtime) == (1, 1, 1, 1)


@pytest.mark.parametrize("code", RETRYABLE_REVISION_BLOB_CODES)
def test_typed_revision_blob_io_failures_are_retryable(tmp_path: Path, code: str) -> None:
    runtime = _runtime(tmp_path / code)
    runtime.service = KnowledgeBaseChangeService(
        runtime.store,
        _CodedBlobFailureStore(code),
        clock=lambda: NOW,
        id_factory=runtime.ids,
        retention_days=360,
    )

    job = _add(runtime, key="typed-io-failure", max_attempts=2)

    assert job.status == "running"
    assert job.attempt_count == 1
    assert job.error is None
    assert _attempt_audits(runtime)[0]["reason"] == ("KNOWLEDGE_BASE_CHANGE_TEMPORARY_FAILURE")


@pytest.mark.parametrize("code", NONRETRYABLE_REVISION_BLOB_CODES)
def test_typed_revision_blob_integrity_failures_are_not_retryable(
    tmp_path: Path, code: str
) -> None:
    runtime = _runtime(tmp_path / code)
    runtime.service = KnowledgeBaseChangeService(
        runtime.store,
        _CodedBlobFailureStore(code),
        clock=lambda: NOW,
        id_factory=runtime.ids,
        retention_days=360,
    )

    job = _add(runtime, key="typed-integrity-failure", max_attempts=2)

    assert job.status == "failed"
    assert job.attempt_count == 1
    assert job.error is not None and job.error.retryable is False
    assert "raw secret path" not in str(job.model_dump())


@pytest.mark.parametrize("mismatched_field", ["content_hash", "byte_size"])
def test_revision_blob_metadata_mismatch_is_sanitized_without_lineage_writes(
    tmp_path: Path,
    mismatched_field: str,
) -> None:
    runtime = _runtime(
        tmp_path / mismatched_field,
        blobs=_MismatchedRevisionBlobStore(mismatched_field),
    )

    job = _add(runtime, key=f"mismatched-{mismatched_field}", content=b"customer secret")

    assert job.status == "failed"
    assert job.error is not None
    assert job.error.code == "KNOWLEDGE_BASE_CHANGE_FAILED"
    assert job.error.retryable is False
    assert _release_counts(runtime) == (1, 0, 0, 0)
    audits = _release_audits(runtime)
    assert _attempt_audits(runtime)[0]["reason"] == "KNOWLEDGE_BASE_CHANGE_FAILED"
    serialized = f"{job.model_dump(mode='json')} {audits}".lower()
    assert "customer secret" not in serialized
    assert "tenant\\secret.bin" not in serialized
    assert "source.txt" not in str(audits).lower()


def test_retry_exhaustion_and_nonretryable_failure_are_terminal_and_sanitized(
    tmp_path: Path,
) -> None:
    retry_runtime = _runtime(
        tmp_path / "retry",
        store_type=_AlwaysRetryableChangeStore,
        blobs=_MemoryRevisionBlobStore(),
    )

    running = _add(retry_runtime, key="retry", max_attempts=2)
    failed = _add(retry_runtime, key="retry", max_attempts=2)

    assert running.status == "running"
    assert failed.status == "failed"
    assert failed.attempt_count == failed.max_attempts == 2
    assert failed.error is not None and failed.error.retryable is True
    assert failed.error.message_key == "knowledge_base.change.temporary_failure"
    assert "injected raw internal details" not in str(failed.model_dump())
    assert _add(retry_runtime, key="retry", max_attempts=2) == failed

    permanent_runtime = _runtime(
        tmp_path / "permanent",
        store_type=_PermanentFailureChangeStore,
        blobs=_MemoryRevisionBlobStore(),
    )
    permanent = _add(permanent_runtime, key="permanent")
    assert permanent.status == "failed"
    assert permanent.attempt_count == 1
    assert permanent.error is not None and permanent.error.retryable is False
    assert "injected raw internal details" not in str(permanent.model_dump())


def test_same_kb_changes_serialize_and_cross_kb_idempotency_is_scoped(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)

    with ThreadPoolExecutor(max_workers=2) as executor:
        jobs = list(
            executor.map(
                lambda value: runtime.service.add_document(
                    "kb-1",
                    idempotency_key=f"same-kb-{value}",
                    content=f"payload-{value}".encode(),
                    display_name=f"{value}.txt",
                    media_type="text/plain",
                ),
                (1, 2),
            )
        )

    assert {job.status for job in jobs} == {"succeeded"}
    head = runtime.store.inspect_head("kb-1")
    assert head.content_version is not None
    assert head.content_version.version == 2
    assert len(head.content_version.manifest) == 2

    runtime.registry.create("kb-2", "Two")
    other = runtime.service.add_document(
        "kb-2",
        idempotency_key="same-kb-1",
        content=b"other",
        display_name="other.txt",
        media_type="text/plain",
    )
    assert other.status == "succeeded"
    assert runtime.store.get_by_idempotency_key("kb-1", "same-kb-1") != other
    assert runtime.store.get_by_idempotency_key("kb-2", "same-kb-1") == other


def test_candidate_change_does_not_move_active_release_pointer_or_row_version(
    tmp_path: Path,
) -> None:
    runtime = _runtime(tmp_path, blobs=_MemoryRevisionBlobStore())
    _activate_release_v1(runtime, "kb-release")
    with runtime.sessions() as session:
        before = session.get(KnowledgeBaseRow, "kb-release")
        assert before is not None
        active_release_id = before.active_release_id
        row_version = before.row_version

    candidate = runtime.service.add_document(
        "kb-release",
        idempotency_key="candidate-only",
        content=b"candidate content",
        display_name="candidate.txt",
        media_type="text/plain",
    )

    assert candidate.status == "succeeded"
    with runtime.sessions() as session:
        after = session.get(KnowledgeBaseRow, "kb-release")
        assert after is not None
        assert after.active_release_id == active_release_id == "release-1"
        assert after.row_version == row_version


@pytest.mark.parametrize("change_type", ["replace", "rename", "delete"])
def test_create_bound_old_base_is_not_implicitly_rebased(
    tmp_path: Path,
    change_type: str,
) -> None:
    runtime = _runtime(
        tmp_path / change_type,
        store_type=_ReturnOldBaseFromCreateStore,
        blobs=_MemoryRevisionBlobStore(),
    )
    added = _add(runtime, key="baseline")
    old_base_id = added.result_content_version_id
    assert old_base_id is not None
    advanced = runtime.service.rename_document(
        "kb-1",
        added.change.document_id,
        idempotency_key="advance-head",
        display_name="current-head.txt",
    )
    current_head_id = advanced.result_content_version_id
    assert current_head_id is not None and current_head_id != old_base_id
    counts_before = _release_counts(runtime)
    runtime.store.force_old_base(
        old_base_id,
        old_revision_id=added.change.revision_id,
    )

    if change_type == "replace":
        stale = runtime.service.replace_document(
            "kb-1",
            added.change.document_id,
            idempotency_key="stale-replace",
            content=b"stale replacement",
            media_type="text/plain",
        )
    elif change_type == "rename":
        stale = runtime.service.rename_document(
            "kb-1",
            added.change.document_id,
            idempotency_key="stale-rename",
            display_name="stale-name.txt",
        )
    else:
        stale = runtime.service.delete_document(
            "kb-1",
            added.change.document_id,
            idempotency_key="stale-delete",
        )

    assert stale.base_content_version_id == old_base_id
    assert stale.status == "failed"
    assert stale.error is not None
    assert stale.error.code == "KNOWLEDGE_BASE_CONTENT_VERSION_CONFLICT"
    counts_after = _release_counts(runtime)
    assert counts_after[0] == counts_before[0] + 1
    assert counts_after[1:] == counts_before[1:]
    head = runtime.store.inspect_head("kb-1")
    assert head.content_version is not None
    assert head.content_version.content_version_id == current_head_id
    document = runtime.versions.get_document("kb-1", added.change.document_id)
    assert document is not None and document.tombstoned_at is None


@pytest.mark.parametrize("nested_binding", ["document", "revision", "content_version"])
def test_commit_success_rejects_cross_kb_nested_bindings_without_lineage_writes(
    tmp_path: Path,
    nested_binding: str,
) -> None:
    runtime = _runtime(
        tmp_path / nested_binding,
        store_type=_CaptureFirstCommitChangeStore,
        blobs=_MemoryRevisionBlobStore(),
    )
    runtime.registry.create("kb-2", "Two")
    running = _add(runtime, key="cross-kb-envelope", content=b"scoped bytes")
    assert running.status == "running"
    commit = runtime.store.captured_commit
    assert commit is not None

    nested = getattr(commit, nested_binding)
    assert nested is not None
    tampered = replace(
        commit,
        **{nested_binding: nested.model_copy(update={"kb_id": "kb-2"})},
    )

    with pytest.raises(KnowledgeBaseChangeConflict):
        runtime.store.commit_success(tampered)

    persisted = runtime.store.get("kb-1", running.change_job_id)
    assert persisted is not None and persisted.status == "running"
    with runtime.sessions() as session:
        for kb_id in ("kb-1", "kb-2"):
            assert (
                session.scalar(
                    select(func.count())
                    .select_from(KnowledgeBaseDocumentRow)
                    .where(KnowledgeBaseDocumentRow.kb_id == kb_id)
                )
                == 0
            )
            assert (
                session.scalar(
                    select(func.count())
                    .select_from(DocumentRevisionRow)
                    .where(DocumentRevisionRow.kb_id == kb_id)
                )
                == 0
            )
            assert (
                session.scalar(
                    select(func.count())
                    .select_from(KnowledgeBaseContentVersionRow)
                    .where(KnowledgeBaseContentVersionRow.kb_id == kb_id)
                )
                == 0
            )


class _Runtime:
    def __init__(
        self,
        tmp_path: Path,
        store_type=SqliteKnowledgeBaseChangeStore,
        *,
        blobs: object | None = None,
    ) -> None:
        tmp_path.mkdir(parents=True, exist_ok=True)
        engine = make_engine(f"sqlite:///{(tmp_path / 'state.db').as_posix()}")
        init_db(engine)
        self.sessions = make_session_factory(engine)
        self.registry = SqliteKnowledgeRegistry(self.sessions)
        self.registry.create("kb-1", "One")
        self.blobs = blobs if blobs is not None else FileStore(tmp_path / "raw")
        self.store = store_type(self.sessions)
        self.versions = SqliteKnowledgeBaseVersionStore(self.sessions)
        self.ids = _Ids()
        self.service = KnowledgeBaseChangeService(
            self.store,
            self.blobs,
            clock=lambda: NOW,
            id_factory=self.ids,
            retention_days=360,
        )


def _runtime(
    tmp_path: Path,
    store_type=SqliteKnowledgeBaseChangeStore,
    *,
    blobs: object | None = None,
) -> _Runtime:
    return _Runtime(tmp_path, store_type, blobs=blobs)


def _add(
    runtime: _Runtime,
    *,
    key: str,
    content: bytes = b"initial bytes",
    max_attempts: int = 3,
):
    return runtime.service.add_document(
        "kb-1",
        idempotency_key=key,
        content=content,
        display_name="source.txt",
        media_type="text/plain",
        max_attempts=max_attempts,
    )


def _activate_release_v1(runtime: _Runtime, kb_id: str) -> None:
    runtime.registry.create(kb_id, "Release")
    added = runtime.service.add_document(
        kb_id,
        idempotency_key="release-baseline",
        content=b"release baseline",
        display_name="baseline.txt",
        media_type="text/plain",
    )
    content = runtime.versions.get_content_version(kb_id, added.result_content_version_id or "")
    assert content is not None
    document_index = KnowledgeBaseDocumentIndexVersion(
        document_index_version_id="release-document-index",
        kb_id=kb_id,
        content_version_id=content.content_version_id,
        version=1,
        status="ready",
        content_manifest_hash=content.manifest_hash,
        artifact_hash="2" * 64,
        embedding_fingerprint="embedding-v1",
        chunk_count=1,
        created_at=NOW,
        ready_at=NOW,
        retain_until=RETAIN_UNTIL,
    )
    table_index = KnowledgeBaseTableFactIndexVersion(
        table_fact_index_version_id="release-table-index",
        kb_id=kb_id,
        content_version_id=content.content_version_id,
        version=1,
        status="ready",
        content_manifest_hash=content.manifest_hash,
        artifact_hash="3" * 64,
        fact_count=0,
        created_at=NOW,
        ready_at=NOW,
        retain_until=RETAIN_UNTIL,
    )
    profile = KnowledgeBaseProfileVersion(
        profile_version_id="release-profile",
        kb_id=kb_id,
        version=1,
        name="Release",
        description="Release admission fixture",
        approved_by="owner",
        approved_at=NOW,
        retain_until=RETAIN_UNTIL,
    )
    profile_index = KnowledgeBaseProfileIndexVersion(
        profile_index_version_id="release-profile-index",
        version=1,
        status="ready",
        members=(ProfileIndexMember(kb_id=kb_id, profile_version_id=profile.profile_version_id),),
        artifact_hash="4" * 64,
        embedding_fingerprint="embedding-v1",
        created_at=NOW,
        ready_at=NOW,
        retain_until=RETAIN_UNTIL,
    )
    release = KnowledgeBaseRelease(
        release_id="release-1",
        kb_id=kb_id,
        release_number=1,
        status="ready",
        content_version_id=content.content_version_id,
        document_index_version_id=document_index.document_index_version_id,
        table_fact_index_version_id=table_index.table_fact_index_version_id,
        profile_version_id=profile.profile_version_id,
        profile_index_version_id=profile_index.profile_index_version_id,
        created_at=NOW,
        ready_at=NOW,
        retain_until=RETAIN_UNTIL,
    )
    runtime.versions.add_document_index_version(kb_id, document_index)
    runtime.versions.add_table_fact_index_version(kb_id, table_index)
    runtime.versions.add_profile_version(kb_id, profile)
    _add_profile_index_fixture(runtime.versions, profile_index)
    runtime.versions.add_release(kb_id, release)
    with runtime.sessions.begin() as session:
        kb = session.get(KnowledgeBaseRow, kb_id)
        assert kb is not None
        kb.active_release_id = release.release_id
        kb.migration_state = "release_v1"


def _count(runtime: _Runtime, row_type: object) -> int:
    with runtime.sessions() as session:
        return int(session.scalar(select(func.count()).select_from(row_type)) or 0)


def _release_counts(runtime: _Runtime) -> tuple[int, int, int, int]:
    return (
        _count(runtime, KnowledgeBaseChangeJobRow),
        _count(runtime, KnowledgeBaseDocumentRow),
        _count(runtime, DocumentRevisionRow),
        _count(runtime, KnowledgeBaseContentVersionRow),
    )


def _attempt_audits(runtime: _Runtime) -> list[dict[str, object]]:
    return [
        payload
        for payload in _release_audits(runtime)
        if payload.get("query_id") == "knowledge_base_change_attempt"
    ]


def _release_audits(runtime: _Runtime) -> list[dict[str, object]]:
    with runtime.sessions() as session:
        rows = session.scalars(
            select(OutboxRow).where(OutboxRow.kind == "release_op").order_by(OutboxRow.id)
        ).all()
    return [dict(row.payload_json) for row in rows]


class _Ids:
    def __init__(self) -> None:
        self._value = 0
        self._lock = Lock()

    def __call__(self) -> str:
        with self._lock:
            self._value += 1
            return f"generated-{self._value}"


class _FailOnceChangeStore(SqliteKnowledgeBaseChangeStore):
    def __init__(self, sessions) -> None:
        super().__init__(sessions)
        self._failed = False

    def _before_success_commit(self) -> None:
        if not self._failed:
            self._failed = True
            raise OSError("injected raw internal details")


class _FailOnceOperationalChangeStore(SqliteKnowledgeBaseChangeStore):
    def __init__(self, sessions) -> None:
        super().__init__(sessions)
        self._failed = False

    def _before_success_commit(self) -> None:
        if not self._failed:
            self._failed = True
            raise OperationalError(
                "UPDATE knowledge_base_documents SET value=:value",
                {"value": r"C:\tenant\secret.db", "password": "super-secret"},
                RuntimeError(r"database is locked at C:\tenant\secret.db"),
            )


class _EmergencyBeforeCommitChangeStore(SqliteKnowledgeBaseChangeStore):
    def __init__(self, sessions) -> None:
        super().__init__(sessions)
        self._test_sessions = sessions
        self._disabled = False

    def commit_success(self, change):
        if not self._disabled:
            self._disabled = True
            with self._test_sessions.begin() as session:
                kb = session.get(KnowledgeBaseRow, change.kb_id)
                assert kb is not None
                kb.emergency_disabled = True
        return super().commit_success(change)


class _LegacyBeforeCreateBoundChangeStore(SqliteKnowledgeBaseChangeStore):
    def __init__(self, sessions) -> None:
        super().__init__(sessions)
        self._test_sessions = sessions
        self._inserted = False

    def create_bound(self, kb_id, job, *, request_fingerprint):
        if not self._inserted:
            self._inserted = True
            SqliteIngestionJobStore(self._test_sessions)["legacy-race-job"] = IngestionJob(
                job_id="legacy-race-job",
                kb_id=kb_id,
                file_id="legacy-race-file",
                file_name="legacy-race.txt",
                content_type="text/plain",
                content_hash="a" * 64,
            )
        return super().create_bound(
            kb_id,
            job,
            request_fingerprint=request_fingerprint,
        )


class _ReturnOldBaseFromCreateStore(SqliteKnowledgeBaseChangeStore):
    def __init__(self, sessions) -> None:
        super().__init__(sessions)
        self._forced_base_id: str | None = None
        self._forced_revision_id: str | None = None

    def force_old_base(self, base_id: str, *, old_revision_id: str) -> None:
        self._forced_base_id = base_id
        self._forced_revision_id = old_revision_id

    def create_bound(self, kb_id, job, *, request_fingerprint):
        if self._forced_base_id is not None:
            change = job.change
            if isinstance(change, ReplaceDocumentChange):
                change = change.model_copy(update={"base_revision_id": self._forced_revision_id})
            job = job.model_copy(
                update={
                    "base_content_version_id": self._forced_base_id,
                    "change": change,
                }
            )
            self._forced_base_id = None
            self._forced_revision_id = None
        return super().create_bound(
            kb_id,
            job,
            request_fingerprint=request_fingerprint,
        )


class _CaptureFirstCommitChangeStore(SqliteKnowledgeBaseChangeStore):
    def __init__(self, sessions) -> None:
        super().__init__(sessions)
        self.captured_commit = None

    def commit_success(self, change):
        if self.captured_commit is None:
            self.captured_commit = change
            raise OSError("capture-only temporary failure")
        return super().commit_success(change)


class _AlwaysRetryableChangeStore(SqliteKnowledgeBaseChangeStore):
    def _before_success_commit(self) -> None:
        raise OSError("injected raw internal details")


class _PermanentFailureChangeStore(SqliteKnowledgeBaseChangeStore):
    def _before_success_commit(self) -> None:
        raise ValueError("injected raw internal details")


class _CodedBlobFailure(RuntimeError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__("raw secret path that must never be persisted")


class _CodedBlobFailureStore:
    def __init__(self, code: str) -> None:
        self._code = code

    def save_revision_blob(
        self,
        kb_id: str,
        data: bytes,
        *,
        expected_content_hash: str | None = None,
    ) -> None:
        raise _CodedBlobFailure(self._code)


class _MemoryRevisionBlobStore:
    def save_revision_blob(
        self,
        kb_id: str,
        data: bytes,
        *,
        expected_content_hash: str | None = None,
    ) -> object:
        content_hash = hashlib.sha256(data).hexdigest()
        assert expected_content_hash in {None, content_hash}
        return SimpleNamespace(
            storage_ref=f"sha256/{content_hash[:2]}/{content_hash}",
            content_hash=content_hash,
            byte_size=len(data),
        )


class _MismatchedRevisionBlobStore:
    def __init__(self, mismatched_field: str) -> None:
        self._mismatched_field = mismatched_field

    def save_revision_blob(
        self,
        kb_id: str,
        data: bytes,
        *,
        expected_content_hash: str | None = None,
    ) -> object:
        content_hash = hashlib.sha256(data).hexdigest()
        assert expected_content_hash == content_hash
        return SimpleNamespace(
            storage_ref=r"C:\tenant\secret.bin",
            content_hash=("0" * 64 if self._mismatched_field == "content_hash" else content_hash),
            byte_size=(len(data) + 1 if self._mismatched_field == "byte_size" else len(data)),
        )
