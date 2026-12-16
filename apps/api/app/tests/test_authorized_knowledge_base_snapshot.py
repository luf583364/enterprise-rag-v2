from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from pathlib import Path

import pytest

from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotRecord,
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.execution.authorized_resource_catalog import AuthorizedResourceCatalog
from app.application.execution.authorized_resource_routing_service import (
    AuthorizedResourceRoutingError,
    AuthorizedResourceRoutingService,
)
from app.application.knowledge_base.knowledge_scope_registry_provider import (
    StaticScopeRegistryProvider,
)
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.knowledge_base.documents import KnowledgeBaseContentVersion
from app.domain.knowledge_base.errors import KnowledgeBaseSnapshotError
from app.domain.knowledge_base.registry import DuplicateKnowledgeBase
from app.domain.knowledge_base.index_registry import (
    KnowledgeBaseDocumentIndexVersion,
    KnowledgeBaseTableFactIndexVersion,
)
from app.domain.knowledge_base.registry import KnowledgeBase
from app.domain.knowledge_base.releases import (
    KnowledgeBaseProfileIndexVersion,
    KnowledgeBaseProfileVersion,
    KnowledgeBaseRelease,
    ProfileIndexMember,
)
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.tests.test_authorized_resource_routing_service import (
    NOW as ROUTING_NOW,
    _envelope,
    _grant as _routing_grant,
    _routing,
)
from app.domain.query_routing.query_envelope import RequestedResources
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_authorized_knowledge_base_snapshot_source import (
    SqliteAuthorizedKnowledgeBaseSnapshotSource,
)
from app.infrastructure.persistence.sqlite_knowledge_base_version_store import (
    SqliteKnowledgeBaseVersionStore,
)
from app.infrastructure.persistence.sqlite_registry import SqliteKnowledgeRegistry
from app.infrastructure.persistence.tables import KnowledgeBaseRow
from app.tests.test_sqlite_knowledge_base_version_store import _add_profile_index_fixture

NOW = datetime(2026, 8, 16, 9, 0, tzinfo=UTC)
RETAIN_UNTIL = NOW + timedelta(days=360)
HASH_A = "a" * 64
HASH_B = "b" * 64


class FakeSnapshotSource:
    def __init__(self, records: tuple[AuthorizedKnowledgeBaseSnapshotRecord, ...]) -> None:
        self.records = records
        self.calls: list[tuple[str, ...]] = []

    def read_authorized_release_records(
        self, knowledge_base_ids: tuple[str, ...]
    ) -> tuple[AuthorizedKnowledgeBaseSnapshotRecord, ...]:
        self.calls.append(knowledge_base_ids)
        return self.records


def test_capture_reads_only_granted_kbs_once_and_builds_strict_release_snapshot() -> None:
    source = FakeSnapshotSource((_record("kb-b", 8), _record("kb-a", 4)))
    service = AuthorizedKnowledgeBaseSnapshotService(source, clock=lambda: NOW)

    capture = service.capture(
        request_id="request-1",
        trace_id="request-1",
        grant=_grant(("kb-a", "kb-b")),
        retrieval_target_ids=("kb-a", "kb-b"),
    )

    assert source.calls == [("kb-a", "kb-b")]
    assert tuple(item.kb_id for item in capture.snapshot.knowledge_bases) == (
        "kb-a",
        "kb-b",
    )
    assert tuple(item.captured_row_version for item in capture.snapshot.knowledge_bases) == (4, 8)
    assert capture.snapshot.scope_grant_hash == _grant(("kb-a", "kb-b")).grant_hash
    assert capture.snapshot.expires_at == _grant(("kb-a", "kb-b")).expires_at
    assert tuple(item.kb_id for item in capture.routing_metadata) == ("kb-a", "kb-b")
    assert capture.routing_metadata[0].routing_terms == ("kb-a", "制度")
    assert "collection" not in str(capture.routing_metadata)


def test_capture_reads_exact_retrieval_target_subset_not_the_entire_grant() -> None:
    source = FakeSnapshotSource((_record("kb-b", 8),))

    capture = AuthorizedKnowledgeBaseSnapshotService(source, clock=lambda: NOW).capture(
        request_id="request-1",
        trace_id="request-1",
        grant=_grant(("kb-a", "kb-b")),
        retrieval_target_ids=("kb-b",),
    )

    assert source.calls == [("kb-b",)]
    assert tuple(item.kb_id for item in capture.snapshot.knowledge_bases) == ("kb-b",)


def test_capture_rejects_target_outside_grant_before_source_read() -> None:
    source = FakeSnapshotSource((_record("kb-hidden", 1),))

    with pytest.raises(KnowledgeBaseSnapshotError, match="SNAPSHOT_TARGETS_OUTSIDE_SCOPE"):
        AuthorizedKnowledgeBaseSnapshotService(source, clock=lambda: NOW).capture(
            request_id="request-1",
            trace_id="request-1",
            grant=_grant(("kb-a",)),
            retrieval_target_ids=("kb-hidden",),
        )

    assert source.calls == []


def test_capture_rejects_source_rows_outside_grant_without_filtering_after_read() -> None:
    source = FakeSnapshotSource((_record("kb-a", 1), _record("kb-hidden", 1)))

    with pytest.raises(KnowledgeBaseSnapshotError, match="SNAPSHOT_SCOPE_MISMATCH"):
        AuthorizedKnowledgeBaseSnapshotService(source, clock=lambda: NOW).capture(
            request_id="request-1",
            trace_id="request-1",
            grant=_grant(("kb-a",)),
            retrieval_target_ids=("kb-a",),
        )

    assert source.calls == [("kb-a",)]


@pytest.mark.parametrize(
    ("migration_state", "emergency_disabled", "active_release_id", "code"),
    [
        ("legacy", False, None, "LEGACY_RELEASE_MIX_FORBIDDEN"),
        ("release_v1", True, None, "SNAPSHOT_KB_UNAVAILABLE"),
        ("release_v1", False, "release-other", "SNAPSHOT_ACTIVE_MISMATCH"),
    ],
)
def test_capture_fails_closed_for_non_release_or_mutably_unavailable_kb(
    migration_state: str,
    emergency_disabled: bool,
    active_release_id: str | None,
    code: str,
) -> None:
    record = _record(
        "kb-a",
        1,
        migration_state=migration_state,
        emergency_disabled=emergency_disabled,
        active_release_id=active_release_id,
    )
    with pytest.raises(KnowledgeBaseSnapshotError, match=code):
        AuthorizedKnowledgeBaseSnapshotService(
            FakeSnapshotSource((record,)),
            clock=lambda: NOW,
        ).capture(
            request_id="request-1",
            trace_id="request-1",
            grant=_grant(("kb-a",)),
            retrieval_target_ids=("kb-a",),
        )


def test_denied_or_request_mismatched_grant_fails_before_snapshot_read() -> None:
    source = FakeSnapshotSource((_record("kb-a", 1),))
    service = AuthorizedKnowledgeBaseSnapshotService(source, clock=lambda: NOW)

    with pytest.raises(KnowledgeBaseSnapshotError, match="SNAPSHOT_SCOPE_DENIED"):
        service.capture(
            request_id="request-1",
            trace_id="request-1",
            grant=_grant((), denied=True),
            retrieval_target_ids=("kb-a",),
        )
    with pytest.raises(KnowledgeBaseSnapshotError, match="SNAPSHOT_REQUEST_MISMATCH"):
        service.capture(
            request_id="request-other",
            trace_id="request-other",
            grant=_grant(("kb-a",)),
            retrieval_target_ids=("kb-a",),
        )

    assert source.calls == []


def test_snapshot_routing_needs_no_legacy_catalog_or_active_index_and_binds_answer() -> None:
    grant = _routing_grant(("kb-procurement",))
    envelope = _envelope(RequestedResources(selection_mode="auto"))
    snapshot_service = AuthorizedKnowledgeBaseSnapshotService(
        FakeSnapshotSource((_record("kb-procurement", 12),)),
        clock=lambda: ROUTING_NOW,
    )
    registry = AgentRunRegistry.model_validate(
        {
            "sources": [
                {
                    "source_id": "knowledge-main",
                    "source_type": "knowledge",
                    "status": "enabled",
                    "knowledge_base_ids": ["kb-procurement"],
                }
            ]
        }
    )
    service = AuthorizedResourceRoutingService(
        registry_provider=StaticScopeRegistryProvider(registry),
        release_id="v2-runtime-release",
        snapshot_service=snapshot_service,
        snapshot_pinning_enabled=True,
        clock=lambda: ROUTING_NOW,
    )

    decision = service.select(
        envelope=envelope,
        route_planning=_routing(envelope, grant),
    )

    assert decision.plan.selected_resource_ids == ("kb-procurement",)
    assert decision.knowledge_base_snapshot_ref is not None
    assert decision.knowledge_base_snapshot is not None
    calls: list[dict[str, object]] = []

    class FakeAnswer:
        def answer(self, query: str, kb_id: str, **kwargs: object) -> SimpleNamespace:
            calls.append({"query": query, "kb_id": kb_id, **kwargs})
            return SimpleNamespace(resource_routing_decision=None)

    service.bind_answer_service(FakeAnswer(), decision).answer(
        envelope.query_input.raw_query,
        "kb-procurement",
    )
    assert calls[0]["knowledge_base_snapshot"] == decision.knowledge_base_snapshot


def test_snapshot_catalog_preserves_resource_descriptor_v1_runtime_release_semantics() -> None:
    grant = _routing_grant(("kb-procurement",))
    capture = AuthorizedKnowledgeBaseSnapshotService(
        FakeSnapshotSource((_record("kb-procurement", 12),)),
        clock=lambda: ROUTING_NOW,
    ).capture(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        grant=grant,
        retrieval_target_ids=("kb-procurement",),
    )
    registry = AgentRunRegistry.model_validate(
        {
            "sources": [
                {
                    "source_id": "knowledge-main",
                    "source_type": "knowledge",
                    "status": "enabled",
                    "knowledge_base_ids": ["kb-procurement"],
                }
            ]
        }
    )

    descriptor = AuthorizedResourceCatalog().build_from_snapshot(
        grant=grant,
        registry=registry,
        capture=capture,
        release_id="v2-runtime-release",
    )[0]

    assert descriptor.release_id == "v2-runtime-release"
    assert descriptor.release_id != capture.snapshot.knowledge_bases[0].release_id
    assert descriptor.index_version == (
        capture.snapshot.knowledge_bases[0].document_index_version_id
    )


def test_snapshot_routing_rejects_selector_output_without_snapshot_ref() -> None:
    grant = _routing_grant(("kb-procurement",))
    envelope = _envelope(RequestedResources(selection_mode="auto"))
    registry = AgentRunRegistry.model_validate(
        {
            "sources": [
                {
                    "source_id": "knowledge-main",
                    "source_type": "knowledge",
                    "status": "enabled",
                    "knowledge_base_ids": ["kb-procurement"],
                }
            ]
        }
    )
    malicious_selector = SimpleNamespace(
        select=lambda **_kwargs: SimpleNamespace(selected_resource_ids=("kb-model-invented",))
    )
    service = AuthorizedResourceRoutingService(
        registry_provider=StaticScopeRegistryProvider(registry),
        release_id="v2-runtime-release",
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            FakeSnapshotSource((_record("kb-procurement", 12),)),
            clock=lambda: ROUTING_NOW,
        ),
        snapshot_pinning_enabled=True,
        clock=lambda: ROUTING_NOW,
        selector=malicious_selector,
    )

    with pytest.raises(
        AuthorizedResourceRoutingError,
        match="RESOURCE_ROUTING_SELECTION_OUTSIDE_SNAPSHOT",
    ):
        service.select(envelope=envelope, route_planning=_routing(envelope, grant))


def test_archive_purge_enforces_retention_and_cleans_exclusive_versions(tmp_path: Path) -> None:
    from unittest.mock import patch

    from app.application.ingestion.index_rebuild_service import (
        FileSystemKnowledgeBaseCandidateIndexArtifactStore,
    )
    from app.application.knowledge_base.knowledge_base_profile_index_artifact_store import (
        FileSystemProfileIndexArtifactStore,
    )
    from app.infrastructure.persistence.sqlite_knowledge_base_purge import (
        PurgeBlocked,
        SqliteKnowledgeBasePurge,
    )
    from app.infrastructure.storage.file_store import FileStore

    engine = make_engine(f"sqlite:///{tmp_path / 'purge.db'}")
    init_db(engine)
    sessions = make_session_factory(engine)
    registry = SqliteKnowledgeRegistry(sessions)
    registry.create("kb-a", "A")
    record = _record("kb-a", 9)
    store = SqliteKnowledgeBaseVersionStore(sessions)
    store.add_content_version("kb-a", record.content_version)
    store.add_document_index_version("kb-a", record.document_index_version)
    store.add_table_fact_index_version("kb-a", record.table_fact_index_version)
    store.add_profile_version("kb-a", record.profile_version)
    _add_profile_index_fixture(store, record.profile_index_version)
    store.add_release("kb-a", record.release)
    assert registry.delete("kb-a")
    files = FileStore(tmp_path / "raw")
    blob = files.save_revision_blob("kb-a", b"same content")
    other = files.save_revision_blob("other-kb", b"same content")
    candidates = FileSystemKnowledgeBaseCandidateIndexArtifactStore(
        tmp_path / "indexes", vector_store=None
    )
    profiles = FileSystemProfileIndexArtifactStore(tmp_path / "profiles")
    cleanup = SqliteKnowledgeBasePurge(sessions, files, candidates, profiles)
    target = candidates.archive_artifact("document", record.release.document_index_version_id)
    target.parent.mkdir(parents=True)
    target.write_text("fixture")
    with patch(
        "app.infrastructure.persistence.sqlite_knowledge_base_purge.datetime", wraps=datetime
    ) as clock:
        clock.now.return_value = NOW + timedelta(days=10)
        with pytest.raises(PurgeBlocked, match="保留"):
            cleanup.run("kb-a", 1, "admin")
        assert blob.path.exists()
        assert target.exists()
        assert store.get_release("kb-a", record.release.release_id) == record.release
        clock.now.return_value = RETAIN_UNTIL + timedelta(days=2)
        cleanup.run("kb-a", 1, "admin")
    assert not target.exists()
    assert not blob.path.exists()
    assert other.path.read_bytes() == b"same content"
    assert store.get_release("kb-a", record.release.release_id) is None
    assert registry.archived() == []
    engine.dispose()


def test_sqlite_source_uses_one_session_and_reads_only_exact_grant_ids(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'snapshot.db'}")
    init_db(engine)
    sessions = make_session_factory(engine)
    registry = SqliteKnowledgeRegistry(sessions)
    registry.create("kb-a", "A")
    registry.create("kb-hidden", "Hidden")
    record = _record("kb-a", 9)
    store = SqliteKnowledgeBaseVersionStore(sessions)
    store.add_content_version("kb-a", record.content_version)
    store.add_document_index_version("kb-a", record.document_index_version)
    store.add_table_fact_index_version("kb-a", record.table_fact_index_version)
    store.add_profile_version("kb-a", record.profile_version)
    _add_profile_index_fixture(store, record.profile_index_version)
    store.add_release("kb-a", record.release)
    with sessions() as session:
        row = session.get(KnowledgeBaseRow, "kb-a")
        row.active_release_id = record.release.release_id
        row.migration_state = "release_v1"
        row.row_version = 9
        session.commit()

    open_count = [0]

    def counted_sessions():
        open_count[0] += 1
        return sessions()

    restored = SqliteAuthorizedKnowledgeBaseSnapshotSource(
        counted_sessions
    ).read_authorized_release_records(("kb-a",))

    assert open_count == [1]
    assert tuple(item.knowledge_base.kb_id for item in restored) == ("kb-a",)
    assert restored[0].release == record.release

    assert registry.delete("kb-a")
    restarted = SqliteKnowledgeRegistry(sessions)
    assert restarted.get("kb-a") is None
    assert [kb.kb_id for kb in restarted.list()] == ["kb-hidden"]
    with pytest.raises(DuplicateKnowledgeBase):
        restarted.create("kb-a", "New")
    assert store.get_active_release("kb-a") is None
    assert store.get_release("kb-a", record.release.release_id) == record.release
    source = SqliteAuthorizedKnowledgeBaseSnapshotSource(sessions)
    assert source.list_published_release_ids() == ()
    with pytest.raises(KnowledgeBaseSnapshotError, match="SNAPSHOT_KB_UNAVAILABLE"):
        source.read_authorized_release_records(("kb-a",))


def test_sqlite_source_never_mixes_two_kb_generations_during_atomic_activation(
    tmp_path: Path,
) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'snapshot-concurrency.db'}")
    init_db(engine)
    with engine.connect() as connection:
        connection.exec_driver_sql("PRAGMA journal_mode=WAL")
    sessions = make_session_factory(engine)
    registry = SqliteKnowledgeRegistry(sessions)
    registry.create("kb-a", "A")
    registry.create("kb-b", "B")
    store = SqliteKnowledgeBaseVersionStore(sessions)
    old_records = (_record("kb-a", 1, release_number=10), _record("kb-b", 1, release_number=20))
    new_records = (_record("kb-a", 2, release_number=11), _record("kb-b", 2, release_number=21))
    for record in (*old_records, *new_records):
        _persist_snapshot_record(store, record)
    with sessions() as session:
        for record in old_records:
            row = session.get(KnowledgeBaseRow, record.knowledge_base.kb_id)
            row.active_release_id = record.release.release_id
            row.migration_state = "release_v1"
            row.row_version = 1
        session.commit()

    class ActivateBothAfterCatalogRead(SqliteAuthorizedKnowledgeBaseSnapshotSource):
        activated = False

        def _load_record(self, session, kb_row):
            if not self.activated:
                self.activated = True
                with sessions() as writer:
                    for record in new_records:
                        row = writer.get(KnowledgeBaseRow, record.knowledge_base.kb_id)
                        row.active_release_id = record.release.release_id
                        row.row_version = 2
                    writer.commit()
            return super()._load_record(session, kb_row)

    first = ActivateBothAfterCatalogRead(sessions).read_authorized_release_records(("kb-a", "kb-b"))
    second = SqliteAuthorizedKnowledgeBaseSnapshotSource(sessions).read_authorized_release_records(
        ("kb-a", "kb-b")
    )

    assert tuple(record.release.release_number for record in first) == (10, 20)
    assert tuple(record.knowledge_base.row_version for record in first) == (1, 1)
    assert tuple(record.release.release_number for record in second) == (11, 21)
    assert tuple(record.knowledge_base.row_version for record in second) == (2, 2)


def _persist_snapshot_record(
    store: SqliteKnowledgeBaseVersionStore,
    record: AuthorizedKnowledgeBaseSnapshotRecord,
) -> None:
    kb_id = record.knowledge_base.kb_id
    store.add_content_version(kb_id, record.content_version)
    store.add_document_index_version(kb_id, record.document_index_version)
    store.add_table_fact_index_version(kb_id, record.table_fact_index_version)
    store.add_profile_version(kb_id, record.profile_version)
    _add_profile_index_fixture(store, record.profile_index_version)
    store.add_release(kb_id, record.release)


def _record(
    kb_id: str,
    row_version: int,
    *,
    release_number: int = 12,
    migration_state: str = "release_v1",
    emergency_disabled: bool = False,
    active_release_id: str | None = None,
) -> AuthorizedKnowledgeBaseSnapshotRecord:
    release_id = f"release-{kb_id}-{release_number}"
    content = KnowledgeBaseContentVersion(
        content_version_id=f"content-{kb_id}-{release_number}",
        kb_id=kb_id,
        version=release_number,
        status="ready",
        manifest=(),
        created_at=NOW,
        retain_until=RETAIN_UNTIL,
    )
    document_index = KnowledgeBaseDocumentIndexVersion(
        document_index_version_id=f"document-index-{kb_id}-{release_number}",
        kb_id=kb_id,
        content_version_id=content.content_version_id,
        version=release_number,
        status="ready",
        content_manifest_hash=content.manifest_hash,
        artifact_hash=HASH_A,
        embedding_fingerprint="embedding-v1",
        chunk_count=0,
        created_at=NOW,
        ready_at=NOW,
        retain_until=RETAIN_UNTIL,
    )
    table_index = KnowledgeBaseTableFactIndexVersion(
        table_fact_index_version_id=f"table-index-{kb_id}-{release_number}",
        kb_id=kb_id,
        content_version_id=content.content_version_id,
        version=release_number,
        status="ready",
        content_manifest_hash=content.manifest_hash,
        artifact_hash=HASH_B,
        fact_count=0,
        created_at=NOW,
        ready_at=NOW,
        retain_until=RETAIN_UNTIL,
    )
    profile = KnowledgeBaseProfileVersion(
        profile_version_id=f"profile-{kb_id}-{release_number}",
        kb_id=kb_id,
        version=release_number,
        name=f"{kb_id} 制度库",
        description="人工批准的知识库画像",
        routing_terms=(kb_id, "制度"),
        business_domains=("operations",),
        entity_types=("policy",),
        approved_by="owner-1",
        approved_at=NOW,
        retain_until=RETAIN_UNTIL,
    )
    profile_index = KnowledgeBaseProfileIndexVersion(
        profile_index_version_id=f"profile-index-{release_number}",
        version=release_number,
        status="ready",
        members=(ProfileIndexMember(kb_id=kb_id, profile_version_id=profile.profile_version_id),),
        artifact_hash=HASH_A,
        embedding_fingerprint="embedding-v1",
        created_at=NOW,
        ready_at=NOW,
        retain_until=RETAIN_UNTIL,
    )
    release = KnowledgeBaseRelease(
        release_id=release_id,
        kb_id=kb_id,
        release_number=release_number,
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
    resolved_active_release_id = (
        active_release_id
        if active_release_id is not None
        else (None if migration_state == "legacy" else release_id)
    )
    kb = KnowledgeBase(
        kb_id=kb_id,
        name=f"{kb_id} 知识库",
        collection_name=f"physical-{kb_id}",
        active_release_id=resolved_active_release_id,
        row_version=row_version,
        emergency_disabled=emergency_disabled,
        migration_state=migration_state,
    )
    return AuthorizedKnowledgeBaseSnapshotRecord(
        knowledge_base=kb,
        release=release,
        content_version=content,
        document_index_version=document_index,
        table_fact_index_version=table_index,
        profile_version=profile,
        profile_index_version=profile_index,
    )


def _grant(kb_ids: tuple[str, ...], *, denied: bool = False) -> AuthorizedScopeGrant:
    return AuthorizedScopeGrant(
        grant_id="grant-1",
        request_id="request-1",
        trace_id="request-1",
        actor_id="actor-1",
        role="viewer",
        workspace="knowledge",
        capability_registry_version="capability-v1",
        data_profile_version="data-profile-v1",
        source_binding_version="binding-v1",
        requested_goal_types=("knowledge.question_answer",),
        authorized_goal_types=() if denied else ("knowledge.question_answer",),
        authorized_capability_ids=() if denied else ("knowledge_search",),
        authorized_source_ids=() if denied else ("knowledge-main",),
        knowledge_base_ids=() if denied else kb_ids,
        scope_outcome="denied" if denied else "full",
        denied_reason_codes=("SCOPE_NOT_AVAILABLE",) if denied else (),
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=5),
    )
