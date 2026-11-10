from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.application.knowledge_base.knowledge_base_operations_service import (
    CreateKnowledgeBaseProfileDraftRequest,
    KnowledgeBaseCandidateIndexBuildOperationRequest,
    KnowledgeBaseOperationsService,
    KnowledgeBaseProfileVersionPublishRequest,
    KnowledgeBaseReleaseBuildOperationRequest,
)
from app.application.ingestion.index_rebuild_service import KnowledgeBaseCandidateIndexBuildResult
from app.application.access.effective_capability_service import AuthorizationContext
from app.domain.authorization.capabilities import capabilities_for_roles
from app.domain.identity.models import UserStatus
from app.domain.knowledge_base.documents import KnowledgeBaseContentVersion
from app.domain.knowledge_base.errors import KnowledgeBaseOperationsError
from app.domain.knowledge_base.releases import (
    KnowledgeBaseProfileDraft,
    KnowledgeBaseProfileIndexVersion,
    KnowledgeBaseProfileVersion,
    KnowledgeBaseRelease,
    KnowledgeBaseWorkflowAuthorizationBinding,
)
from app.domain.knowledge_base.index_registry import (
    DocumentIndexArtifactInspectionV1,
    KnowledgeBaseDocumentIndexVersion,
    KnowledgeBaseTableFactIndexVersion,
    TableFactIndexArtifactInspectionV1,
)
from app.domain.knowledge_base.registry import KnowledgeBase
from app.domain.query_routing.hashing import canonical_sha256


NOW = datetime(2026, 8, 17, 9, tzinfo=UTC)
RETAIN = NOW + timedelta(days=361)
ADMIN = {
    "actor_id": "admin-1",
    "role": AuthorizationContext(
        actor_id="admin-1",
        actor_username="admin-1",
        user_status=UserStatus.ACTIVE,
        role_keys=("admin",),
        capability_keys=capabilities_for_roles(("admin",)),
        authorization_revision=1,
        credential_kind="auth_session",
    ),
    "credential_kind": "auth_session",
    "auth_session_id": "session-admin",
}


class _NoopChanges:
    pass


class _NoopSwitch:
    pass


class _NoopValidator:
    def validate(self, release: KnowledgeBaseRelease) -> object:
        return SimpleNamespace(release_id=release.release_id)


class _AllowOperations:
    def assert_can_operate(
        self,
        *,
        authorization: AuthorizationContext,
        kb_id: str | None,
        required_capability: str,
    ) -> None:
        assert authorization.actor_id == "admin-1"
        assert authorization.has_capability(required_capability)


class _AllowWorkflow:
    def authorize_workflow(self, **kwargs: object) -> object:
        return KnowledgeBaseWorkflowAuthorizationBinding(
            actor_id=kwargs["actor_id"],
            kb_id=kwargs["kb_id"],
            action=kwargs["action"],
            credential_kind="auth_session",
            auth_session_id=kwargs["auth_session_id"],
        )


class _Ids:
    def __init__(self) -> None:
        self._value = 0

    def __call__(self) -> str:
        self._value += 1
        return f"id-{self._value}"


class _WorkflowStore:
    def __init__(self) -> None:
        self.drafts: dict[tuple[str, str], KnowledgeBaseProfileDraft] = {}
        self.profiles: dict[tuple[str, str], KnowledgeBaseProfileVersion] = {}
        self.contents: dict[tuple[str, str], KnowledgeBaseContentVersion] = {}
        self.releases: dict[tuple[str, str], KnowledgeBaseRelease] = {}
        self.activation_events: list[object] = []
        self.active_release_id: str | None = "release-active"
        self.row_version = 7

    def get_profile_draft(self, kb_id: str, profile_draft_id: str):
        return self.drafts.get((kb_id, profile_draft_id))

    def get_profile_version(self, kb_id: str, profile_version_id: str):
        return self.profiles.get((kb_id, profile_version_id))

    def get_content_version(self, kb_id: str, content_version_id: str):
        return self.contents.get((kb_id, content_version_id))

    def get_release(self, kb_id: str, release_id: str):
        return self.releases.get((kb_id, release_id))

    def list_releases(self, kb_id: str, *, limit: int):
        return tuple(item for (owner, _), item in self.releases.items() if owner == kb_id)[:limit]


class _Registry:
    def __init__(self) -> None:
        self.kb = KnowledgeBase(
            kb_id="kb-a",
            name="KB A",
            owner_actor_id="admin-1",
            collection_name="kb_a",
            active_release_id="release-active",
            row_version=7,
            migration_state="release_v1",
            emergency_disabled=False,
        )

    def get(self, kb_id: str):
        return self.kb if kb_id == "kb-a" else None


class _ProfileWorkflow:
    def __init__(self, store: _WorkflowStore) -> None:
        self._store = store

    def create_profile_draft(
        self,
        kb_id: str,
        *,
        name: str,
        description: str,
        routing_terms: tuple[str, ...],
        business_domains: tuple[str, ...],
        entity_types: tuple[str, ...],
        authorization: object,
        expected_state: object,
    ):
        draft = KnowledgeBaseProfileDraft(
            profile_draft_id="profile-draft-1",
            kb_id=kb_id,
            name=name,
            description=description,
            routing_terms=routing_terms,
            business_domains=business_domains,
            entity_types=entity_types,
            created_at=NOW,
            created_by=authorization.actor_id,
        )
        self._store.drafts[(draft.kb_id, draft.profile_draft_id)] = draft
        return draft

    def publish_profile_version(
        self,
        kb_id: str,
        *,
        profile_draft_id: str,
        expected_profile_draft_hash: str,
        human_confirmed: bool,
        authorization: object,
        expected_state: object,
    ):
        draft = self._store.get_profile_draft(kb_id, profile_draft_id)
        assert draft is not None
        if not human_confirmed or draft.draft_hash != expected_profile_draft_hash:
            raise ValueError("PROFILE_DRAFT_CONFLICT")
        profile = KnowledgeBaseProfileVersion(
            profile_version_id="profile-version-1",
            kb_id=kb_id,
            version=1,
            name=draft.name,
            description=draft.description,
            routing_terms=draft.routing_terms,
            business_domains=draft.business_domains,
            entity_types=draft.entity_types,
            approved_by=authorization.actor_id,
            approved_at=NOW,
            retain_until=RETAIN,
        )
        self._store.profiles[(profile.kb_id, profile.profile_version_id)] = profile
        return profile


class _CandidateBuilder:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def build(self, **kwargs: object) -> KnowledgeBaseCandidateIndexBuildResult:
        self.calls.append(kwargs)
        manifest_hash = kwargs["expected_content_manifest_hash"]
        document_id = "document-index-1"
        table_id = "table-index-1"
        return KnowledgeBaseCandidateIndexBuildResult(
            document_index_version=KnowledgeBaseDocumentIndexVersion(
                document_index_version_id=document_id,
                kb_id=kwargs["kb_id"],
                content_version_id=kwargs["content_version_id"],
                version=1,
                status="ready",
                content_manifest_hash=manifest_hash,
                artifact_hash="1" * 64,
                embedding_fingerprint="embedding-v1",
                chunk_count=0,
                created_at=NOW,
                ready_at=NOW,
                retain_until=RETAIN,
            ),
            table_fact_index_version=KnowledgeBaseTableFactIndexVersion(
                table_fact_index_version_id=table_id,
                kb_id=kwargs["kb_id"],
                content_version_id=kwargs["content_version_id"],
                version=1,
                status="ready",
                content_manifest_hash=manifest_hash,
                artifact_hash="2" * 64,
                fact_count=0,
                created_at=NOW,
                ready_at=NOW,
                retain_until=RETAIN,
            ),
            document_artifact=DocumentIndexArtifactInspectionV1(
                kb_id=kwargs["kb_id"],
                content_version_id=kwargs["content_version_id"],
                content_manifest_hash=manifest_hash,
                artifact_hash="1" * 64,
                chunk_count=0,
                embedded_chunk_count=0,
            ),
            table_fact_artifact=TableFactIndexArtifactInspectionV1(
                kb_id=kwargs["kb_id"],
                content_version_id=kwargs["content_version_id"],
                content_manifest_hash=manifest_hash,
                artifact_hash="2" * 64,
                fact_count=0,
            ),
        )


class _CandidateBuilderFactory:
    def __init__(self, builder: _CandidateBuilder) -> None:
        self.builder = builder
        self.calls: list[tuple[str, str]] = []

    def create(self, *, model_access_snapshot_id: str, network_mode: str):
        self.calls.append((model_access_snapshot_id, network_mode))
        return self.builder


class _ReleaseBuilder:
    def __init__(self, store: _WorkflowStore) -> None:
        self._store = store
        self.calls: list[object] = []

    def build(self, **kwargs: object) -> KnowledgeBaseRelease:
        self.calls.append(kwargs)
        release = KnowledgeBaseRelease(
            release_id="release-candidate-1",
            kb_id=kwargs["kb_id"],
            release_number=1,
            status="ready",
            content_version_id=kwargs["content_version_id"],
            document_index_version_id=kwargs["document_index_version_id"],
            table_fact_index_version_id=kwargs["table_fact_index_version_id"],
            profile_version_id=kwargs["profile_version_id"],
            profile_index_version_id=kwargs["profile_index_version_id"],
            created_at=NOW,
            ready_at=NOW,
            retain_until=RETAIN,
        )
        self._store.releases[(release.kb_id, release.release_id)] = release
        return release


def _service(
    *,
    store: _WorkflowStore | None = None,
    profile_workflow: object | None = None,
    candidate_builder: object | None = None,
    candidate_builder_factory: object | None = None,
    release_builder: object | None = None,
    workflow_authorizer: object | None = None,
) -> KnowledgeBaseOperationsService:
    workflow_store = store or _WorkflowStore()
    return KnowledgeBaseOperationsService(
        change_store=_NoopChanges(),
        release_store=workflow_store,
        release_service=_NoopSwitch(),
        release_validator=_NoopValidator(),
        authorizer=_AllowOperations(),
        workflow_registry=_Registry(),
        workflow_authorizer=workflow_authorizer,
        profile_workflow=profile_workflow,
        candidate_index_builder=candidate_builder,
        candidate_index_builder_factory=candidate_builder_factory,
        release_builder=release_builder,
        candidate_embedding_fingerprint="embedding-v1",
        clock=lambda: NOW,
        id_factory=_Ids(),
    )


def _content() -> KnowledgeBaseContentVersion:
    return KnowledgeBaseContentVersion(
        content_version_id="content-1",
        kb_id="kb-a",
        version=1,
        status="ready",
        manifest=(),
        created_at=NOW,
        retain_until=RETAIN,
    )


def test_workflow_components_are_explicit_and_missing_builders_fail_closed() -> None:
    service = _service(workflow_authorizer=_AllowWorkflow())

    with pytest.raises(KnowledgeBaseOperationsError) as candidate_error:
        service.build_candidate_indexes(
            KnowledgeBaseCandidateIndexBuildOperationRequest(
                kb_id="kb-a",
                content_version_id="content-1",
                expected_content_manifest_hash="0" * 64,
                model_access_snapshot_id="model-snapshot-1",
                network_mode="connected",
                expected_active_release_id="release-active",
                expected_row_version=7,
            ),
            **ADMIN,
        )
    assert candidate_error.value.code == "KNOWLEDGE_BASE_CANDIDATE_INDEX_BUILDER_UNAVAILABLE"

    with pytest.raises(KnowledgeBaseOperationsError) as release_error:
        service.build_release_candidate(
            KnowledgeBaseReleaseBuildOperationRequest(
                kb_id="kb-a",
                content_version_id="content-1",
                document_index_version_id="document-index-1",
                table_fact_index_version_id="table-index-1",
                profile_version_id="profile-1",
                profile_index_version_id="profile-index-1",
                expected_active_release_id="release-active",
                expected_row_version=7,
            ),
            **ADMIN,
        )
    assert release_error.value.code == "KNOWLEDGE_BASE_RELEASE_BUILDER_UNAVAILABLE"


def test_profile_version_can_only_copy_the_exact_human_confirmed_draft() -> None:
    store = _WorkflowStore()
    profile_workflow = _ProfileWorkflow(store)
    service = _service(
        store=store,
        profile_workflow=profile_workflow,
        workflow_authorizer=_AllowWorkflow(),
    )
    created = service.create_profile_draft(
        CreateKnowledgeBaseProfileDraftRequest(
            kb_id="kb-a",
            name="Procurement",
            description="Approved procurement corpus",
            routing_terms=("procurement",),
            business_domains=("supply-chain",),
            entity_types=("supplier",),
            expected_active_release_id="release-active",
            expected_row_version=7,
        ),
        **ADMIN,
    )
    draft_hash = canonical_sha256(created)

    with pytest.raises(KnowledgeBaseOperationsError) as mismatch:
        service.publish_profile_version(
            KnowledgeBaseProfileVersionPublishRequest(
                kb_id="kb-a",
                profile_draft_id=created.profile_draft_id,
                expected_profile_draft_hash="0" * 64,
                confirmation="human_approved",
                expected_active_release_id="release-active",
                expected_row_version=7,
            ),
            **ADMIN,
        )
    assert mismatch.value.code == "KNOWLEDGE_BASE_WORKFLOW_CONFLICT"

    published = service.publish_profile_version(
        KnowledgeBaseProfileVersionPublishRequest(
            kb_id="kb-a",
            profile_draft_id=created.profile_draft_id,
            expected_profile_draft_hash=draft_hash,
            confirmation="human_approved",
            expected_active_release_id="release-active",
            expected_row_version=7,
        ),
        **ADMIN,
    )
    assert published.kb_id == "kb-a"
    assert published.name == created.name
    assert published.routing_terms == created.routing_terms
    assert published.approved_by == "admin-1"


def test_candidate_and_release_builds_use_server_values_and_never_activate() -> None:
    store = _WorkflowStore()
    store.contents[("kb-a", "content-1")] = _content()
    candidate = _CandidateBuilder()
    candidate_factory = _CandidateBuilderFactory(candidate)
    release_builder = _ReleaseBuilder(store)
    service = _service(
        store=store,
        candidate_builder=candidate,
        candidate_builder_factory=candidate_factory,
        release_builder=release_builder,
        workflow_authorizer=_AllowWorkflow(),
    )
    initial_pointer = store.active_release_id
    initial_row_version = store.row_version

    indexes = service.build_candidate_indexes(
        KnowledgeBaseCandidateIndexBuildOperationRequest(
            kb_id="kb-a",
            content_version_id="content-1",
            expected_content_manifest_hash=_content().manifest_hash,
            model_access_snapshot_id="model-snapshot-1",
            network_mode="connected",
            expected_active_release_id="release-active",
            expected_row_version=7,
        ),
        **ADMIN,
    )
    assert indexes.document_index_version.kb_id == "kb-a"
    assert candidate_factory.calls == [("model-snapshot-1", "connected")]
    assert "embedding_fingerprint" not in candidate.calls[0]
    assert "backend_ref" not in repr(indexes)

    release = service.build_release_candidate(
        KnowledgeBaseReleaseBuildOperationRequest(
            kb_id="kb-a",
            content_version_id="content-1",
            document_index_version_id=indexes.document_index_version.document_index_version_id,
            table_fact_index_version_id=(
                indexes.table_fact_index_version.table_fact_index_version_id
            ),
            profile_version_id="profile-1",
            profile_index_version_id="profile-index-1",
            expected_active_release_id="release-active",
            expected_row_version=7,
        ),
        **ADMIN,
    )
    assert release.status == "ready"
    assert store.active_release_id == initial_pointer
    assert store.row_version == initial_row_version
    assert store.activation_events == []
    assert "backend_ref" not in release.model_dump_json()


def test_profile_index_request_remains_logical_and_backend_free() -> None:
    fields = set(KnowledgeBaseProfileIndexVersion.model_fields)
    assert "backend_ref" not in fields
    assert "collection" not in fields
