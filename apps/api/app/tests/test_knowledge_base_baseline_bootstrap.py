from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import event, func, select

from app.domain.knowledge_base.baseline import BaselineImportItemV1, BaselineImportPlanV1
from app.domain.knowledge_base.documents import (
    ContentVersionManifestItem,
    DocumentRevision,
    KnowledgeBaseContentVersion,
    KnowledgeBaseDocument,
)
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_registry import (
    SqliteIngestionJobStore,
    SqliteKnowledgeRegistry,
)
from app.infrastructure.persistence.tables import (
    DocumentRevisionRow,
    IndexVersionRow,
    IngestionJobRow,
    KnowledgeBaseActivationEventRow,
    KnowledgeBaseChangeJobRow,
    KnowledgeBaseContentManifestItemRow,
    KnowledgeBaseContentVersionRow,
    KnowledgeBaseDocumentRow,
    KnowledgeBaseProfileDraftRow,
    KnowledgeBaseProfileIndexMemberRow,
    KnowledgeBaseProfileIndexVersionRow,
    KnowledgeBaseProfileVersionRow,
    KnowledgeBaseReleaseRow,
    KnowledgeBaseRow,
    KnowledgeBaseTableFactIndexVersionRow,
    OutboxRow,
)
from app.infrastructure.storage.file_store import FileStore


NOW = datetime(2026, 8, 16, 12, tzinfo=UTC)
PAYLOAD_A = b"verified-a"
PAYLOAD_B = b"verified-b"


def _item(document_id: str, payload: bytes) -> BaselineImportItemV1:
    return BaselineImportItemV1(
        job_id=f"job-{document_id}",
        document_id=document_id,
        display_name=f"{document_id}.txt",
        media_type="text/plain",
        content_hash=hashlib.sha256(payload).hexdigest(),
        byte_size=len(payload),
        source_updated_at=NOW,
    )


def _plan(*, row_version: int = 0) -> BaselineImportPlanV1:
    return BaselineImportPlanV1(
        kb_id="kb-baseline",
        expected_kb_row_version=row_version,
        inspected_at=NOW,
        items=(_item("doc-a", PAYLOAD_A), _item("doc-b", PAYLOAD_B)),
    )


class _Source:
    def __init__(self) -> None:
        self.plan = _plan()
        self.payloads = {"doc-a": PAYLOAD_A, "doc-b": PAYLOAD_B}

    def inspect(self, kb_id, *, inspected_at):
        assert kb_id == self.plan.kb_id
        return self.plan.model_copy(update={"inspected_at": inspected_at})

    def read_document(self, kb_id, document_id):
        assert kb_id == self.plan.kb_id
        return self.payloads[document_id]


@dataclass(frozen=True)
class _Blob:
    storage_ref: str
    content_hash: str
    byte_size: int


class _Blobs:
    def __init__(self) -> None:
        self.saved = []

    def save_revision_blob(self, kb_id, data, *, expected_content_hash=None):
        digest = hashlib.sha256(data).hexdigest()
        self.saved.append((kb_id, digest))
        return _Blob(f"sha256/{digest[:2]}/{digest}", digest, len(data))


class _Store:
    def __init__(self) -> None:
        self.content = None
        self.documents = {}
        self.revisions = {}
        self.commits = []

    def get_document(self, kb_id, document_id):
        return self.documents.get((kb_id, document_id))

    def get_revision(self, kb_id, revision_id):
        return self.revisions.get((kb_id, revision_id))

    def get_content_version(self, kb_id, content_version_id):
        if self.content is None:
            return None
        if (kb_id, content_version_id) != (
            self.content.kb_id,
            self.content.content_version_id,
        ):
            return None
        return self.content

    def import_baseline_cas(self, plan, *, documents, revisions, content_version):
        self.commits.append((plan, documents, revisions, content_version))
        self.documents.update({(item.kb_id, item.document_id): item for item in documents})
        self.revisions.update({(item.kb_id, item.revision_id): item for item in revisions})
        self.content = content_version
        return content_version


def _service(source=None, blobs=None, store=None):
    from app.application.knowledge_base.knowledge_base_baseline_service import (
        KnowledgeBaseBaselineService,
    )

    return KnowledgeBaseBaselineService(
        source=source or _Source(),
        blobs=blobs or _Blobs(),
        store=store or _Store(),
        now=lambda: NOW,
    )


def test_validate_is_read_only_and_plan_hash_ignores_inspection_time() -> None:
    source = _Source()
    blobs = _Blobs()
    store = _Store()
    service = _service(source, blobs, store)

    first = service.inspect("kb-baseline")
    source.plan = source.plan.model_copy(update={"inspected_at": NOW.replace(hour=13)})
    second = service.inspect("kb-baseline")

    assert first.plan_hash == second.plan_hash
    assert blobs.saved == []
    assert store.commits == []


def test_apply_imports_revision_one_and_content_version_without_release_side_effects() -> None:
    source = _Source()
    blobs = _Blobs()
    store = _Store()
    service = _service(source, blobs, store)
    plan = service.inspect("kb-baseline")

    content = service.apply(plan, expected_plan_hash=plan.plan_hash)

    _stored_plan, documents, revisions, stored_content = store.commits[0]
    assert content == stored_content
    assert [item.document_id for item in documents] == ["doc-a", "doc-b"]
    assert [item.revision_number for item in revisions] == [1, 1]
    assert [item.content_hash for item in revisions] == [
        hashlib.sha256(PAYLOAD_A).hexdigest(),
        hashlib.sha256(PAYLOAD_B).hexdigest(),
    ]
    assert content.version == 1
    assert content.status == "ready"
    assert content.retain_until >= content.created_at
    assert len(blobs.saved) == 2

    replay = service.apply(plan, expected_plan_hash=plan.plan_hash)
    assert replay == content
    assert len(store.commits) == 1
    assert len(blobs.saved) == 2


def test_apply_replay_rejects_incomplete_same_plan_lineage() -> None:
    source = _Source()
    blobs = _Blobs()
    store = _Store()
    service = _service(source, blobs, store)
    plan = service.inspect("kb-baseline")
    service.apply(plan, expected_plan_hash=plan.plan_hash)
    store.revisions.pop((plan.kb_id, plan.items[-1].revision_id))

    with pytest.raises(ValueError, match="KNOWLEDGE_BASE_BASELINE_PLAN_CONFLICT"):
        service.apply(plan, expected_plan_hash=plan.plan_hash)

    assert len(store.commits) == 1
    assert len(blobs.saved) == 2


@pytest.mark.parametrize("failure", ["plan_hash", "raw_drift", "source_plan_drift"])
def test_apply_fails_closed_before_blob_or_database_write(failure: str) -> None:
    source = _Source()
    blobs = _Blobs()
    store = _Store()
    service = _service(source, blobs, store)
    plan = service.inspect("kb-baseline")
    expected_hash = plan.plan_hash
    if failure == "plan_hash":
        expected_hash = "0" * 64
    elif failure == "raw_drift":
        source.payloads["doc-b"] = b"changed"
    else:
        source.plan = _plan(row_version=1)

    with pytest.raises(ValueError, match="KNOWLEDGE_BASE_BASELINE_"):
        service.apply(plan, expected_plan_hash=expected_hash)

    assert blobs.saved == []
    assert store.commits == []


def test_sqlite_baseline_import_is_atomic_content_only_and_replayable(tmp_path: Path) -> None:
    service, store, sessions, _files, _engine = _sqlite_service(tmp_path)
    plan = service.inspect("kb-baseline")

    content = service.apply(plan, expected_plan_hash=plan.plan_hash)

    assert content.content_version_id == plan.content_version_id
    assert content.version == 1
    assert store.get_content_version(plan.kb_id, plan.content_version_id) == content
    assert [
        store.get_document(plan.kb_id, item.document_id) is not None for item in plan.items
    ] == [
        True,
        True,
    ]
    assert [
        store.get_revision(plan.kb_id, item.revision_id) is not None for item in plan.items
    ] == [
        True,
        True,
    ]
    assert _baseline_counts(sessions) == {
        "documents": 2,
        "revisions": 2,
        "content_versions": 1,
        "manifest_items": 2,
        "document_indexes": 0,
        "table_fact_indexes": 0,
        "profile_drafts": 0,
        "profiles": 0,
        "profile_indexes": 0,
        "profile_index_members": 0,
        "releases": 0,
        "activation_events": 0,
        "change_jobs": 0,
        "outbox": 0,
    }
    assert _kb_control_state(sessions) == ("legacy", None, 0, False)

    replay = service.apply(plan, expected_plan_hash=plan.plan_hash)

    assert replay == content
    assert _baseline_counts(sessions)["content_versions"] == 1
    assert _kb_control_state(sessions) == ("legacy", None, 0, False)


def test_sqlite_baseline_concurrent_same_plan_is_one_idempotent_content_version(
    tmp_path: Path,
) -> None:
    service, store, sessions, files, _engine = _sqlite_service(tmp_path)
    plan = service.inspect("kb-baseline")
    for item in plan.items:
        files.save_revision_blob(
            plan.kb_id,
            files.read(plan.kb_id, item.document_id),
            expected_content_hash=item.content_hash,
        )
    payloads = (
        _baseline_payload(plan, NOW),
        _baseline_payload(plan, NOW + timedelta(seconds=1)),
    )

    def apply(payload):
        documents, revisions, content = payload
        return store.import_baseline_cas(
            plan,
            documents=documents,
            revisions=revisions,
            content_version=content,
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(apply, payloads))

    assert results[0] == results[1]
    counts = _baseline_counts(sessions)
    assert counts["documents"] == 2
    assert counts["revisions"] == 2
    assert counts["content_versions"] == 1
    assert counts["manifest_items"] == 2
    assert _kb_control_state(sessions) == ("legacy", None, 0, False)


@pytest.mark.parametrize("invalid_source", ["orphan_raw", "missing_hash", "not_ready"])
def test_sqlite_source_validation_rejects_unprovable_legacy_input_without_writes(
    tmp_path: Path,
    invalid_source: str,
) -> None:
    service, _store, sessions, files, _engine = _sqlite_service(tmp_path)
    if invalid_source == "orphan_raw":
        files.save("kb-baseline", "orphan", b"unregistered", suffix=".txt")
    else:
        with sessions.begin() as session:
            row = session.get(IngestionJobRow, "job-doc-b")
            if invalid_source == "missing_hash":
                row.content_hash = None
            else:
                row.status = "failed"

    with pytest.raises(ValueError, match="KNOWLEDGE_BASE_BASELINE_"):
        service.inspect("kb-baseline")

    counts = _baseline_counts(sessions)
    assert counts["documents"] == 0
    assert counts["revisions"] == 0
    assert counts["content_versions"] == 0
    assert counts["manifest_items"] == 0
    assert counts["document_indexes"] == 0
    assert counts["table_fact_indexes"] == 0
    assert counts["profiles"] == 0
    assert counts["releases"] == 0
    assert counts["activation_events"] == 0
    assert counts["outbox"] == 0
    assert _kb_control_state(sessions) == ("legacy", None, 0, False)


@pytest.mark.parametrize("drift", ["raw", "job", "kb_row", "partial_lineage"])
def test_sqlite_baseline_rechecks_drift_before_any_database_import(
    tmp_path: Path,
    drift: str,
) -> None:
    service, _store, sessions, files, _engine = _sqlite_service(tmp_path)
    plan = service.inspect("kb-baseline")
    source = service._source

    class _MutatingSource:
        def inspect(self, kb_id, *, inspected_at):
            current = source.inspect(kb_id, inspected_at=inspected_at)
            if drift == "raw":
                files.save(kb_id, "doc-b", b"changed", suffix=".txt")
            elif drift == "job":
                with sessions.begin() as session:
                    row = session.get(IngestionJobRow, "job-doc-b")
                    row.file_name = "changed.txt"
            elif drift == "kb_row":
                with sessions.begin() as session:
                    session.get(KnowledgeBaseRow, kb_id).row_version += 1
            else:
                with sessions.begin() as session:
                    session.add(
                        KnowledgeBaseDocumentRow(
                            kb_id=kb_id,
                            document_id="partial",
                            schema_version="knowledge-base-document.v1",
                            created_at=NOW.isoformat(),
                            tombstoned_at=None,
                            emergency_disabled=False,
                        )
                    )
            return current

        def read_document(self, kb_id, document_id):
            return source.read_document(kb_id, document_id)

    service._source = _MutatingSource()
    before = _baseline_counts(sessions)

    with pytest.raises(ValueError, match="KNOWLEDGE_BASE_BASELINE_"):
        service.apply(plan, expected_plan_hash=plan.plan_hash)

    after = _baseline_counts(sessions)
    assert after["content_versions"] == 0
    assert after["manifest_items"] == 0
    assert after["revisions"] == 0
    assert after["documents"] == before["documents"] + (drift == "partial_lineage")
    assert after["document_indexes"] == 0
    assert after["table_fact_indexes"] == 0
    assert after["profile_drafts"] == 0
    assert after["profiles"] == 0
    assert after["profile_indexes"] == 0
    assert after["releases"] == 0
    assert after["activation_events"] == 0
    assert after["change_jobs"] == 0
    assert after["outbox"] == 0
    assert _kb_control_state(sessions)[1] is None


def test_sqlite_baseline_rolls_back_all_rows_on_late_transaction_failure(
    tmp_path: Path,
) -> None:
    service, _store, sessions, _files, engine = _sqlite_service(tmp_path)
    plan = service.inspect("kb-baseline")

    def fail_manifest_insert(_conn, _cursor, statement, _parameters, _context, _many):
        if "INSERT INTO knowledge_base_content_manifest_items" in statement:
            raise RuntimeError("synthetic late transaction failure")

    event.listen(engine, "before_cursor_execute", fail_manifest_insert)
    try:
        with pytest.raises(ValueError, match="KNOWLEDGE_BASE_BASELINE_COMMIT_FAILED"):
            service.apply(plan, expected_plan_hash=plan.plan_hash)
    finally:
        event.remove(engine, "before_cursor_execute", fail_manifest_insert)

    counts = _baseline_counts(sessions)
    assert counts["documents"] == 0
    assert counts["revisions"] == 0
    assert counts["content_versions"] == 0
    assert counts["manifest_items"] == 0
    assert counts["document_indexes"] == 0
    assert counts["table_fact_indexes"] == 0
    assert counts["profile_drafts"] == 0
    assert counts["profiles"] == 0
    assert counts["profile_indexes"] == 0
    assert counts["releases"] == 0
    assert counts["activation_events"] == 0
    assert counts["change_jobs"] == 0
    assert counts["outbox"] == 0
    assert _kb_control_state(sessions) == ("legacy", None, 0, False)


def test_baseline_cli_requires_explicit_plan_hash_and_has_no_all_write_mode(
    tmp_path: Path,
) -> None:
    from app.cli.knowledge_base_baseline import _build_parser, _load_plan, _plan_payload

    parser = _build_parser()
    validate = parser.parse_args(["validate", "--kb-id", "kb-baseline"])
    assert validate.command == "validate"
    with pytest.raises(SystemExit):
        parser.parse_args(["validate", "--kb-id", "kb-baseline", "--all"])
    with pytest.raises(SystemExit):
        parser.parse_args(["apply", "--plan", "plan.json"])

    plan = _plan()
    payload = _plan_payload(plan)
    assert payload["plan_hash"] == plan.plan_hash
    assert payload["plan"]["kb_id"] == plan.kb_id
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    loaded = _load_plan(path)
    assert loaded == plan


def _sqlite_service(tmp_path: Path):
    from app.application.knowledge_base.knowledge_base_baseline_service import (
        KnowledgeBaseBaselineService,
    )
    from app.infrastructure.persistence.sqlite_knowledge_base_baseline_source import (
        SqliteLegacyKnowledgeBaseBaselineSource,
    )
    from app.infrastructure.persistence.sqlite_knowledge_base_version_store import (
        SqliteKnowledgeBaseVersionStore,
    )

    engine = make_engine(f"sqlite:///{tmp_path / 'baseline.db'}")
    init_db(engine)
    sessions = make_session_factory(engine)
    SqliteKnowledgeRegistry(sessions).create("kb-baseline", "Baseline")
    jobs = SqliteIngestionJobStore(sessions)
    files = FileStore(tmp_path / "raw")
    for document_id, payload in (("doc-a", PAYLOAD_A), ("doc-b", PAYLOAD_B)):
        files.save("kb-baseline", document_id, payload, suffix=".txt")
        job = IngestionJob(
            job_id=f"job-{document_id}",
            kb_id="kb-baseline",
            file_id=document_id,
            file_name=f"{document_id}.txt",
            content_type="text/plain",
            content_hash=hashlib.sha256(payload).hexdigest(),
            status=IngestionStatus.ready,
            created_at=NOW,
            updated_at=NOW,
        )
        jobs[job.job_id] = job
    source = SqliteLegacyKnowledgeBaseBaselineSource(sessions, files)
    store = SqliteKnowledgeBaseVersionStore(sessions)
    return (
        KnowledgeBaseBaselineService(
            source=source,
            blobs=files,
            store=store,
            now=lambda: NOW,
        ),
        store,
        sessions,
        files,
        engine,
    )


def _baseline_counts(sessions) -> dict[str, int]:
    row_types = {
        "documents": KnowledgeBaseDocumentRow,
        "revisions": DocumentRevisionRow,
        "content_versions": KnowledgeBaseContentVersionRow,
        "manifest_items": KnowledgeBaseContentManifestItemRow,
        "document_indexes": IndexVersionRow,
        "table_fact_indexes": KnowledgeBaseTableFactIndexVersionRow,
        "profile_drafts": KnowledgeBaseProfileDraftRow,
        "profiles": KnowledgeBaseProfileVersionRow,
        "profile_indexes": KnowledgeBaseProfileIndexVersionRow,
        "profile_index_members": KnowledgeBaseProfileIndexMemberRow,
        "releases": KnowledgeBaseReleaseRow,
        "activation_events": KnowledgeBaseActivationEventRow,
        "change_jobs": KnowledgeBaseChangeJobRow,
        "outbox": OutboxRow,
    }
    with sessions() as session:
        return {
            label: int(session.scalar(select(func.count()).select_from(row_type)) or 0)
            for label, row_type in row_types.items()
        }


def _baseline_payload(
    plan: BaselineImportPlanV1,
    created_at: datetime,
) -> tuple[
    tuple[KnowledgeBaseDocument, ...],
    tuple[DocumentRevision, ...],
    KnowledgeBaseContentVersion,
]:
    retain_until = created_at + timedelta(days=360)
    documents = tuple(
        KnowledgeBaseDocument(
            document_id=item.document_id,
            kb_id=plan.kb_id,
            created_at=created_at,
        )
        for item in plan.items
    )
    revisions = tuple(
        DocumentRevision(
            revision_id=item.revision_id,
            document_id=item.document_id,
            kb_id=plan.kb_id,
            revision_number=1,
            content_hash=item.content_hash,
            byte_size=item.byte_size,
            media_type=item.media_type,
            storage_ref=f"sha256/{item.content_hash[:2]}/{item.content_hash}",
            created_at=created_at,
            retain_until=retain_until,
        )
        for item in plan.items
    )
    content = KnowledgeBaseContentVersion(
        content_version_id=plan.content_version_id,
        kb_id=plan.kb_id,
        version=1,
        status="ready",
        manifest=tuple(
            ContentVersionManifestItem(
                document_id=item.document_id,
                revision_id=item.revision_id,
                revision_number=1,
                content_hash=item.content_hash,
                display_name=item.display_name,
                enabled=True,
            )
            for item in plan.items
        ),
        created_at=created_at,
        retain_until=retain_until,
    )
    return documents, revisions, content


def _kb_control_state(sessions) -> tuple[str, str | None, int, bool]:
    with sessions() as session:
        row = session.get(KnowledgeBaseRow, "kb-baseline")
        return row.migration_state, row.active_release_id, row.row_version, row.emergency_disabled
