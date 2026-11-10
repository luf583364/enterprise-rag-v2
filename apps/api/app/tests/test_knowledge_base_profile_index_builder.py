from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.application.knowledge_base.knowledge_base_operations_service import (
    KnowledgeBaseOperationsService,
    KnowledgeBaseProfileIndexBuildOperationRequest,
    RegistryIdentityKnowledgeBaseReleaseAuthorizer,
)
from app.application.knowledge_base.knowledge_base_profile_index_artifact_store import (
    FileSystemProfileIndexArtifactStore,
)
from app.application.knowledge_base.knowledge_base_profile_index_builder import (
    KnowledgeBaseProfileIndexBuilder,
)
from app.application.knowledge_base.knowledge_base_release_validator import (
    KnowledgeBaseReleaseValidator,
)
from app.domain.knowledge_base.errors import KnowledgeBaseOperationsError
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.knowledge_base.index_registry import (
    DocumentIndexArtifactInspectionV1,
    TableFactIndexArtifactInspectionV1,
)
from app.domain.knowledge_base.profile_routing import canonical_profile_text

from app.domain.knowledge_base.releases import (
    KnowledgeBaseProfileDraft,
    KnowledgeBaseProfileIndexAuthorizationBinding,
    KnowledgeBaseProfileIndexVersion,
    KnowledgeBaseProfileVersion,
    ProfileIndexMember,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.identity_store import IdentityStore
from app.infrastructure.persistence.sqlite_knowledge_base_version_store import (
    SqliteKnowledgeBaseVersionStore,
)
from app.infrastructure.persistence.sqlite_registry import SqliteKnowledgeRegistry
from app.infrastructure.persistence.tables import (
    KnowledgeBaseProfileIndexVersionRow,
    KnowledgeBaseRow,
)
from app.tests._formal_authorization_fixtures import create_formal_actor
from app.tests.test_sqlite_knowledge_base_version_store import _lineage


NOW = datetime(2026, 8, 16, 8, tzinfo=UTC)
RETAIN = NOW + timedelta(days=361)
HASH_A = "a" * 64
AUTHORIZATION = KnowledgeBaseProfileIndexAuthorizationBinding(
    actor_id="admin-1",
    action="build_profile_index",
    credential_kind="auth_session",
    auth_session_id="session-admin",
)


class _Store:
    def __init__(self, profiles: list[KnowledgeBaseProfileVersion]) -> None:
        self.profiles = {(item.kb_id, item.profile_version_id): item for item in profiles}
        self.added = []

    def get_profile_index_version(self, profile_index_version_id: str):
        return next(
            (
                item
                for item in self.added
                if item.profile_index_version_id == profile_index_version_id
            ),
            None,
        )

    def get_profile_version(self, kb_id: str, profile_version_id: str):
        return self.profiles.get((kb_id, profile_version_id))

    def add_profile_index_version(self, candidate, *, authorization):
        assert isinstance(authorization, KnowledgeBaseProfileIndexAuthorizationBinding)
        version = KnowledgeBaseProfileIndexVersion(
            profile_index_version_id=candidate.profile_index_version_id,
            version=len(self.added) + 1,
            status=candidate.status,
            members=candidate.members,
            artifact_hash=candidate.artifact_hash,
            embedding_fingerprint=candidate.embedding_fingerprint,
            created_at=candidate.created_at,
            ready_at=candidate.ready_at,
            retain_until=candidate.retain_until,
            failure_code=candidate.failure_code,
        )
        self.added.append(version)
        return version


class _Publisher:
    def __init__(self, *, fail: bool = False, member_count: int | None = None) -> None:
        self.fail = fail
        self.member_count = member_count
        self.calls = []
        self.artifacts = {}

    def publish(
        self,
        *,
        profile_index_version_id,
        embedding_fingerprint,
        profiles,
        semantic_records=None,
    ):
        from app.application.knowledge_base.knowledge_base_profile_index_builder import (
            ProfileIndexArtifactMember,
            PublishedProfileIndexArtifact,
        )

        self.calls.append(
            (profile_index_version_id, embedding_fingerprint, profiles, semantic_records)
        )
        if self.fail:
            raise RuntimeError("provider payload and secret must not escape")
        artifact = PublishedProfileIndexArtifact(
            artifact_hash=HASH_A,
            embedded_member_count=(
                len(profiles) if self.member_count is None else self.member_count
            ),
            members=tuple(
                ProfileIndexArtifactMember(
                    kb_id=item.kb_id,
                    profile_version_id=item.profile_version_id,
                    profile_hash=item.profile_hash,
                )
                for item in profiles
            ),
            embedding_fingerprint=embedding_fingerprint,
            backend_ref="private://profile-index/candidate",
        )
        self.artifacts[profile_index_version_id] = artifact
        return artifact

    def inspect(self, *, profile_index_version_id):
        return self.artifacts[profile_index_version_id]


def _profile(kb_id: str, profile_id: str) -> KnowledgeBaseProfileVersion:
    return KnowledgeBaseProfileVersion(
        profile_version_id=profile_id,
        kb_id=kb_id,
        version=1,
        name=f"{kb_id} approved profile",
        description="Human-approved routing profile.",
        routing_terms=("policy",),
        business_domains=("governance",),
        entity_types=("document",),
        approved_by="owner-1",
        approved_at=NOW - timedelta(hours=1),
        retain_until=RETAIN,
    )


def test_profile_artifact_store_preserves_unicode_knowledge_base_id(
    tmp_path: Path,
) -> None:
    publisher = FileSystemProfileIndexArtifactStore(tmp_path)
    profile = _profile("知识库", "profile-version-unicode")

    published = publisher.publish(
        profile_index_version_id="profile-index-unicode",
        embedding_fingerprint="embed-v1",
        profiles=(profile,),
    )

    assert published.members[0].kb_id == "知识库"
    assert publisher.inspect(profile_index_version_id="profile-index-unicode") == published


def _build(
    store: _Store,
    publisher: _Publisher,
    *,
    now=NOW,
    members=None,
    embedding_provider=None,
):
    from app.application.knowledge_base.knowledge_base_profile_index_builder import (
        KnowledgeBaseProfileIndexBuilder,
        ProfileIndexBuildRequest,
    )

    builder = KnowledgeBaseProfileIndexBuilder(
        store=store,
        publisher=publisher,
        embedding_provider=embedding_provider,
        now=lambda: now,
    )
    return builder.build(
        ProfileIndexBuildRequest(
            profile_index_version_id="profile-index-1",
            members=members
            or (
                ProfileIndexMember(kb_id="kb-a", profile_version_id="profile-a"),
                ProfileIndexMember(kb_id="kb-b", profile_version_id="profile-b"),
            ),
            embedding_fingerprint="embed-v1",
            started_at=NOW - timedelta(minutes=5),
            retain_until=RETAIN,
        ),
        authorization=AUTHORIZATION,
    )


def test_builder_publishes_exact_approved_composite_members_and_persists_ready() -> None:
    store = _Store([_profile("kb-a", "profile-a"), _profile("kb-b", "profile-b")])
    publisher = _Publisher()

    result = _build(store, publisher)

    assert result.status == "ready"
    assert result.members == (
        ProfileIndexMember(kb_id="kb-a", profile_version_id="profile-a"),
        ProfileIndexMember(kb_id="kb-b", profile_version_id="profile-b"),
    )
    assert result.artifact_hash == HASH_A
    assert store.added == [result]
    assert tuple((item.kb_id, item.profile_version_id) for item in publisher.calls[0][2]) == (
        ("kb-a", "profile-a"),
        ("kb-b", "profile-b"),
    )
    assert "backend_ref" not in result.model_dump()


def test_builder_is_the_only_authority_generating_canonical_text_and_embeddings() -> None:
    class _FakeEmbedding:
        fingerprint = "embed-v1"

        def __init__(self) -> None:
            self.texts: list[str] = []

        def embed_documents(self, texts: list[str]) -> list[list[float]]:
            self.texts = list(texts)
            return [[float(index), 1.0] for index, _text in enumerate(texts, start=1)]

        def embed_query(self, _text: str) -> list[float]:
            raise AssertionError("profile publication must not embed a query")

    profiles = [_profile("kb-a", "profile-a"), _profile("kb-b", "profile-b")]
    store = _Store(profiles)
    publisher = _Publisher()
    embedding = _FakeEmbedding()

    result = _build(store, publisher, embedding_provider=embedding)

    assert result.status == "ready"
    records = publisher.calls[0][3]
    assert records is not None
    assert embedding.texts == [canonical_profile_text(record.document) for record in records]
    assert tuple(record.document.profile_hash for record in records) == tuple(
        profile.profile_hash for profile in profiles
    )
    assert tuple(record.embedding for record in records) == ((1.0, 1.0), (2.0, 1.0))


def test_embedding_policy_denial_does_not_publish_or_persist_failed_candidate():
    denied = EgressPolicyDenied("egress_source_denied")

    class DeniedEmbedding:
        fingerprint = "embed-v1"

        def embed_documents(self, _texts):
            raise denied

    store = _Store([_profile("kb-a", "profile-a"), _profile("kb-b", "profile-b")])
    publisher = _Publisher()
    with pytest.raises(EgressPolicyDenied) as raised:
        _build(store, publisher, embedding_provider=DeniedEmbedding())
    assert raised.value is denied
    assert publisher.calls == []
    assert store.added == []


def test_builder_rejects_missing_or_unapproved_profile_before_publish() -> None:
    store = _Store([_profile("kb-a", "profile-a")])
    publisher = _Publisher()

    with pytest.raises(ValueError, match="PROFILE_VERSION_NOT_APPROVED"):
        _build(store, publisher)

    assert publisher.calls == []
    assert store.added == []

    draft = KnowledgeBaseProfileDraft(
        profile_draft_id="profile-b",
        kb_id="kb-b",
        name="draft",
        description="not approved",
        created_at=NOW,
        created_by="model-suggestion",
    )
    store.profiles[("kb-b", "profile-b")] = draft  # type: ignore[assignment]
    with pytest.raises(ValueError, match="PROFILE_VERSION_NOT_APPROVED"):
        _build(store, publisher)
    assert publisher.calls == []


def test_partial_embedding_marks_candidate_failed_with_sanitized_code() -> None:
    store = _Store([_profile("kb-a", "profile-a"), _profile("kb-b", "profile-b")])
    publisher = _Publisher(member_count=1)

    result = _build(store, publisher)

    assert result.status == "failed"
    assert result.failure_code == "PROFILE_INDEX_EMBEDDING_INCOMPLETE"
    assert result.artifact_hash is None
    assert store.added == [result]
    assert "secret" not in result.model_dump_json()


def test_provider_failure_and_deadline_failure_are_failed_candidates() -> None:
    store = _Store([_profile("kb-a", "profile-a"), _profile("kb-b", "profile-b")])

    provider_failure = _build(store, _Publisher(fail=True))
    assert provider_failure.status == "failed"
    assert provider_failure.failure_code == "PROFILE_INDEX_BUILD_FAILED"

    deadline_store = _Store([_profile("kb-a", "profile-a"), _profile("kb-b", "profile-b")])
    deadline_failure = _build(
        deadline_store,
        _Publisher(),
        now=NOW + timedelta(hours=4, seconds=1),
    )
    assert deadline_failure.status == "failed"
    assert deadline_failure.failure_code == "PROFILE_INDEX_BUILD_DEADLINE_EXCEEDED"


def test_members_must_be_sorted_unique_and_retain_until_covers_ready_time() -> None:
    store = _Store([_profile("kb-a", "profile-a"), _profile("kb-b", "profile-b")])
    publisher = _Publisher()
    unsorted = (
        ProfileIndexMember(kb_id="kb-b", profile_version_id="profile-b"),
        ProfileIndexMember(kb_id="kb-a", profile_version_id="profile-a"),
    )

    with pytest.raises(ValueError, match="sorted and unique"):
        _build(store, publisher, members=unsorted)

    with pytest.raises(ValueError, match="retain_until"):
        from app.application.knowledge_base.knowledge_base_profile_index_builder import (
            KnowledgeBaseProfileIndexBuilder,
            ProfileIndexBuildRequest,
        )

        KnowledgeBaseProfileIndexBuilder(
            store=store,
            publisher=publisher,
            now=lambda: NOW,
        ).build(
            ProfileIndexBuildRequest(
                profile_index_version_id="profile-index-2",
                members=(ProfileIndexMember(kb_id="kb-a", profile_version_id="profile-a"),),
                embedding_fingerprint="embed-v1",
                started_at=NOW,
                retain_until=NOW - timedelta(seconds=1),
            ),
            authorization=AUTHORIZATION,
        )


def test_ready_replay_is_reinspected_without_republishing() -> None:
    store = _Store([_profile("kb-a", "profile-a"), _profile("kb-b", "profile-b")])
    publisher = _Publisher()
    first = _build(store, publisher)

    replay = _build(store, publisher)

    assert replay == first
    assert len(publisher.calls) == 1
    assert store.added == [first]


def test_reread_drift_marks_candidate_failed() -> None:
    class _DriftPublisher(_Publisher):
        def inspect(self, *, profile_index_version_id):
            artifact = super().inspect(profile_index_version_id=profile_index_version_id)
            return artifact.__class__(
                artifact_hash="b" * 64,
                embedded_member_count=artifact.embedded_member_count,
                members=artifact.members,
                embedding_fingerprint=artifact.embedding_fingerprint,
                backend_ref=artifact.backend_ref,
            )

    store = _Store([_profile("kb-a", "profile-a"), _profile("kb-b", "profile-b")])
    result = _build(store, _DriftPublisher())

    assert result.status == "failed"
    assert result.failure_code == "PROFILE_INDEX_ARTIFACT_DRIFT"


def test_reread_embedding_fingerprint_drift_marks_candidate_failed() -> None:
    class _DriftPublisher(_Publisher):
        def inspect(self, *, profile_index_version_id):
            artifact = super().inspect(profile_index_version_id=profile_index_version_id)
            return artifact.__class__(
                artifact_hash=artifact.artifact_hash,
                embedded_member_count=artifact.embedded_member_count,
                members=artifact.members,
                embedding_fingerprint="embed-drifted",
                backend_ref=artifact.backend_ref,
            )

    store = _Store([_profile("kb-a", "profile-a"), _profile("kb-b", "profile-b")])
    result = _build(store, _DriftPublisher())

    assert result.status == "failed"
    assert result.failure_code == "PROFILE_INDEX_ARTIFACT_DRIFT"


class _AllowOperations:
    def __init__(self) -> None:
        self.kb_ids: list[str | None] = []

    def assert_can_operate(self, *, actor_id: str, role: object, kb_id: str | None) -> None:
        assert actor_id == "admin-1" and role == "admin"
        self.kb_ids.append(kb_id)


class _NoopReleaseService:
    pass


class _NoopReleaseValidator:
    def validate(self, _release: object) -> object:
        return object()


class _ExactCandidateArtifacts:
    def __init__(self, lineage: dict[str, object]) -> None:
        content = lineage["content"]
        document_index = lineage["document_index"]
        table_index = lineage["table_index"]
        self.document = DocumentIndexArtifactInspectionV1(
            kb_id=content.kb_id,
            content_version_id=content.content_version_id,
            content_manifest_hash=content.manifest_hash,
            artifact_hash=document_index.artifact_hash,
            chunk_count=document_index.chunk_count,
            embedded_chunk_count=document_index.chunk_count,
            document_ids=("doc-1",),
            chunk_ids=("chunk-1", "chunk-2", "chunk-3", "chunk-4"),
            unknown_document_ids=(),
            smoke_document_ids=("doc-1",),
        )
        self.table = TableFactIndexArtifactInspectionV1(
            kb_id=content.kb_id,
            content_version_id=content.content_version_id,
            content_manifest_hash=content.manifest_hash,
            artifact_hash=table_index.artifact_hash,
            fact_count=table_index.fact_count,
            document_ids=("doc-1",),
            unknown_document_ids=(),
        )

    def get_document_index_artifact(self, _kb_id: str, _version_id: str):
        return self.document

    def get_table_fact_index_artifact(self, _kb_id: str, _version_id: str):
        return self.table


def test_sqlite_operations_build_survives_restart_and_release_validation_without_activation(
    tmp_path: Path,
) -> None:
    database_url = f"sqlite:///{(tmp_path / 'profile-build.db').as_posix()}"
    engine = make_engine(database_url)
    init_db(engine)
    sessions = make_session_factory(engine)
    registry = SqliteKnowledgeRegistry(sessions)
    identities = IdentityStore(sessions)
    lineage = _lineage("kb-1")
    lineage_time = lineage["profile_index"].created_at
    admin = create_formal_actor(
        sessions=sessions,
        identities=identities,
        username="profile-admin",
        formal_role_key="admin",
        department="operations",
        now=lineage_time,
    )
    auth_session = identities.create_session(
        user_id=admin.actor_id,
        token_hash="c" * 64,
        expires_at=lineage_time + timedelta(hours=2),
        now=lineage_time,
    )
    registry.create("kb-1", "One", owner_actor_id=admin.actor_id)
    store = SqliteKnowledgeBaseVersionStore(sessions, clock=lambda: lineage_time)
    for method_name, key in (
        ("add_document", "document"),
        ("add_revision", "revision"),
        ("add_content_version", "content"),
        ("add_document_index_version", "document_index"),
        ("add_table_fact_index_version", "table_index"),
        ("add_profile_draft", "profile_draft"),
        ("add_profile_version", "profile"),
    ):
        getattr(store, method_name)("kb-1", lineage[key])
    artifact_root = tmp_path / "artifacts"
    publisher = FileSystemProfileIndexArtifactStore(artifact_root)
    builder = KnowledgeBaseProfileIndexBuilder(
        store=store,
        publisher=publisher,
        now=lambda: lineage["profile_index"].ready_at,
    )
    authorizer = _AllowOperations()
    profile_authorizer = RegistryIdentityKnowledgeBaseReleaseAuthorizer(
        registry=registry,
        identities=identities,
        clock=lambda: lineage["profile_index"].created_at,
    )
    operations = KnowledgeBaseOperationsService(
        change_store=object(),
        release_store=store,
        release_service=_NoopReleaseService(),
        release_validator=_NoopReleaseValidator(),
        authorizer=authorizer,
        profile_index_builder=builder,
        profile_index_authorizer=profile_authorizer,
        profile_index_embedding_fingerprint="embedding-v1",
        clock=lambda: lineage["profile_index"].created_at,
        id_factory=lambda: "1",
    )
    request = KnowledgeBaseProfileIndexBuildOperationRequest(
        members=lineage["profile_index"].members,
        model_access_snapshot_id="snapshot-1",
        network_mode="connected",
    )

    built = operations.build_profile_index(
        request,
        actor_id=admin.actor_id,
        role=admin,
        credential_kind="auth_session",
        auth_session_id=auth_session.session_id,
    )

    assert built.status == "ready"
    assert authorizer.kb_ids == []
    assert built.profile_index_version_id == "profile-index-1"
    assert built.version == 1
    assert built.embedding_fingerprint == "embedding-v1"
    assert built.created_at == lineage["profile_index"].created_at
    with sessions() as session:
        kb = session.get(KnowledgeBaseRow, "kb-1")
        assert kb.active_release_id is None and kb.row_version == 0

    restart_engine = make_engine(database_url)
    restart_store = SqliteKnowledgeBaseVersionStore(make_session_factory(restart_engine))
    inspected = FileSystemProfileIndexArtifactStore(artifact_root).inspect(
        profile_index_version_id="profile-index-1"
    )
    assert restart_store.get_profile_index_version("profile-index-1") == built
    assert inspected.artifact_hash == built.artifact_hash
    release = lineage["release"]
    restart_store.add_release("kb-1", release)
    validator = KnowledgeBaseReleaseValidator(
        store=restart_store,
        artifact_inspector=_ExactCandidateArtifacts(lineage),
        profile_artifact_inspector=FileSystemProfileIndexArtifactStore(artifact_root),
    )

    assert validator.validate(release).profile_index_version == built
    with make_session_factory(restart_engine)() as session:
        kb = session.get(KnowledgeBaseRow, "kb-1")
        assert kb.active_release_id is None and kb.row_version == 0


def test_operations_profile_build_fails_closed_when_builder_dependency_is_missing(
    tmp_path: Path,
) -> None:
    engine = make_engine(f"sqlite:///{(tmp_path / 'profile-unavailable.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    identities = IdentityStore(sessions)
    formal_actor = create_formal_actor(
        sessions=sessions,
        identities=identities,
        username="profile-unavailable-admin",
        formal_role_key="admin",
        now=NOW,
    )
    operations = KnowledgeBaseOperationsService(
        change_store=object(),
        release_store=object(),
        release_service=_NoopReleaseService(),
        release_validator=_NoopReleaseValidator(),
        authorizer=_AllowOperations(),
        profile_index_builder=None,
        id_factory=lambda: "unused",
    )
    request = KnowledgeBaseProfileIndexBuildOperationRequest(
        members=(ProfileIndexMember(kb_id="kb-1", profile_version_id="profile-1"),),
        model_access_snapshot_id="snapshot-1",
        network_mode="connected",
    )

    with pytest.raises(KnowledgeBaseOperationsError) as captured:
        operations.build_profile_index(
            request,
            actor_id=formal_actor.actor_id,
            role=formal_actor,
            credential_kind="auth_session",
            auth_session_id="session-admin",
        )

    assert captured.value.code == "KNOWLEDGE_BASE_OPERATION_UNAVAILABLE"


class _NeverBuilder:
    def build(self, *_args: object, **_kwargs: object) -> object:
        raise AssertionError("unauthorized owner must not reach the builder")


def test_profile_build_rejects_ordinary_kb_owner_before_global_namespace_write(
    tmp_path: Path,
) -> None:
    engine = make_engine(f"sqlite:///{(tmp_path / 'profile-owner.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    registry = SqliteKnowledgeRegistry(sessions)
    identities = IdentityStore(sessions)
    owner = create_formal_actor(
        sessions=sessions,
        identities=identities,
        username="profile-owner",
        formal_role_key="analyst",
        now=NOW,
    )
    auth_session = identities.create_session(
        user_id=owner.actor_id,
        token_hash="d" * 64,
        expires_at=NOW + timedelta(hours=1),
        now=NOW,
    )
    registry.create("kb-1", "One", owner_actor_id=owner.actor_id)
    operations = KnowledgeBaseOperationsService(
        change_store=object(),
        release_store=object(),
        release_service=_NoopReleaseService(),
        release_validator=_NoopReleaseValidator(),
        authorizer=_AllowOperations(),
        profile_index_builder=_NeverBuilder(),
        profile_index_authorizer=RegistryIdentityKnowledgeBaseReleaseAuthorizer(
            registry=registry,
            identities=identities,
            clock=lambda: NOW,
        ),
        profile_index_embedding_fingerprint="server-fingerprint",
        clock=lambda: NOW,
        id_factory=lambda: "server-id",
    )

    with pytest.raises(KnowledgeBaseOperationsError) as captured:
        operations.build_profile_index(
            KnowledgeBaseProfileIndexBuildOperationRequest(
                members=(ProfileIndexMember(kb_id="kb-1", profile_version_id="profile-1"),),
                model_access_snapshot_id="snapshot-1",
                network_mode="connected",
            ),
            actor_id=owner.actor_id,
            role=owner,
            credential_kind="auth_session",
            auth_session_id=auth_session.session_id,
        )

    assert captured.value.code == "KNOWLEDGE_BASE_OPERATION_FORBIDDEN"


@pytest.mark.parametrize("drift", ["deactivate", "revoke_session"])
def test_profile_build_reauthorizes_after_artifact_publish_and_keeps_database_empty(
    tmp_path: Path,
    drift: str,
) -> None:
    engine = make_engine(f"sqlite:///{(tmp_path / f'profile-drift-{drift}.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    identities = IdentityStore(sessions)
    registry = SqliteKnowledgeRegistry(sessions)
    admin = create_formal_actor(
        sessions=sessions,
        identities=identities,
        username=f"admin-{drift}",
        formal_role_key="admin",
        now=NOW,
    )
    auth_session = identities.create_session(
        user_id=admin.actor_id,
        token_hash=("e" if drift == "deactivate" else "f") * 64,
        expires_at=NOW + timedelta(hours=1),
        now=NOW,
    )
    create_formal_actor(
        sessions=sessions,
        identities=identities,
        username=f"admin-anchor-{drift}",
        formal_role_key="admin",
        now=NOW,
    )
    registry.create("kb-1", "One", owner_actor_id=admin.actor_id)
    store = SqliteKnowledgeBaseVersionStore(sessions, clock=lambda: NOW)
    profile = _profile("kb-1", "profile-1")
    store.add_profile_version("kb-1", profile)

    class _MutatingPublisher(FileSystemProfileIndexArtifactStore):
        def publish(self, **values: object):
            artifact = super().publish(**values)
            if drift == "deactivate":
                identities.update_user(admin.actor_id, is_active=False, now=NOW)
            else:
                identities.revoke_session(auth_session.session_id, now=NOW)
            return artifact

    artifact_root = tmp_path / "drift-artifacts"
    builder = KnowledgeBaseProfileIndexBuilder(
        store=store,
        publisher=_MutatingPublisher(artifact_root),
        now=lambda: NOW + timedelta(minutes=1),
    )
    operations = KnowledgeBaseOperationsService(
        change_store=object(),
        release_store=store,
        release_service=_NoopReleaseService(),
        release_validator=_NoopReleaseValidator(),
        authorizer=_AllowOperations(),
        profile_index_builder=builder,
        profile_index_authorizer=RegistryIdentityKnowledgeBaseReleaseAuthorizer(
            registry=registry,
            identities=identities,
            clock=lambda: NOW,
        ),
        profile_index_embedding_fingerprint="server-fingerprint",
        clock=lambda: NOW,
        id_factory=lambda: "drift",
    )

    with pytest.raises(KnowledgeBaseOperationsError) as captured:
        operations.build_profile_index(
            KnowledgeBaseProfileIndexBuildOperationRequest(
                members=(ProfileIndexMember(kb_id="kb-1", profile_version_id="profile-1"),),
                model_access_snapshot_id="snapshot-1",
                network_mode="connected",
            ),
            actor_id=admin.actor_id,
            role=admin,
            credential_kind="auth_session",
            auth_session_id=auth_session.session_id,
        )

    assert captured.value.code == "KNOWLEDGE_BASE_OPERATION_FORBIDDEN"
    with sessions() as session:
        assert (
            session.scalar(select(func.count()).select_from(KnowledgeBaseProfileIndexVersionRow))
            == 0
        )
    assert (artifact_root / "profile" / "profile-index-drift.json").is_file()


@pytest.mark.parametrize("drift", ["deactivate", "revoke_session"])
def test_profile_build_revalidates_inside_write_after_pre_persist_check(
    tmp_path: Path,
    drift: str,
) -> None:
    engine = make_engine(f"sqlite:///{(tmp_path / f'profile-write-race-{drift}.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    identities = IdentityStore(sessions)
    registry = SqliteKnowledgeRegistry(sessions)
    admin = create_formal_actor(
        sessions=sessions,
        identities=identities,
        username=f"write-race-admin-{drift}",
        formal_role_key="admin",
        now=NOW,
    )
    auth_session = identities.create_session(
        user_id=admin.actor_id,
        token_hash=("1" if drift == "deactivate" else "2") * 64,
        expires_at=NOW + timedelta(hours=1),
        now=NOW,
    )
    create_formal_actor(
        sessions=sessions,
        identities=identities,
        username=f"write-race-anchor-{drift}",
        formal_role_key="admin",
        now=NOW,
    )
    registry.create("kb-1", "One", owner_actor_id=admin.actor_id)
    store = SqliteKnowledgeBaseVersionStore(sessions, clock=lambda: NOW)
    store.add_profile_version("kb-1", _profile("kb-1", "profile-1"))
    delegate = RegistryIdentityKnowledgeBaseReleaseAuthorizer(
        registry=registry,
        identities=identities,
        clock=lambda: NOW,
    )

    class _MutateAfterSecondAuthorization:
        calls = 0

        def assert_can_build_profile_index(self, **values: object):
            authorization = delegate.assert_can_build_profile_index(**values)
            self.calls += 1
            if self.calls == 2:
                if drift == "deactivate":
                    identities.update_user(admin.actor_id, is_active=False, now=NOW)
                else:
                    identities.revoke_session(auth_session.session_id, now=NOW)
            return authorization

    artifact_root = tmp_path / "write-race-artifacts"
    operations = KnowledgeBaseOperationsService(
        change_store=object(),
        release_store=store,
        release_service=_NoopReleaseService(),
        release_validator=_NoopReleaseValidator(),
        authorizer=_AllowOperations(),
        profile_index_builder=KnowledgeBaseProfileIndexBuilder(
            store=store,
            publisher=FileSystemProfileIndexArtifactStore(artifact_root),
            now=lambda: NOW + timedelta(minutes=1),
        ),
        profile_index_authorizer=_MutateAfterSecondAuthorization(),
        profile_index_embedding_fingerprint="server-fingerprint",
        clock=lambda: NOW,
        id_factory=lambda: "write-race",
    )

    with pytest.raises(KnowledgeBaseOperationsError) as captured:
        operations.build_profile_index(
            KnowledgeBaseProfileIndexBuildOperationRequest(
                members=(ProfileIndexMember(kb_id="kb-1", profile_version_id="profile-1"),),
                model_access_snapshot_id="snapshot-1",
                network_mode="connected",
            ),
            actor_id=admin.actor_id,
            role=admin,
            credential_kind="auth_session",
            auth_session_id=auth_session.session_id,
        )

    assert captured.value.code == "KNOWLEDGE_BASE_OPERATION_FORBIDDEN"
    with sessions() as session:
        assert (
            session.scalar(select(func.count()).select_from(KnowledgeBaseProfileIndexVersionRow))
            == 0
        )
    assert (artifact_root / "profile" / "profile-index-write-race.json").is_file()
