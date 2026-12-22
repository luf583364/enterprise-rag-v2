"""First publish must cross the real profile-index factory, not a fake builder."""

from __future__ import annotations

from datetime import timedelta
from dataclasses import replace
from types import MethodType, SimpleNamespace

import pytest

from app.application.knowledge_base.knowledge_base_operations_service import (
    KnowledgeBaseOperationsService,
    KnowledgeBasePublishOperationRequest,
)
from app.application.knowledge_base.knowledge_base_operations_service import (
    KnowledgeBaseProfileIndexBuildOperationRequest,
)
from app.application.knowledge_base.knowledge_base_profile_model_scope import (
    FrozenSnapshotProfileIndexBuilderFactory,
)
from app.domain.identity.models import StoredSession
from app.domain.knowledge_base.documents import KnowledgeBaseDocument, DocumentRevision
from app.domain.knowledge_base.releases import (
    KnowledgeBaseProfileIndexAuthorizationBinding,
    ProfileIndexFirstReleaseSource,
    ProfileIndexMember,
)
from app.domain.knowledge_base.errors import KnowledgeBaseOperationsError
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.model_access.embedding_snapshots import ModelAccessEmbeddingSnapshotBindingV1
from app.domain.network_policy.contracts import ScopedEgressGrantV1
from app.infrastructure.persistence.sqlite_network_policy_store import NetworkPolicyScope
from app.tests.test_knowledge_base_profile_index_builder import _Store, _Publisher
from app.tests.test_knowledge_base_model_task_scope import _binding, _Provider
from app.tests.test_knowledge_base_publish_workflow import (
    _first_release_harness,
    _profile,
    ADMIN_AUTHORIZATION,
    NOW,
    LATER,
    _release,
)


def _setup():
    service = _first_release_harness()
    profile = service.publish_profile_version()
    versions = _Store([profile])
    versions.content = service.content
    versions.document = KnowledgeBaseDocument(document_id="doc-a", kb_id="kb-a", created_at=NOW)
    versions.revision = DocumentRevision(
        revision_id="revision-1",
        document_id="doc-a",
        kb_id="kb-a",
        revision_number=1,
        content_hash="a" * 64,
        byte_size=50,
        media_type="text/plain",
        storage_ref="synthetic.txt",
        created_at=NOW,
        retain_until=LATER,
    )
    versions.get_content_version = lambda kb, content: (
        versions.content if content == versions.content.content_version_id else None
    )
    versions.get_document = lambda kb, document: versions.document
    versions.get_revision = lambda kb, revision: versions.revision
    versions.get_release = lambda kb, release: service.active_release
    policy_binding = _binding().model_copy(update={"model_access_release_id": "model-snapshot-1"})
    state = SimpleNamespace(
        grant=ScopedEgressGrantV1(
            source_kind="document",
            source_id="doc-a",
            source_version="revision-1",
            content_hash="a" * 64,
            destination_id=policy_binding.destination_id,
            destination_revision=policy_binding.destination_revision,
            purpose="embedding",
            reason="synthetic test",
            grant_id="grant-1",
            status="ACTIVE",
            revision=1,
            approved_by="admin-1",
            approved_at=NOW - timedelta(minutes=1),
            workspace_id="workspace-1",
            data_profile_version="profile-1",
        ),
        actor=replace(
            ADMIN_AUTHORIZATION,
            capability_keys=(ADMIN_AUTHORIZATION.capability_keys | {"network.external_model.use"}),
        ),
        session=StoredSession(
            session_id="session-admin",
            user_id="admin-1",
            created_at=NOW - timedelta(minutes=1),
            expires_at=NOW + timedelta(hours=1),
            revoked_at=None,
        ),
        decisions=[],
    )

    def record(scope, decision, **metadata):
        state.decisions.append(decision)
        return decision

    snapshot = SimpleNamespace(
        binding=ModelAccessEmbeddingSnapshotBindingV1(
            model_access_snapshot_id="model-snapshot-1",
            network_mode="connected",
            model_entry_id="embedding-1",
            model_revision=3,
            embedding_fingerprint="candidate-embedding",
        ),
        policy_binding=policy_binding,
        provider=lambda authorize: _Provider(authorize),
    )
    factory = FrozenSnapshotProfileIndexBuilderFactory(
        version_store=versions,
        registry=SimpleNamespace(get=lambda kb: service.knowledge_base),
        publisher=_Publisher(),
        snapshot_resolver=SimpleNamespace(resolve=lambda *args: snapshot),
        network_policy_store=SimpleNamespace(
            get_state=lambda scope: {"revision": 1},
            list_grants=lambda *args, **kwargs: {"items": (state.grant,), "next_cursor": None},
            record_decision=record,
        ),
        network_policy_scope=NetworkPolicyScope("workspace-1", "profile-1"),
        current_actor=lambda actor: state.actor,
        current_auth_session=lambda session: state.session,
        clock=lambda: NOW,
    )
    service._profile_index_builder = None
    service._profile_index_builder_factory = factory
    service._profile_index_embedding_fingerprint = None
    service._profile_index_authorizer = SimpleNamespace(
        assert_can_build_profile_index=lambda **kwargs: (
            KnowledgeBaseProfileIndexAuthorizationBinding(
                actor_id="admin-1",
                action="build_profile_index",
                credential_kind="auth_session",
                auth_session_id="session-admin",
            )
        )
    )
    service._ids = lambda: "synthetic-new"
    service.build_profile_index = MethodType(
        KnowledgeBaseOperationsService.build_profile_index, service
    )
    return service, versions, state, factory


def _publish(service):
    return service.publish_pending_content(
        KnowledgeBasePublishOperationRequest(
            kb_id="kb-a",
            expected_active_release_id=None,
            expected_row_version=0,
            expected_content_version_id=service.content.content_version_id,
            expected_content_manifest_hash=service.content.manifest_hash,
            model_access_snapshot_id="model-snapshot-1",
            network_mode="connected",
            reason="synthetic first release",
            first_release_profile=_profile(),
        ),
        actor_id="admin-1",
        role=ADMIN_AUTHORIZATION,
        credential_kind="auth_session",
        auth_session_id="session-admin",
    )


def _update_fixture():
    service, versions, state, factory = _setup()
    service.active_release = _release(release_id="release-1", content_version_id="content-1")
    service.knowledge_base = service.knowledge_base.model_copy(
        update={
            "active_release_id": "release-1",
            "migration_state": "release_v1",
        }
    )
    versions.profiles["kb-a", "profile-2"] = versions.profiles["kb-a", "profile-1"].model_copy(
        update={"profile_version_id": "profile-2", "version": 2, "description": "Approved update"}
    )
    expected = dict(
        expected_active_release_id="release-1",
        expected_row_version=0,
        expected_content_version_id="content-1",
        expected_content_manifest_hash=service.content.manifest_hash,
    )

    def build(update):
        request = KnowledgeBaseProfileIndexBuildOperationRequest(
            members=(ProfileIndexMember(kb_id="kb-a", profile_version_id="profile-2"),),
            model_access_snapshot_id="model-snapshot-1",
            network_mode="connected",
            profile_update=update,
        )
        return service.build_profile_index(
            request,
            actor_id="admin-1",
            role=state.actor,
            credential_kind="auth_session",
            auth_session_id="session-admin",
        )

    return service, versions, state, factory, expected, build


def test_profile_only_update_is_explicit_and_does_not_switch_release():
    service, versions, state, _, expected, build = _update_fixture()
    with pytest.raises(KnowledgeBaseOperationsError):
        build(None)
    assert not state.decisions and not versions.added
    index = build(expected)
    assert index.status == "ready" and index.members[0].profile_version_id == "profile-2"
    assert state.decisions and all(item.outcome == "allow" for item in state.decisions)
    assert service.active_release.profile_version_id == "profile-1"


@pytest.mark.parametrize(
    "change",
    [
        {"expected_active_release_id": "release-2"},
        {"expected_row_version": 1},
        {"expected_content_version_id": "content-2"},
        {"expected_content_manifest_hash": "b" * 64},
    ],
)
def test_profile_update_drift_before_egress(change):
    _, versions, state, _, expected, build = _update_fixture()
    with pytest.raises(KnowledgeBaseOperationsError, match="KNOWLEDGE_BASE_WORKFLOW_CONFLICT"):
        build(expected | change)
    assert not state.decisions and not versions.added


@pytest.mark.parametrize("drift", ["release", "profile", "grant", "head", "session"])
def test_profile_update_rechecks_both_versions_and_permissions_before_persist(drift):
    service, versions, state, factory, expected, build = _update_fixture()
    publish = factory._publisher.publish

    def change_after_publish(**kwargs):
        artifact = publish(**kwargs)
        if drift == "release":
            service.active_release = service.active_release.model_copy(
                update={"profile_version_id": "other"}
            )
        elif drift == "profile":
            del versions.profiles["kb-a", "profile-2"]
        elif drift == "grant":
            state.grant = state.grant.model_copy(update={"status": "REVOKED", "revoked_at": NOW})
        elif drift == "head":
            service.knowledge_base.row_version += 1
        else:
            state.session = replace(state.session, revoked_at=NOW)
        return artifact

    factory._publisher.publish = change_after_publish
    with pytest.raises(KnowledgeBaseOperationsError) as error:
        build(expected)
    assert isinstance(error.value.__cause__, EgressPolicyDenied)
    assert not versions.added


def test_first_publish_crosses_real_profile_factory_without_active_release():
    service, versions, state, _ = _setup()
    result = _publish(service)
    assert result.activation_event.resulting_row_version == 1
    assert len(versions.added) == 1 and versions.added[0].status == "ready"
    assert state.decisions and all(item.outcome == "allow" for item in state.decisions)


def _create_runtime(service, versions, factory, *, first=True, changes=None):
    profile = versions.get_profile_version("kb-a", "profile-1")
    source = ProfileIndexFirstReleaseSource(
        kb_id="kb-a",
        profile_version_id="profile-1",
        profile_hash=profile.profile_hash,
        content_version_id=service.content.content_version_id,
        content_manifest_hash=service.content.manifest_hash,
        expected_row_version=0,
    ).model_copy(update=changes or {})
    return factory.create(
        model_access_snapshot_id="model-snapshot-1",
        network_mode="connected",
        members=(ProfileIndexMember(kb_id="kb-a", profile_version_id="profile-1"),),
        authorization=KnowledgeBaseProfileIndexAuthorizationBinding(
            actor_id="admin-1",
            action="build_profile_index",
            credential_kind="auth_session",
            auth_session_id="session-admin",
        ),
        **({"first_release_source": source} if first else {}),
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"content_manifest_hash": "b" * 64},
        {"profile_hash": "b" * 64},
        {"content_version_id": "other-content"},
        {"expected_row_version": 1},
        {"kb_id": "other-kb"},
    ],
)
def test_first_publish_source_binding_rejects_drift_before_embedding(changes):
    service, versions, state, factory = _setup()
    with pytest.raises(EgressPolicyDenied, match="source_version_changed"):
        _create_runtime(service, versions, factory, changes=changes)
    assert state.decisions == [] and versions.added == []


def test_first_release_requires_explicit_workflow_binding_and_active_rebuild_is_unchanged():
    service, versions, _, factory = _setup()
    with pytest.raises(EgressPolicyDenied, match="source_version_changed"):
        _create_runtime(service, versions, factory, first=False)
    service.active_release = _release(release_id="release-1", content_version_id="content-1")
    service.knowledge_base = service.knowledge_base.model_copy(
        update={
            "active_release_id": "release-1",
            "migration_state": "release_v1",
        }
    )
    _create_runtime(service, versions, factory, first=False).revalidate()
    with pytest.raises(EgressPolicyDenied, match="source_version_changed"):
        _create_runtime(service, versions, factory)


@pytest.mark.parametrize(
    "drift, expected",
    [
        ("head", "source_version_changed"),
        ("profile", "source_version_changed"),
        ("document_disabled", "source_version_changed"),
        ("revision", "source_version_changed"),
        ("grant", "egress_source_denied"),
        ("session", "network_permission_denied"),
        ("capability", "network_permission_denied"),
    ],
)
def test_first_publish_revalidates_source_permission_and_head_before_persist(drift, expected):
    service, versions, state, factory = _setup()
    publish = factory._publisher.publish

    def publish_then_change(**kwargs):
        artifact = publish(**kwargs)
        if drift == "head":
            service.knowledge_base.row_version += 1
        elif drift == "profile":
            key = ("kb-a", "profile-1")
            versions.profiles[key] = versions.profiles[key].model_copy(
                update={"description": "changed"}
            )
        elif drift == "document_disabled":
            versions.document = versions.document.model_copy(update={"emergency_disabled": True})
        elif drift == "revision":
            versions.revision = versions.revision.model_copy(update={"content_hash": "b" * 64})
        elif drift == "grant":
            state.grant = state.grant.model_copy(update={"status": "REVOKED", "revoked_at": NOW})
        elif drift == "session":
            state.session = replace(state.session, revoked_at=NOW)
        else:
            state.actor = replace(state.actor, capability_keys=frozenset())
        return artifact

    factory._publisher.publish = publish_then_change
    with pytest.raises(KnowledgeBaseOperationsError) as error:
        _publish(service)
    assert isinstance(error.value.__cause__, EgressPolicyDenied)
    assert str(error.value.__cause__) == expected
    assert versions.added == []
    assert "activate" not in service.calls
