from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.application.access.effective_capability_service import AuthorizationContext
from app.application.knowledge_base.knowledge_base_model_task_scope import (
    KnowledgeBaseCandidateDocumentModelScopeFactory,
    KnowledgeBaseDocumentModelTaskV1,
    KnowledgeBaseDocumentSourceBindingV1,
)
from app.domain.identity.models import StoredSession, UserStatus
from app.domain.knowledge_base.releases import (
    KnowledgeBaseWorkflowAuthorizationBinding,
    KnowledgeBaseWorkflowExpectedState,
)
from app.domain.network_policy.contracts import (
    EgressDecisionV1,
    PurposeDestinationBindingV1,
    ScopedEgressGrantV1,
    SourceVersionRefV1,
)
from app.domain.network_policy.errors import EgressPolicyDenied
from app.infrastructure.llm.model_runtime_scope import PurposeEmbeddingProxy, PurposeOcrProxy
from app.infrastructure.persistence.sqlite_network_policy_store import NetworkPolicyScope

NOW = datetime(2026, 9, 18, 8, tzinfo=UTC)
HASH = "a" * 64
SCOPE = NetworkPolicyScope("workspace-1", "profile-1")


class _Provider:
    fingerprint = "candidate-embedding"

    def __init__(self, authorize):
        self.authorize = authorize

    def embed_documents(self, texts):
        self.authorize(str(texts))
        return [[1.0] for _ in texts]

    def embed_query(self, text):
        return self.embed_documents([text])[0]


class _OcrProvider:
    name = "candidate-ocr"

    def __init__(self, authorize):
        self.authorize = authorize

    def recognize(self, _path, *, content_type, lang="ch", pages=None):
        del content_type, lang, pages
        self.authorize(
            SimpleNamespace(
                source=SourceVersionRefV1(
                    kind="document",
                    source_id="doc-1",
                    version="revision-1",
                    content_hash=HASH,
                ),
                wire_bytes=128,
            )
        )
        return SimpleNamespace(pages=[])


class _Store:
    def __init__(self, grant):
        self.grant = grant
        self.decisions: list[EgressDecisionV1] = []
        self.revision_conflict = False

    def get_state(self, scope):
        assert scope == SCOPE
        return {"revision": 7}

    def list_grants(self, scope, **filters):
        assert scope == SCOPE
        assert filters == {
            "source_kind": "document",
            "source_id": "doc-1",
            "limit": 100,
            "cursor": None,
        }
        return {"items": (self.grant,), "next_cursor": None}

    def record_decision(self, scope, decision, **metadata):
        assert scope == SCOPE
        assert metadata["actor_id"] == "actor-1"
        assert metadata["request_id"].startswith("kb-candidate-")
        assert metadata["trace_id"].startswith("kb-document-")
        if self.revision_conflict:
            decision = decision.model_copy(
                update={"outcome": "deny", "reason_code": "revision_conflict"}
            )
        self.decisions.append(decision)
        return decision


def _task() -> KnowledgeBaseDocumentModelTaskV1:
    return KnowledgeBaseDocumentModelTaskV1(
        kb_id="kb-1",
        content_version_id="content-1",
        content_manifest_hash="b" * 64,
        document_id="doc-1",
        revision_id="revision-1",
        source=KnowledgeBaseDocumentSourceBindingV1(
            kind="document",
            source_id="doc-1",
            version="revision-1",
            content_hash=HASH,
        ),
        authorization=KnowledgeBaseWorkflowAuthorizationBinding(
            actor_id="actor-1",
            kb_id="kb-1",
            action="build_candidate_indexes",
            credential_kind="auth_session",
            auth_session_id="login-1",
        ),
        expected_state=KnowledgeBaseWorkflowExpectedState(
            active_release_id="release-1",
            row_version=3,
        ),
    )


def _binding() -> PurposeDestinationBindingV1:
    return PurposeDestinationBindingV1(
        model_access_release_id="snapshot-1",
        purpose="embedding",
        network_mode="connected",
        connection_id="connection-1",
        connection_revision=2,
        credential_revision=4,
        model_entry_id="embedding-1",
        model_revision=3,
        destination_id="zhipu",
        destination_revision=5,
    )


def _grant(**changes) -> ScopedEgressGrantV1:
    values = {
        "source_kind": "document",
        "source_id": "doc-1",
        "source_version": "revision-1",
        "content_hash": HASH,
        "destination_id": "zhipu",
        "destination_revision": 5,
        "purpose": "embedding",
        "reason": "candidate index rebuild",
        "grant_id": "grant-1",
        "status": "ACTIVE",
        "revision": 2,
        "approved_by": "owner-1",
        "approved_at": NOW - timedelta(minutes=5),
        "workspace_id": SCOPE.workspace_id,
        "data_profile_version": SCOPE.data_profile_version,
    }
    values.update(changes)
    return ScopedEgressGrantV1.model_validate(values)


def _actor(**changes) -> AuthorizationContext:
    values = {
        "actor_id": "actor-1",
        "actor_username": "admin",
        "user_status": UserStatus.ACTIVE,
        "role_keys": ("admin",),
        "capability_keys": frozenset({"knowledge.release.manage", "network.external_model.use"}),
        "authorization_revision": 9,
        "credential_kind": "persisted_actor",
    }
    values.update(changes)
    return AuthorizationContext(**values)


def _session(**changes) -> StoredSession:
    values = {
        "session_id": "login-1",
        "user_id": "actor-1",
        "created_at": NOW - timedelta(minutes=10),
        "expires_at": NOW + timedelta(hours=1),
        "revoked_at": None,
    }
    values.update(changes)
    return StoredSession(**values)


def _factory(
    *,
    task=None,
    actor=None,
    session=None,
    grant=None,
    binding=None,
):
    current = task or _task()
    store = _Store(grant or _grant())
    factory = KnowledgeBaseCandidateDocumentModelScopeFactory(
        store=store,
        scope=SCOPE,
        embedding_binding=binding or _binding(),
        current_actor=lambda _actor_id: actor or _actor(),
        current_auth_session=lambda _session_id: session or _session(),
        current_document_task=lambda _task_value: current,
        provider_factory=lambda _task_value, authorize: _Provider(authorize),
        clock=lambda: NOW,
        call_id_factory=lambda: "call-1",
    )
    return factory, store


def test_candidate_embedding_scope_authorizes_exact_document_without_chat_session() -> None:
    task = _task()
    factory, store = _factory(task=task)

    with factory(task):
        assert PurposeEmbeddingProxy().embed_documents(["candidate text"]) == [[1.0]]

    assert [decision.outcome for decision in store.decisions] == ["allow"]
    assert store.decisions[0].reason_code == "egress_allowed"


def test_topic_model_uses_its_own_document_grant() -> None:
    task = _task()
    binding = _binding().model_copy(update={"purpose": "document_topics"})
    factory, _ = _factory(task=task)
    with pytest.raises(EgressPolicyDenied, match="egress_source_denied"):
        factory.authorize_profile(task, "suggest topics", binding)
    assert factory.profile_tasks_with_grant((task,), binding) == ()

    topic_grant = _grant().model_copy(update={"purpose": "document_topics"})
    factory, store = _factory(task=task, grant=topic_grant)
    assert factory.profile_tasks_with_grant((task,), binding) == (task,)
    factory.authorize_profile(task, "suggest topics", binding)
    assert store.decisions[0].outcome == "allow"


def test_one_document_topic_consent_checks_privileges_and_actual_send():
    task = _task()
    binding = _binding().model_copy(update={"purpose": "document_topics"})
    factory, store = _factory()
    with pytest.raises(EgressPolicyDenied, match="network_permission_denied"):
        factory.review_topic_send(task, "excerpt", binding, None)
    actor = _actor(capability_keys=_actor().capability_keys | {"network.egress_grant.manage"})
    factory, store = _factory(actor=actor)
    store.topic_confirmation = lambda *args, **kwargs: "confirmed"
    assert factory.review_topic_send(task, "excerpt", binding, None)[1] is None
    _, send = factory.review_topic_send(task, "excerpt", binding, "a" * 32)
    with pytest.raises(EgressPolicyDenied, match="egress_source_denied"):
        send("other excerpt")
    store.record_decision = lambda scope, decision, **meta: decision
    send("excerpt")
    factory._current_actor = lambda _: _actor()
    with pytest.raises(EgressPolicyDenied, match="network_permission_denied"):
        send("excerpt")


def test_intranet_candidate_embedding_checks_source_without_requesting_external_grants() -> None:
    task = _task()
    factory, store = _factory(
        task=task,
        actor=_actor(capability_keys=frozenset({"knowledge.release.manage"})),
        binding=_binding().model_copy(update={"network_mode": "intranet"}),
    )

    def unexpected_grant_read(*_args, **_kwargs):
        pytest.fail("intranet embedding must not look for an external grant")

    store.list_grants = unexpected_grant_read
    with factory(task):
        assert PurposeEmbeddingProxy().embed_documents(["candidate text"]) == [[1.0]]
    with factory(replace(task, content_manifest_hash="c" * 64)):
        with pytest.raises(EgressPolicyDenied, match="source_version_changed"):
            PurposeEmbeddingProxy().embed_documents(["candidate text"])
    assert [decision.outcome for decision in store.decisions] == ["allow", "deny"]


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("source", "source_version_changed"),
        ("session", "network_permission_denied"),
        ("capability", "network_permission_denied"),
        ("manifest", "source_version_changed"),
        ("destination", "egress_source_denied"),
    ],
)
def test_candidate_embedding_scope_fails_closed_on_drift(change: str, reason: str) -> None:
    task = _task()
    kwargs = {"task": task}
    if change == "source":
        task = replace(
            task,
            source=replace(task.source, version="revision-drift"),
        )
        kwargs["task"] = task
    elif change == "session":
        kwargs["session"] = _session(revoked_at=NOW)
    elif change == "capability":
        kwargs["actor"] = _actor(capability_keys=frozenset({"knowledge.release.manage"}))
    elif change == "manifest":
        kwargs["task"] = replace(task, content_manifest_hash="c" * 64)
    elif change == "destination":
        kwargs["grant"] = _grant(destination_revision=6)
    factory, store = _factory(**kwargs)

    with factory(task), pytest.raises(EgressPolicyDenied, match=reason):
        PurposeEmbeddingProxy().embed_documents(["candidate text"])

    assert store.decisions[-1].outcome == "deny"
    assert store.decisions[-1].reason_code == reason


def test_candidate_embedding_scope_denies_if_policy_revision_changes_before_audit() -> None:
    task = _task()
    factory, store = _factory(task=task)
    store.revision_conflict = True

    with factory(task), pytest.raises(EgressPolicyDenied, match="revision_conflict"):
        PurposeEmbeddingProxy().embed_documents(["candidate text"])

    assert store.decisions[-1].reason_code == "revision_conflict"


def test_candidate_ocr_scope_uses_exact_document_grant() -> None:
    task = _task()
    ocr_binding = _binding().model_copy(
        update={
            "purpose": "ocr",
            "model_entry_id": "ocr-1",
            "model_revision": 1,
        }
    )
    store = _Store(_grant(purpose="ocr"))
    factory = KnowledgeBaseCandidateDocumentModelScopeFactory(
        store=store,
        scope=SCOPE,
        embedding_binding=_binding(),
        ocr_binding=ocr_binding,
        current_actor=lambda _actor_id: _actor(),
        current_auth_session=lambda _session_id: _session(),
        current_document_task=lambda _task_value: task,
        provider_factory=lambda _task_value, authorize: _Provider(authorize),
        ocr_provider_factory=lambda _task_value, authorize: _OcrProvider(authorize),
        clock=lambda: NOW,
        call_id_factory=lambda: "call-ocr-1",
    )

    with factory(task):
        PurposeOcrProxy().recognize("unused.png", content_type="image/png")

    assert [decision.outcome for decision in store.decisions] == ["allow"]
    assert store.decisions[0].reason_code == "egress_allowed"


def test_candidate_ocr_scope_rejects_embedding_only_grant() -> None:
    task = _task()
    ocr_binding = _binding().model_copy(update={"purpose": "ocr"})
    store = _Store(_grant())
    factory = KnowledgeBaseCandidateDocumentModelScopeFactory(
        store=store,
        scope=SCOPE,
        embedding_binding=_binding(),
        ocr_binding=ocr_binding,
        current_actor=lambda _actor_id: _actor(),
        current_auth_session=lambda _session_id: _session(),
        current_document_task=lambda _task_value: task,
        provider_factory=lambda _task_value, authorize: _Provider(authorize),
        ocr_provider_factory=lambda _task_value, authorize: _OcrProvider(authorize),
        clock=lambda: NOW,
    )

    with factory(task), pytest.raises(EgressPolicyDenied, match="egress_source_denied"):
        PurposeOcrProxy().recognize("unused.png", content_type="image/png")

    assert store.decisions[-1].reason_code == "egress_source_denied"
