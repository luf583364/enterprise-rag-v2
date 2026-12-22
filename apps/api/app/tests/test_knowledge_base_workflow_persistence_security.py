from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.application.ingestion.index_rebuild_service import (
    FileSystemKnowledgeBaseCandidateIndexArtifactStore,
    KnowledgeBaseCandidateIndexBuilder,
)
from app.application.knowledge_base.knowledge_base_release_builder import (
    KnowledgeBaseReleaseBuilder,
)
from app.domain.knowledge_base.errors import (
    KnowledgeBaseActivationAuthorizationDenied,
    KnowledgeBaseEmergencyDisabledError,
    KnowledgeBaseNotFoundError,
)
from app.domain.knowledge_base.releases import (
    KnowledgeBaseCandidateIndexPairCandidate,
    KnowledgeBaseReleaseCandidate,
    KnowledgeBaseWorkflowAuthorizationBinding,
    KnowledgeBaseWorkflowExpectedState,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_knowledge_base_version_store import (
    KnowledgeBaseVersionStoreConflict,
    SqliteKnowledgeBaseVersionStore,
)
from app.infrastructure.persistence.sqlite_registry import SqliteKnowledgeRegistry
from app.infrastructure.persistence.tables import (
    AuthSessionRow,
    IndexVersionRow,
    KnowledgeBaseActivationEventRow,
    KnowledgeBaseProfileDraftRow,
    KnowledgeBaseProfileVersionRow,
    KnowledgeBaseReleaseRow,
    KnowledgeBaseRow,
    KnowledgeBaseTableFactIndexVersionRow,
    OutboxRow,
    UserRow,
)
from app.tests.test_knowledge_base_candidate_index_builder import (
    _BlobStore,
    _Ingestion,
    _VectorStore,
    _content,
)
from app.tests.test_sqlite_knowledge_base_version_store import _add_lineage, _lineage


NOW = datetime(2026, 8, 17, 2, tzinfo=UTC)
EXPECTED = KnowledgeBaseWorkflowExpectedState(active_release_id=None, row_version=0)


class _Ids:
    def __init__(self) -> None:
        self._counts: dict[str, int] = {}

    def __call__(self, prefix: str) -> str:
        count = self._counts.get(prefix, 0) + 1
        self._counts[prefix] = count
        return f"{prefix}-server-{count}"


def _runtime(tmp_path: Path):
    engine = make_engine(f"sqlite:///{tmp_path / 'workflow-security.db'}")
    init_db(engine)
    sessions = make_session_factory(engine)
    store = SqliteKnowledgeBaseVersionStore(
        sessions,
        clock=lambda: NOW,
        id_factory=_Ids(),
    )
    SqliteKnowledgeRegistry(sessions).create(
        "kb-1",
        "One",
        owner_actor_id="owner-1",
    )
    with sessions.begin() as session:
        session.add(
            UserRow(
                user_id="owner-1",
                username="owner-1",
                display_name="Owner",
                email=None,
                department=None,
                role="viewer",
                password_hash="not-used",
                is_active=True,
                must_change_password=False,
                failed_login_count=0,
                created_at=NOW,
                updated_at=NOW,
                created_by="test",
            )
        )
        session.flush()
        session.add(
            AuthSessionRow(
                session_id="session-1",
                token_hash="a" * 64,
                user_id="owner-1",
                created_at=NOW,
                expires_at=NOW + timedelta(days=1),
                last_seen_at=NOW,
            )
        )
    return store, sessions


def _authorization(action: str) -> KnowledgeBaseWorkflowAuthorizationBinding:
    return KnowledgeBaseWorkflowAuthorizationBinding(
        actor_id="owner-1",
        kb_id="kb-1",
        action=action,
        credential_kind="auth_session",
        auth_session_id="session-1",
    )


def _draft(store: SqliteKnowledgeBaseVersionStore):
    return store.create_profile_draft(
        "kb-1",
        name="Policy",
        description="Human review candidate",
        routing_terms=("policy",),
        business_domains=("operations",),
        entity_types=("document",),
        authorization=_authorization("create_profile_draft"),
        expected_state=EXPECTED,
    )


def _assert_no_control_plane_switch(sessions: object) -> None:
    with sessions() as session:
        kb = session.get(KnowledgeBaseRow, "kb-1")
        assert kb.active_release_id is None
        assert kb.row_version == 0
        assert (
            session.scalar(select(func.count()).select_from(KnowledgeBaseActivationEventRow)) == 0
        )
        assert session.scalar(select(func.count()).select_from(OutboxRow)) == 0


def test_profile_draft_and_human_publication_derive_identity_time_and_version(
    tmp_path: Path,
) -> None:
    store, sessions = _runtime(tmp_path)

    first_draft = _draft(store)
    first = store.publish_profile_version(
        "kb-1",
        profile_draft_id=first_draft.profile_draft_id,
        expected_profile_draft_hash=first_draft.draft_hash,
        human_confirmed=True,
        authorization=_authorization("publish_profile_version"),
        expected_state=EXPECTED,
    )
    second_draft = _draft(store)
    second = store.publish_profile_version(
        "kb-1",
        profile_draft_id=second_draft.profile_draft_id,
        expected_profile_draft_hash=second_draft.draft_hash,
        human_confirmed=True,
        authorization=_authorization("publish_profile_version"),
        expected_state=EXPECTED,
    )

    assert first_draft.profile_draft_id == "profile-draft-server-1"
    assert first_draft.created_by == "owner-1"
    assert first_draft.created_at == NOW
    assert first.profile_version_id == "profile-version-server-1"
    assert (first.version, second.version) == (1, 2)
    assert first.approved_by == "owner-1"
    assert first.approved_at == NOW
    assert first.retain_until == NOW + timedelta(days=360)
    assert first.name == first_draft.name
    _assert_no_control_plane_switch(sessions)


@pytest.mark.parametrize(
    "denial",
    [
        "legacy",
        "wrong_action",
        "revoked",
        "expired",
        "inactive",
        "owner_changed",
        "emergency",
        "deleted",
    ],
)
def test_profile_draft_write_revalidates_exact_current_authority_and_writes_zero_rows(
    tmp_path: Path,
    denial: str,
) -> None:
    store, sessions = _runtime(tmp_path)
    authorization = _authorization("create_profile_draft")
    if denial == "legacy":
        authorization = authorization.model_copy(
            update={"credential_kind": "legacy_api_key", "auth_session_id": None}
        )
    elif denial == "wrong_action":
        authorization = _authorization("build_release")
    elif denial == "revoked":
        with sessions.begin() as session:
            session.get(AuthSessionRow, "session-1").revoked_at = NOW
    elif denial == "expired":
        with sessions.begin() as session:
            session.get(AuthSessionRow, "session-1").expires_at = NOW
    elif denial == "inactive":
        with sessions.begin() as session:
            user = session.get(UserRow, "owner-1")
            user.status = "DISABLED"
            user.is_active = False
    elif denial == "owner_changed":
        with sessions.begin() as session:
            session.get(KnowledgeBaseRow, "kb-1").owner_actor_id = "other-owner"
    elif denial == "emergency":
        with sessions.begin() as session:
            session.get(KnowledgeBaseRow, "kb-1").emergency_disabled = True
    else:
        with sessions.begin() as session:
            session.get(KnowledgeBaseRow, "kb-1").status = "deleted"

    with pytest.raises(
        (
            KnowledgeBaseActivationAuthorizationDenied,
            KnowledgeBaseEmergencyDisabledError,
            KnowledgeBaseNotFoundError,
        )
    ):
        store.create_profile_draft(
            "kb-1",
            name="Denied",
            description="Must not persist",
            routing_terms=(),
            business_domains=(),
            entity_types=(),
            authorization=authorization,
            expected_state=EXPECTED,
        )

    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(KnowledgeBaseProfileDraftRow)) == 0
    _assert_no_control_plane_switch(sessions)


def test_profile_publication_requires_exact_hash_human_confirmation_and_fresh_head(
    tmp_path: Path,
) -> None:
    store, sessions = _runtime(tmp_path)
    draft = _draft(store)

    with pytest.raises(KnowledgeBaseVersionStoreConflict):
        store.publish_profile_version(
            "kb-1",
            profile_draft_id=draft.profile_draft_id,
            expected_profile_draft_hash="0" * 64,
            human_confirmed=True,
            authorization=_authorization("publish_profile_version"),
            expected_state=EXPECTED,
        )
    with pytest.raises(KnowledgeBaseActivationAuthorizationDenied):
        store.publish_profile_version(
            "kb-1",
            profile_draft_id=draft.profile_draft_id,
            expected_profile_draft_hash=draft.draft_hash,
            human_confirmed=False,
            authorization=_authorization("publish_profile_version"),
            expected_state=EXPECTED,
        )
    with pytest.raises(KnowledgeBaseVersionStoreConflict):
        store.publish_profile_version(
            "kb-1",
            profile_draft_id=draft.profile_draft_id,
            expected_profile_draft_hash=draft.draft_hash,
            human_confirmed=True,
            authorization=_authorization("publish_profile_version"),
            expected_state=KnowledgeBaseWorkflowExpectedState(
                active_release_id=None,
                row_version=1,
            ),
        )

    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(KnowledgeBaseProfileVersionRow)) == 0
    _assert_no_control_plane_switch(sessions)


def _index_candidate(candidate_id: str) -> KnowledgeBaseCandidateIndexPairCandidate:
    return KnowledgeBaseCandidateIndexPairCandidate(
        document_index_version_id=f"document-{candidate_id}",
        table_fact_index_version_id=f"table-{candidate_id}",
        kb_id="kb-1",
        content_version_id="content-1",
        status="ready",
        content_manifest_hash=_lineage("kb-1")["content"].manifest_hash,
        document_artifact_hash="d" * 64,
        embedding_fingerprint="server-embedding-v1",
        chunk_count=1,
        table_fact_artifact_hash="e" * 64,
        fact_count=1,
        created_at=NOW,
        ready_at=NOW,
        retain_until=NOW + timedelta(days=360),
    )


def test_candidate_pair_allocates_one_authoritative_version_per_kb_concurrently(
    tmp_path: Path,
) -> None:
    store, sessions = _runtime(tmp_path)
    lineage = _lineage("kb-1")
    store.add_document("kb-1", lineage["document"])
    store.add_revision("kb-1", lineage["revision"])
    store.add_content_version("kb-1", lineage["content"])

    def add(candidate_id: str):
        return store.add_candidate_index_candidate(
            "kb-1",
            _index_candidate(candidate_id),
            authorization=_authorization("build_candidate_indexes"),
            expected_state=EXPECTED,
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        pairs = list(executor.map(add, ("a", "b")))

    assert sorted(pair[0].version for pair in pairs) == [1, 2]
    assert all(document.version == table.version for document, table in pairs)
    _assert_no_control_plane_switch(sessions)


def test_candidate_builder_rechecks_session_after_long_build_and_persists_zero_rows(
    tmp_path: Path,
) -> None:
    store, sessions = _runtime(tmp_path)
    content = _content()
    fake = _lineage("kb-1")
    store.add_document(
        "kb-1", fake["document"].model_copy(update={"created_at": content.created_at})
    )
    store.add_revision(
        "kb-1",
        fake["revision"].model_copy(
            update={
                "content_hash": content.manifest[0].content_hash,
                "byte_size": len(b"candidate source"),
                "storage_ref": (
                    f"sha256/{content.manifest[0].content_hash[:2]}/"
                    f"{content.manifest[0].content_hash}"
                ),
                "created_at": content.created_at,
                "retain_until": content.retain_until,
            }
        ),
    )
    store.add_content_version("kb-1", content)
    vectors = _VectorStore()

    class _RevokingIngestion(_Ingestion):
        def ingest(self, *args, **kwargs):
            result = super().ingest(*args, **kwargs)
            with sessions.begin() as session:
                session.get(AuthSessionRow, "session-1").revoked_at = NOW
            return result

    builder = KnowledgeBaseCandidateIndexBuilder(
        version_store=store,
        blob_store=_BlobStore(),
        ingestion_service=_RevokingIngestion(vectors),
        vector_store=vectors,
        artifact_store=FileSystemKnowledgeBaseCandidateIndexArtifactStore(
            tmp_path / "candidate-artifacts",
            vector_store=vectors,
        ),
        id_factory=lambda prefix: f"{prefix}-revoked",
        embedding_fingerprint="server-embedding-v1",
        clock=lambda: NOW,
    )

    with pytest.raises(KnowledgeBaseActivationAuthorizationDenied):
        builder.build(
            kb_id="kb-1",
            content_version_id=content.content_version_id,
            expected_content_manifest_hash=content.manifest_hash,
            authorization=_authorization("build_candidate_indexes"),
            expected_state=EXPECTED,
        )

    with sessions() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(IndexVersionRow)
                .where(IndexVersionRow.schema_version == "knowledge-base-document-index-version.v1")
            )
            == 0
        )
        assert (
            session.scalar(select(func.count()).select_from(KnowledgeBaseTableFactIndexVersionRow))
            == 0
        )
    _assert_no_control_plane_switch(sessions)


def _release_candidate(release_id: str) -> KnowledgeBaseReleaseCandidate:
    return KnowledgeBaseReleaseCandidate(
        release_id=release_id,
        kb_id="kb-1",
        status="ready",
        content_version_id="content-1",
        document_index_version_id="document-index-1",
        table_fact_index_version_id="table-index-1",
        profile_version_id="profile-1",
        profile_index_version_id="profile-index-1",
        created_at=NOW,
        ready_at=NOW,
        retain_until=NOW + timedelta(days=360),
    )


def test_release_candidate_allocates_number_without_activation_or_audit_write(
    tmp_path: Path,
) -> None:
    store, sessions = _runtime(tmp_path)
    _add_lineage(store, _lineage("kb-1"), include_release=False)

    first = store.add_release_candidate(
        "kb-1",
        _release_candidate("release-server-a"),
        authorization=_authorization("build_release"),
        expected_state=EXPECTED,
    )
    second = store.add_release_candidate(
        "kb-1",
        _release_candidate("release-server-b"),
        authorization=_authorization("build_release"),
        expected_state=EXPECTED,
    )

    assert (first.release_number, second.release_number) == (1, 2)
    _assert_no_control_plane_switch(sessions)


def test_release_builder_rechecks_session_after_validation_and_persists_zero_release(
    tmp_path: Path,
) -> None:
    store, sessions = _runtime(tmp_path)
    _add_lineage(store, _lineage("kb-1"), include_release=False)

    class _RevokingValidator:
        def validate(self, release):
            with sessions.begin() as session:
                session.get(AuthSessionRow, "session-1").revoked_at = NOW
            return release

    times = iter((NOW, NOW + timedelta(minutes=1)))
    builder = KnowledgeBaseReleaseBuilder(
        store=store,
        validator=_RevokingValidator(),
        now=lambda: next(times),
        id_factory=lambda prefix: f"{prefix}-revoked",
    )
    with pytest.raises(KnowledgeBaseActivationAuthorizationDenied):
        builder.build(
            kb_id="kb-1",
            content_version_id="content-1",
            document_index_version_id="document-index-1",
            table_fact_index_version_id="table-index-1",
            profile_version_id="profile-1",
            profile_index_version_id="profile-index-1",
            authorization=_authorization("build_release"),
            expected_state=EXPECTED,
        )

    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(KnowledgeBaseReleaseRow)) == 0
    _assert_no_control_plane_switch(sessions)
