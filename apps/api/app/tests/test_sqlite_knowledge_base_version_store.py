from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from importlib import import_module
from pathlib import Path

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.domain.knowledge_base.change_jobs import AddDocumentChange, KnowledgeBaseChangeJob
from app.domain.knowledge_base.documents import (
    ContentVersionManifestItem,
    DocumentRevision,
    KnowledgeBaseContentVersion,
    KnowledgeBaseDocument,
)
from app.domain.knowledge_base.index_registry import (
    IndexVersionRegistry,
    KnowledgeBaseDocumentIndexVersion,
    KnowledgeBaseTableFactIndexVersion,
)
from app.domain.knowledge_base.releases import (
    KnowledgeBaseProfileDraft,
    KnowledgeBaseProfileIndexAuthorizationBinding,
    KnowledgeBaseProfileIndexCandidate,
    KnowledgeBaseProfileIndexVersion,
    KnowledgeBaseProfileVersion,
    KnowledgeBaseRelease,
    ProfileIndexMember,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_registry import SqliteKnowledgeRegistry
from app.infrastructure.persistence.tables import (
    AuthSessionRow,
    RoleCapabilityRow,
    RoleRow,
    UserRoleAssignmentRow,
    UserRow,
)


_NOW = datetime(2026, 8, 15, 1, 0, tzinfo=timezone.utc)
_READY = _NOW + timedelta(minutes=5)
_RETAIN = _READY + timedelta(days=360)


def test_store_round_trips_complete_release_lineage_across_restart(tmp_path: Path) -> None:
    store, sessions, db_path = _store(tmp_path)
    SqliteKnowledgeRegistry(sessions).create("kb-1", "Knowledge One")
    with sessions.begin() as session:
        session.execute(
            text(
                "INSERT INTO index_versions "
                "(index_id, kb_id, version, collection, status, embedding_fingerprint, "
                "chunk_count, validation_json, created_at, activated_at, schema_version, "
                "content_version_id, content_manifest_hash, artifact_hash, ready_at, "
                "retain_until, failure_code) VALUES "
                "('legacy-active', 'kb-1', 99, 'kb_legacy_v99', 'active', '', 1, NULL, "
                "'2026-08-15T00:00:00+00:00', '2026-08-15T00:01:00+00:00', "
                "'legacy-index-version.v0', NULL, NULL, NULL, NULL, NULL, NULL)"
            )
        )
    lineage = _lineage("kb-1")

    _add_lineage(store, lineage)

    restarted = _store_for_path(db_path)
    assert restarted.get_document("kb-1", "doc-1") == lineage["document"]
    assert restarted.get_revision("kb-1", "revision-1") == lineage["revision"]
    assert restarted.get_content_version("kb-1", "content-1") == lineage["content"]
    assert (
        restarted.get_document_index_version("kb-1", "document-index-1")
        == lineage["document_index"]
    )
    assert restarted.get_table_fact_index_version("kb-1", "table-index-1") == lineage["table_index"]
    assert restarted.get_profile_draft("kb-1", "profile-draft-1") == lineage["profile_draft"]
    assert restarted.get_profile_version("kb-1", "profile-1") == lineage["profile"]
    assert restarted.get_profile_index_version("profile-index-1") == lineage["profile_index"]
    assert restarted.get_release("kb-1", "release-1") == lineage["release"]
    assert restarted.get_active_release("kb-1") is None
    assert not hasattr(restarted, "add_activation_event")


def test_store_fails_closed_on_cross_kb_ownership_and_bindings(tmp_path: Path) -> None:
    store, sessions, _db_path = _store(tmp_path)
    registry = SqliteKnowledgeRegistry(sessions)
    registry.create("kb-1", "One")
    registry.create("kb-2", "Two")
    lineage = _lineage("kb-1")

    with pytest.raises(ValueError, match="kb_id"):
        store.add_document("kb-2", lineage["document"])

    _add_lineage(store, lineage, include_release=False)
    cross_kb_release = lineage["release"].model_copy(update={"kb_id": "kb-2"})
    with pytest.raises(ValueError, match="binding|not found|kb_id"):
        store.add_release("kb-2", cross_kb_release)
    assert store.get_release("kb-1", "release-1") is None
    assert store.get_release("kb-2", "release-1") is None


def test_versions_and_change_jobs_are_scoped_and_idempotent_after_restart(tmp_path: Path) -> None:
    store, sessions, db_path = _store(tmp_path)
    SqliteKnowledgeRegistry(sessions).create("kb-1", "One")
    lineage = _lineage("kb-1")
    store.add_document("kb-1", lineage["document"])
    store.add_revision("kb-1", lineage["revision"])
    store.add_content_version("kb-1", lineage["content"])

    restarted = _store_for_path(db_path)
    restarted.add_content_version("kb-1", lineage["content"])
    assert _row_count(sessions, "KnowledgeBaseContentVersionRow") == 1

    conflicting = lineage["content"].model_copy(update={"content_version_id": "content-conflict"})
    with pytest.raises(ValueError, match="version|conflict"):
        restarted.add_content_version("kb-1", conflicting)

    job = _change_job("kb-1", "change-1", "idem-1")
    assert restarted.create("kb-1", job) == job
    assert _store_for_path(db_path).create("kb-1", job) == job
    assert restarted.get("kb-1", "change-1") == job
    assert restarted.get("kb-2", "change-1") is None
    assert restarted.get_by_idempotency_key("kb-1", "idem-1") == job
    assert restarted.get_by_idempotency_key("kb-2", "idem-1") is None

    different_job = _change_job("kb-1", "change-2", "idem-1")
    with pytest.raises(ValueError, match="idempotency|conflict"):
        restarted.create("kb-1", different_job)


def test_database_rejects_retryable_terminal_job_before_attempts_are_exhausted(
    tmp_path: Path,
) -> None:
    _store_instance, sessions, _db_path = _store(tmp_path)
    SqliteKnowledgeRegistry(sessions).create("kb-1", "One")

    with pytest.raises(IntegrityError, match="CHECK constraint failed"):
        with sessions.begin() as session:
            session.execute(
                text(
                    "INSERT INTO knowledge_base_change_jobs "
                    "(kb_id, change_job_id, schema_version, idempotency_key, status, "
                    "change_json, attempt_count, max_attempts, base_content_version_id, "
                    "result_content_version_id, created_at, updated_at, started_at, "
                    "completed_at, error_json) VALUES "
                    "(:kb_id, :job_id, :schema_version, :idempotency_key, 'failed', "
                    "json(:change_json), 1, 3, NULL, NULL, :created_at, :completed_at, "
                    ":created_at, :completed_at, json(:error_json))"
                ),
                {
                    "kb_id": "kb-1",
                    "job_id": "retryable-not-exhausted",
                    "schema_version": "knowledge-base-change-job.v1",
                    "idempotency_key": "retryable-not-exhausted",
                    "change_json": (
                        '{"change_type":"add_document","document_id":"doc-1",'
                        '"revision_id":"revision-1","content_hash":"'
                        + ("a" * 64)
                        + '","display_name":"doc.txt"}'
                    ),
                    "created_at": _NOW.isoformat(),
                    "completed_at": (_NOW + timedelta(minutes=1)).isoformat(),
                    "error_json": (
                        '{"code":"TEMPORARY_FAILURE",'
                        '"message_key":"knowledge_base.temporary_failure",'
                        '"retryable":true}'
                    ),
                },
            )


def test_two_sessions_cannot_create_duplicate_content_version_numbers(tmp_path: Path) -> None:
    store, sessions, db_path = _store(tmp_path)
    SqliteKnowledgeRegistry(sessions).create("kb-1", "One")
    lineage = _lineage("kb-1")
    store.add_document("kb-1", lineage["document"])
    store.add_revision("kb-1", lineage["revision"])
    versions = (
        lineage["content"],
        lineage["content"].model_copy(update={"content_version_id": "content-other"}),
    )

    def attempt(version: KnowledgeBaseContentVersion) -> str:
        try:
            _store_for_path(db_path).add_content_version("kb-1", version)
        except ValueError:
            return "conflict"
        return "created"

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(attempt, versions))

    assert sorted(outcomes) == ["conflict", "created"]
    assert _row_count(sessions, "KnowledgeBaseContentVersionRow") == 1


def test_registry_round_trips_release_pointer_fields_without_fallback(tmp_path: Path) -> None:
    store, sessions, _db_path = _store(tmp_path)
    registry = SqliteKnowledgeRegistry(sessions)
    registry.create("kb-1", "One")
    lineage = _lineage("kb-1")
    _add_lineage(store, lineage)
    with sessions.begin() as session:
        session.execute(
            text(
                "UPDATE knowledge_bases SET migration_state='release_v1', "
                "active_release_id='release-1', row_version=1, emergency_disabled=1 "
                "WHERE kb_id='kb-1'"
            )
        )

    loaded = registry.get("kb-1")
    assert loaded is not None
    assert loaded.active_release_id == "release-1"
    assert loaded.row_version == 1
    assert loaded.emergency_disabled is True
    assert loaded.migration_state == "release_v1"
    assert loaded.updated_at is not None
    assert store.get_active_release("kb-1") == lineage["release"]


def test_ready_rows_are_immutable_even_through_raw_sql(tmp_path: Path) -> None:
    store, sessions, _db_path = _store(tmp_path)
    SqliteKnowledgeRegistry(sessions).create("kb-1", "One")
    lineage = _lineage("kb-1")
    _add_lineage(store, lineage)
    failed_release = lineage["release"].model_copy(
        update={
            "release_id": "release-failed",
            "release_number": 2,
            "status": "failed",
            "ready_at": None,
            "failure_code": "BUILD_FAILED",
        }
    )
    store.add_release("kb-1", failed_release)
    assert store.get_release("kb-1", "release-failed") == failed_release

    with pytest.raises(IntegrityError, match="immutable"):
        with sessions.begin() as session:
            session.execute(
                text(
                    "UPDATE knowledge_base_releases SET content_version_id='tampered' "
                    "WHERE kb_id='kb-1' AND release_id='release-1'"
                )
            )
    with pytest.raises(IntegrityError, match="immutable"):
        with sessions.begin() as session:
            session.execute(
                text(
                    "UPDATE knowledge_base_releases SET failure_code='OTHER' "
                    "WHERE kb_id='kb-1' AND release_id='release-failed'"
                )
            )
    with pytest.raises(IntegrityError, match="immutable"):
        with sessions.begin() as session:
            session.execute(
                text(
                    "DELETE FROM knowledge_base_profile_versions "
                    "WHERE kb_id='kb-1' AND profile_version_id='profile-1'"
                )
            )


def test_content_manifest_hash_must_match_the_bound_revision(tmp_path: Path) -> None:
    store, sessions, _db_path = _store(tmp_path)
    SqliteKnowledgeRegistry(sessions).create("kb-1", "One")
    lineage = _lineage("kb-1")
    store.add_document("kb-1", lineage["document"])
    store.add_revision("kb-1", lineage["revision"])
    wrong_item = lineage["content"].manifest[0].model_copy(update={"content_hash": "9" * 64})
    wrong_content = lineage["content"].model_copy(
        update={
            "content_version_id": "content-wrong-hash",
            "version": 2,
            "manifest": (wrong_item,),
        }
    )

    with pytest.raises(ValueError, match="binding|conflict|hash"):
        store.add_content_version("kb-1", wrong_content)


def test_non_ready_release_still_requires_exact_content_bindings(tmp_path: Path) -> None:
    store, sessions, _db_path = _store(tmp_path)
    SqliteKnowledgeRegistry(sessions).create("kb-1", "One")
    lineage = _lineage("kb-1")
    _add_lineage(store, lineage, include_release=False)
    content_two = lineage["content"].model_copy(
        update={"content_version_id": "content-2", "version": 2}
    )
    document_index_two = lineage["document_index"].model_copy(
        update={
            "document_index_version_id": "document-index-2",
            "content_version_id": "content-2",
            "version": 2,
            "content_manifest_hash": content_two.manifest_hash,
        }
    )
    table_index_two = lineage["table_index"].model_copy(
        update={
            "table_fact_index_version_id": "table-index-2",
            "content_version_id": "content-2",
            "version": 2,
            "content_manifest_hash": content_two.manifest_hash,
        }
    )
    store.add_content_version("kb-1", content_two)
    store.add_document_index_version("kb-1", document_index_two)
    store.add_table_fact_index_version("kb-1", table_index_two)
    bad_release = lineage["release"].model_copy(
        update={
            "release_id": "release-bad-content",
            "release_number": 2,
            "status": "failed",
            "document_index_version_id": "document-index-2",
            "table_fact_index_version_id": "table-index-2",
            "ready_at": None,
            "failure_code": "BUILD_FAILED",
        }
    )

    with pytest.raises(ValueError, match="content version|manifest"):
        store.add_release("kb-1", bad_release)


def test_release_row_requires_shared_profile_index_membership(tmp_path: Path) -> None:
    store, sessions, _db_path = _store(tmp_path)
    SqliteKnowledgeRegistry(sessions).create("kb-1", "One")
    lineage = _lineage("kb-1")
    _add_lineage(store, lineage)
    profile_two = lineage["profile"].model_copy(
        update={"profile_version_id": "profile-2", "version": 2}
    )
    store.add_profile_version("kb-1", profile_two)

    with pytest.raises(IntegrityError):
        with sessions.begin() as session:
            session.execute(
                text(
                    "INSERT INTO knowledge_base_releases "
                    "(kb_id, release_id, schema_version, release_number, status, "
                    "content_version_id, document_index_version_id, "
                    "table_fact_index_version_id, profile_version_id, "
                    "profile_index_version_id, manifest_hash, created_at, ready_at, "
                    "retain_until, failure_code) VALUES "
                    "('kb-1', 'release-bad-member', 'knowledge-base-release.v1', 2, "
                    "'building', 'content-1', 'document-index-1', 'table-index-1', "
                    "'profile-2', 'profile-index-1', :manifest_hash, "
                    "'2026-08-15T01:00:00+00:00', NULL, "
                    "'2027-08-10T01:00:00+00:00', NULL)"
                ),
                {"manifest_hash": "f" * 64},
            )


def test_active_pointer_requires_ready_release_and_reader_rechecks(tmp_path: Path) -> None:
    store, sessions, _db_path = _store(tmp_path)
    SqliteKnowledgeRegistry(sessions).create("kb-1", "One")
    lineage = _lineage("kb-1")
    _add_lineage(store, lineage)
    building_release = lineage["release"].model_copy(
        update={
            "release_id": "release-building",
            "release_number": 2,
            "status": "building",
            "ready_at": None,
        }
    )
    store.add_release("kb-1", building_release)

    with pytest.raises(IntegrityError, match="ready"):
        with sessions.begin() as session:
            session.execute(
                text(
                    "UPDATE knowledge_bases SET migration_state='release_v1', "
                    "active_release_id='release-building' WHERE kb_id='kb-1'"
                )
            )

    with sessions.begin() as session:
        session.execute(text("DROP TRIGGER trg_knowledge_bases_active_release_ready_update"))
        session.execute(
            text(
                "UPDATE knowledge_bases SET migration_state='release_v1', "
                "active_release_id='release-building' WHERE kb_id='kb-1'"
            )
        )
    with pytest.raises(ValueError, match="ready"):
        store.get_active_release("kb-1")


def test_legacy_index_registry_cannot_mutate_or_list_release_candidates(tmp_path: Path) -> None:
    store, sessions, _db_path = _store(tmp_path)
    SqliteKnowledgeRegistry(sessions).create("kb-1", "One")
    lineage = _lineage("kb-1")
    store.add_document("kb-1", lineage["document"])
    store.add_revision("kb-1", lineage["revision"])
    store.add_content_version("kb-1", lineage["content"])
    building = lineage["document_index"].model_copy(
        update={"status": "building", "artifact_hash": None, "ready_at": None}
    )
    store.add_document_index_version("kb-1", building)
    legacy = IndexVersionRegistry(sessions)

    with pytest.raises(ValueError, match="release|schema"):
        legacy.mark_ready("document-index-1", chunk_count=4)

    assert store.get_document_index_version("kb-1", "document-index-1") == building
    assert legacy.list("kb-1") == []


def test_sqlite_engine_enables_foreign_keys_for_every_connection(tmp_path: Path) -> None:
    store, sessions, _db_path = _store(tmp_path)
    assert store is not None
    with sessions() as session:
        assert session.execute(text("PRAGMA foreign_keys")).scalar_one() == 1
        with pytest.raises(IntegrityError):
            session.execute(
                text(
                    "INSERT INTO knowledge_base_documents "
                    "(kb_id, document_id, schema_version, created_at, tombstoned_at, "
                    "emergency_disabled) VALUES "
                    "('missing', 'doc', 'knowledge-base-document.v1', "
                    "'2026-08-15T01:00:00+00:00', NULL, 0)"
                )
            )


def _store(tmp_path: Path) -> tuple[object, object, Path]:
    db_path = tmp_path / "knowledge-base-release.db"
    engine = make_engine(f"sqlite:///{db_path}")
    init_db(engine)
    sessions = make_session_factory(engine)
    module = import_module("app.infrastructure.persistence.sqlite_knowledge_base_version_store")
    return module.SqliteKnowledgeBaseVersionStore(sessions), sessions, db_path


def _store_for_path(db_path: Path) -> object:
    engine = make_engine(f"sqlite:///{db_path}")
    init_db(engine)
    module = import_module("app.infrastructure.persistence.sqlite_knowledge_base_version_store")
    return module.SqliteKnowledgeBaseVersionStore(make_session_factory(engine))


def _lineage(kb_id: str) -> dict[str, object]:
    manifest_item = ContentVersionManifestItem(
        document_id="doc-1",
        revision_id="revision-1",
        revision_number=1,
        content_hash="1" * 64,
        display_name="policy.txt",
        enabled=True,
    )
    content = KnowledgeBaseContentVersion(
        content_version_id="content-1",
        kb_id=kb_id,
        version=1,
        status="ready",
        manifest=(manifest_item,),
        created_at=_NOW,
        retain_until=_RETAIN,
    )
    return {
        "document": KnowledgeBaseDocument(
            document_id="doc-1",
            kb_id=kb_id,
            created_at=_NOW,
        ),
        "revision": DocumentRevision(
            revision_id="revision-1",
            document_id="doc-1",
            kb_id=kb_id,
            revision_number=1,
            content_hash="1" * 64,
            byte_size=128,
            media_type="text/plain",
            storage_ref="sha256/11/policy.txt",
            created_at=_NOW,
            retain_until=_RETAIN,
        ),
        "content": content,
        "document_index": KnowledgeBaseDocumentIndexVersion(
            document_index_version_id="document-index-1",
            kb_id=kb_id,
            content_version_id="content-1",
            version=1,
            status="ready",
            content_manifest_hash=content.manifest_hash,
            artifact_hash="2" * 64,
            embedding_fingerprint="embedding-v1",
            chunk_count=4,
            created_at=_NOW,
            ready_at=_READY,
            retain_until=_RETAIN,
        ),
        "table_index": KnowledgeBaseTableFactIndexVersion(
            table_fact_index_version_id="table-index-1",
            kb_id=kb_id,
            content_version_id="content-1",
            version=1,
            status="ready",
            content_manifest_hash=content.manifest_hash,
            artifact_hash="3" * 64,
            fact_count=2,
            created_at=_NOW,
            ready_at=_READY,
            retain_until=_RETAIN,
        ),
        "profile_draft": KnowledgeBaseProfileDraft(
            profile_draft_id="profile-draft-1",
            kb_id=kb_id,
            name="Policy",
            description="Approved policy documents",
            routing_terms=("policy",),
            business_domains=("operations",),
            entity_types=("document",),
            created_at=_NOW,
            created_by="admin-1",
        ),
        "profile": KnowledgeBaseProfileVersion(
            profile_version_id="profile-1",
            kb_id=kb_id,
            version=1,
            name="Policy",
            description="Approved policy documents",
            routing_terms=("policy",),
            business_domains=("operations",),
            entity_types=("document",),
            approved_by="admin-1",
            approved_at=_READY,
            retain_until=_RETAIN,
        ),
        "profile_index": KnowledgeBaseProfileIndexVersion(
            profile_index_version_id="profile-index-1",
            version=1,
            status="ready",
            members=(ProfileIndexMember(kb_id=kb_id, profile_version_id="profile-1"),),
            artifact_hash="4" * 64,
            embedding_fingerprint="embedding-v1",
            created_at=_NOW,
            ready_at=_READY,
            retain_until=_RETAIN,
        ),
        "release": KnowledgeBaseRelease(
            release_id="release-1",
            kb_id=kb_id,
            release_number=1,
            status="ready",
            content_version_id="content-1",
            document_index_version_id="document-index-1",
            table_fact_index_version_id="table-index-1",
            profile_version_id="profile-1",
            profile_index_version_id="profile-index-1",
            created_at=_NOW,
            ready_at=_READY,
            retain_until=_RETAIN,
        ),
    }


def _add_lineage(
    store: object, lineage: dict[str, object], *, include_release: bool = True
) -> None:
    kb_id = lineage["document"].kb_id
    store.add_document(kb_id, lineage["document"])
    store.add_revision(kb_id, lineage["revision"])
    store.add_content_version(kb_id, lineage["content"])
    store.add_document_index_version(kb_id, lineage["document_index"])
    store.add_table_fact_index_version(kb_id, lineage["table_index"])
    store.add_profile_draft(kb_id, lineage["profile_draft"])
    store.add_profile_version(kb_id, lineage["profile"])
    _add_profile_index_fixture(store, lineage["profile_index"])
    if include_release:
        store.add_release(kb_id, lineage["release"])


def _add_profile_index_fixture(
    store: object,
    profile_index: KnowledgeBaseProfileIndexVersion,
) -> KnowledgeBaseProfileIndexVersion:
    """Seed an authenticated global profile-index write for persistence fixtures."""

    with store._sessions.begin() as session:
        if session.get(UserRow, "fixture-profile-admin") is None:
            session.add(
                UserRow(
                    user_id="fixture-profile-admin",
                    username="fixture-profile-admin",
                    display_name="Fixture Profile Admin",
                    email=None,
                    department=None,
                    role="admin",
                    password_hash="not-used",
                    is_active=True,
                    must_change_password=False,
                    failed_login_count=0,
                    created_at=_NOW,
                    updated_at=_NOW,
                    created_by="test",
                )
            )
            session.flush()
            session.add(
                AuthSessionRow(
                    session_id="fixture-profile-session",
                    token_hash="9" * 64,
                    user_id="fixture-profile-admin",
                    created_at=_NOW,
                    expires_at=_NOW + timedelta(days=3650),
                    last_seen_at=_NOW,
                )
            )
            # Historical-schema recovery fixtures must not emit newer nullable role columns.
            session.execute(
                RoleRow.__table__.insert().values(
                    role_id="fixture-profile-manager",
                    role_key="fixture-profile-manager",
                    name="Fixture Profile Manager",
                    description="Test-only formal capability fixture",
                    role_type="CUSTOM",
                    status="ACTIVE",
                    protected=False,
                    version=1,
                    created_at=_NOW,
                    created_by="test",
                    updated_at=_NOW,
                    updated_by="test",
                )
            )
            session.flush()
            session.add(
                RoleCapabilityRow(
                    role_id="fixture-profile-manager",
                    capability_key="knowledge.release.manage",
                    assigned_at=_NOW,
                    assigned_by="test",
                    reason="Test-only formal capability fixture",
                )
            )
            session.flush()
            session.add(
                UserRoleAssignmentRow(
                    assignment_id="fixture-profile-manager-assignment",
                    user_id="fixture-profile-admin",
                    role_id="fixture-profile-manager",
                    valid_from=None,
                    valid_until=None,
                    assigned_by="test",
                    assign_reason="Test-only formal capability fixture",
                    created_at=_NOW,
                    updated_at=_NOW,
                )
            )
    candidate = KnowledgeBaseProfileIndexCandidate.model_validate(
        profile_index.model_dump(exclude={"schema_version", "version"})
    )
    persisted = store.add_profile_index_version(
        candidate,
        authorization=KnowledgeBaseProfileIndexAuthorizationBinding(
            actor_id="fixture-profile-admin",
            action="build_profile_index",
            credential_kind="auth_session",
            auth_session_id="fixture-profile-session",
        ),
    )
    return persisted


def _change_job(kb_id: str, job_id: str, idempotency_key: str) -> KnowledgeBaseChangeJob:
    return KnowledgeBaseChangeJob(
        change_job_id=job_id,
        kb_id=kb_id,
        idempotency_key=idempotency_key,
        status="queued",
        change=AddDocumentChange(
            document_id="doc-job",
            revision_id="revision-job",
            content_hash="5" * 64,
            display_name="job.txt",
        ),
        attempt_count=0,
        max_attempts=3,
        created_at=_NOW,
        updated_at=_NOW,
    )


def _row_count(sessions: object, class_name: str) -> int:
    tables = import_module("app.infrastructure.persistence.tables")
    row_type = getattr(tables, class_name)
    with sessions() as session:
        return int(session.scalar(select(func.count()).select_from(row_type)) or 0)
