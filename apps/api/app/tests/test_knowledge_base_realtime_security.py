"""Batch 6B: one fail-closed real-time KB access control plane."""

from __future__ import annotations

from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.application.orchestration.artifact_resolver import (
    KnowledgeBaseSnapshotDocumentLineageInspection,
    ResolvedKnowledgeBaseRetrievalArtifacts,
)
from app.application.access.knowledge_base_access_guard import (
    CurrentKnowledgeBaseAuthorizationState,
    DefaultKnowledgeBaseAccessGuard,
    KnowledgeBaseAccessApproval,
    KnowledgeBaseAccessTarget,
    KnowledgeBaseSourceBinding,
    ScopeRegistryCurrentKnowledgeBaseAuthorizationReader,
)
from app.application.knowledge_base.retrieval_service import RetrievalService
from app.domain.knowledge_base.documents import ContentVersionManifestItem
from app.domain.knowledge_base.errors import KnowledgeBaseRealtimeAccessDenied
from app.domain.knowledge_base.ports import (
    KnowledgeBaseAdmissionState,
    KnowledgeBaseDocumentAdmissionState,
)
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.agent_run.registry import AgentRunRegistry, RolePolicy, SourceRegistration
from app.domain.knowledge_base.snapshots import KnowledgeBaseSnapshotRef
from app.domain.retrieval.evidence import EvidencePack
from app.domain.retrieval.planner import RetrievalIndexBinding
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_knowledge_base_change_store import (
    SqliteKnowledgeBaseChangeStore,
)
from app.infrastructure.persistence.sqlite_registry import SqliteKnowledgeRegistry

NOW = datetime(2026, 8, 16, 9, 0, tzinfo=timezone.utc)
STAGES = ("backend_read", "evidence_ingress", "delivery")


def _grant(**updates: object) -> AuthorizedScopeGrant:
    values: dict[str, object] = {
        "grant_id": "grant-kb-access",
        "request_id": "request-kb-access",
        "trace_id": "request-kb-access",
        "actor_id": "actor-1",
        "role": "analyst",
        "workspace": "knowledge",
        "capability_registry_version": "cap-v1",
        "data_profile_version": "profile-v1",
        "source_binding_version": "binding-v1",
        "requested_goal_types": ("knowledge.question_answer",),
        "authorized_goal_types": ("knowledge.question_answer",),
        "authorized_capability_ids": ("knowledge_search",),
        "authorized_source_ids": ("knowledge-source",),
        "knowledge_base_ids": ("kb-a",),
        "document_ids": ("doc-a", "doc-b"),
        "row_policy_refs": ("row-policy:a",),
        "field_policy_refs": ("field-policy:a",),
        "scope_outcome": "full",
        "issued_at": NOW - timedelta(minutes=1),
        "expires_at": NOW + timedelta(minutes=4),
    }
    values.update(updates)
    return AuthorizedScopeGrant(**values)


def _authorization(**updates: object) -> CurrentKnowledgeBaseAuthorizationState:
    values: dict[str, object] = {
        "grant_id": "grant-kb-access",
        "actor_id": "actor-1",
        "role": "analyst",
        "workspace": "knowledge",
        "actor_active": True,
        "grant_active": True,
        "authorized_goal_types": ("knowledge.question_answer",),
        "authorized_capability_ids": ("knowledge_search",),
        "source_knowledge_base_bindings": (
            KnowledgeBaseSourceBinding(
                source_id="knowledge-source",
                kb_id="kb-a",
                document_ids=("doc-a", "doc-b"),
            ),
        ),
        "knowledge_base_ids": ("kb-a",),
        "document_ids": ("doc-a", "doc-b"),
        "row_policy_refs": ("row-policy:a",),
        "field_policy_refs": ("field-policy:a",),
    }
    values.update(updates)
    if "document_ids" in updates and "source_knowledge_base_bindings" not in updates:
        values["source_knowledge_base_bindings"] = (
            KnowledgeBaseSourceBinding(
                source_id="knowledge-source",
                kb_id="kb-a",
                document_ids=tuple(updates["document_ids"]),
            ),
        )
    return CurrentKnowledgeBaseAuthorizationState(**values)


def _document_state(
    kb_id: str = "kb-a",
    document_id: str = "doc-a",
    **updates: object,
) -> KnowledgeBaseDocumentAdmissionState:
    values: dict[str, object] = {
        "kb_id": kb_id,
        "document_id": document_id,
        "kb_status": "active",
        "migration_state": "release_v1",
        "kb_emergency_disabled": False,
        "document_status": "active",
        "document_emergency_disabled": False,
    }
    values.update(updates)
    return KnowledgeBaseDocumentAdmissionState(**values)


def _target(
    *,
    kb_id: str = "kb-a",
    document_id: str | None = "doc-a",
    source_id: str = "knowledge-source",
    row_policy_refs: tuple[str, ...] = ("row-policy:a",),
    field_policy_refs: tuple[str, ...] = ("field-policy:a",),
) -> KnowledgeBaseAccessTarget:
    return KnowledgeBaseAccessTarget(
        kb_id=kb_id,
        document_id=document_id,
        source_id=source_id,
        row_policy_refs=row_policy_refs,
        field_policy_refs=field_policy_refs,
    )


def _source_bindings(
    *pairs: tuple[str, str],
) -> tuple[KnowledgeBaseSourceBinding, ...]:
    selected = pairs or (("knowledge-source", "kb-a"),)
    return tuple(
        KnowledgeBaseSourceBinding(source_id=source_id, kb_id=kb_id)
        for source_id, kb_id in selected
    )


class _AuthorizationReader:
    def __init__(self, state: object | None = None, *, error: Exception | None = None) -> None:
        self.state = state or _authorization()
        self.error = error
        self.calls: list[dict[str, str]] = []

    def inspect_current_authorization(self, **identity: str) -> object:
        self.calls.append(identity)
        if self.error is not None:
            raise self.error
        return self.state


class _DocumentReader:
    def __init__(self) -> None:
        self.states: dict[tuple[str, str], object] = {
            ("kb-a", "doc-a"): _document_state(),
            ("kb-a", "doc-b"): _document_state(document_id="doc-b"),
        }
        self.error: Exception | None = None
        self.calls: list[tuple[str, str]] = []
        self.active_release_id = "release-12"

    def inspect_knowledge_base_admission_state(self, kb_id: str) -> KnowledgeBaseAdmissionState:
        if self.error is not None:
            raise self.error
        state = self.states[(kb_id, "doc-a")]
        assert isinstance(state, KnowledgeBaseDocumentAdmissionState)
        return KnowledgeBaseAdmissionState(
            kb_id=state.kb_id,
            kb_status=state.kb_status,
            migration_state=state.migration_state,
            kb_emergency_disabled=state.kb_emergency_disabled,
        )

    def inspect_document_admission_state(self, kb_id: str, document_id: str) -> object:
        self.calls.append((kb_id, document_id))
        if self.error is not None:
            raise self.error
        return self.states[(kb_id, document_id)]


def _guard(
    *,
    authorization: _AuthorizationReader | None = None,
    documents: _DocumentReader | None = None,
) -> DefaultKnowledgeBaseAccessGuard:
    return DefaultKnowledgeBaseAccessGuard(
        authorization_reader=authorization or _AuthorizationReader(),
        document_state_reader=documents or _DocumentReader(),
    )


@pytest.mark.parametrize("stage", STAGES)
def test_one_guard_protocol_approves_all_three_required_stages(stage: str) -> None:
    approval = _guard().require_access(
        stage=stage,
        grant=_grant(),
        actor_id="actor-1",
        targets=(_target(),),
        source_bindings=_source_bindings(),
        checked_at=NOW,
    )

    assert isinstance(approval, KnowledgeBaseAccessApproval)
    assert approval.stage == stage
    assert approval.grant_id == "grant-kb-access"
    assert approval.grant_hash == _grant().grant_hash
    assert approval.targets == (_target(),)


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize(
    ("authorization_update", "expected_code"),
    [
        ({"actor_active": False}, "KNOWLEDGE_BASE_ACCESS_REVOKED"),
        ({"grant_active": False}, "KNOWLEDGE_BASE_ACCESS_REVOKED"),
        ({"knowledge_base_ids": ()}, "KNOWLEDGE_BASE_ACCESS_REVOKED"),
        ({"document_ids": ("doc-b",)}, "KNOWLEDGE_BASE_ACCESS_REVOKED"),
        ({"source_knowledge_base_bindings": ()}, "KNOWLEDGE_BASE_ACCESS_REVOKED"),
        ({"row_policy_refs": ()}, "KNOWLEDGE_BASE_ACCESS_REVOKED"),
        ({"field_policy_refs": ()}, "KNOWLEDGE_BASE_ACCESS_REVOKED"),
    ],
)
def test_current_revocation_blocks_every_stage(
    stage: str,
    authorization_update: dict[str, object],
    expected_code: str,
) -> None:
    guard = _guard(authorization=_AuthorizationReader(_authorization(**authorization_update)))

    with pytest.raises(KnowledgeBaseRealtimeAccessDenied) as denied:
        guard.require_access(
            stage=stage,
            grant=_grant(),
            actor_id="actor-1",
            targets=(_target(),),
            source_bindings=_source_bindings(),
            checked_at=NOW,
        )

    assert denied.value.code == expected_code
    assert str(denied.value) == expected_code


@pytest.mark.parametrize(
    ("grant", "actor_id", "checked_at", "expected_code"),
    [
        (_grant(), "actor-other", NOW, "KNOWLEDGE_BASE_ACCESS_CONTEXT_INVALID"),
        (
            _grant(expires_at=NOW),
            "actor-1",
            NOW,
            "KNOWLEDGE_BASE_SCOPE_EXPIRED",
        ),
    ],
)
def test_actor_binding_and_original_grant_expiry_are_rechecked(
    grant: AuthorizedScopeGrant,
    actor_id: str,
    checked_at: datetime,
    expected_code: str,
) -> None:
    with pytest.raises(KnowledgeBaseRealtimeAccessDenied) as denied:
        _guard().require_access(
            stage="backend_read",
            grant=grant,
            actor_id=actor_id,
            targets=(_target(),),
            source_bindings=_source_bindings(),
            checked_at=checked_at,
        )

    assert denied.value.code == expected_code


def test_current_policy_can_shrink_but_cannot_refresh_or_broaden_original_grant() -> None:
    current = _authorization(
        knowledge_base_ids=("kb-a", "kb-new"),
        document_ids=("doc-a", "doc-new"),
        source_knowledge_base_bindings=_source_bindings(
            ("knowledge-source", "kb-a"),
            ("new-source", "kb-new"),
        ),
    )
    guard = _guard(authorization=_AuthorizationReader(current))
    guard.require_access(
        stage="evidence_ingress",
        grant=_grant(document_ids=("doc-a", "doc-b")),
        actor_id="actor-1",
        targets=(_target(),),
        source_bindings=_source_bindings(),
        checked_at=NOW,
    )
    with pytest.raises(KnowledgeBaseRealtimeAccessDenied) as denied:
        guard.require_access(
            stage="evidence_ingress",
            grant=_grant(),
            actor_id="actor-1",
            targets=(_target(kb_id="kb-new", document_id="doc-new"),),
            source_bindings=_source_bindings(),
            checked_at=NOW,
        )

    assert denied.value.code == "KNOWLEDGE_BASE_ACCESS_CONTEXT_INVALID"


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize(
    "state_update",
    [
        {"kb_status": "deleted"},
        {"kb_emergency_disabled": True},
        {"document_status": "tombstoned"},
        {"document_status": "missing"},
        {"document_emergency_disabled": True},
    ],
)
def test_kb_document_tombstone_and_emergency_state_block_immediately(
    stage: str,
    state_update: dict[str, object],
) -> None:
    documents = _DocumentReader()
    documents.states[("kb-a", "doc-a")] = _document_state(**state_update)

    with pytest.raises(KnowledgeBaseRealtimeAccessDenied) as denied:
        _guard(documents=documents).require_access(
            stage=stage,
            grant=_grant(),
            actor_id="actor-1",
            targets=(_target(),),
            source_bindings=_source_bindings(),
            checked_at=NOW,
        )

    assert denied.value.code == "KNOWLEDGE_BASE_RESOURCE_UNAVAILABLE"


def test_normal_active_release_change_does_not_interrupt_a_pinned_request() -> None:
    documents = _DocumentReader()
    guard = _guard(documents=documents)
    target = (_target(),)

    before = guard.require_access(
        stage="backend_read",
        grant=_grant(),
        actor_id="actor-1",
        targets=target,
        source_bindings=_source_bindings(),
        checked_at=NOW,
    )
    documents.active_release_id = "release-13"
    after = guard.require_access(
        stage="delivery",
        grant=_grant(),
        actor_id="actor-1",
        targets=target,
        source_bindings=_source_bindings(),
        checked_at=NOW + timedelta(seconds=1),
    )

    assert before.grant_hash == after.grant_hash
    assert documents.calls == [("kb-a", "doc-a"), ("kb-a", "doc-a")]


@pytest.mark.parametrize(
    "malicious_state",
    [
        _document_state(kb_id="kb-other"),
        _document_state(document_id="doc-other"),
        SimpleNamespace(
            kb_id="kb-a",
            document_id="doc-a",
            kb_status="active",
            migration_state="release_v1",
            kb_emergency_disabled=False,
            document_status="active",
            document_emergency_disabled=False,
            active_release_id="release-evil",
        ),
    ],
)
def test_wrongly_bound_or_untyped_document_state_is_rejected(malicious_state: object) -> None:
    documents = _DocumentReader()
    documents.states[("kb-a", "doc-a")] = malicious_state

    with pytest.raises(KnowledgeBaseRealtimeAccessDenied) as denied:
        _guard(documents=documents).require_access(
            stage="backend_read",
            grant=_grant(),
            actor_id="actor-1",
            targets=(_target(),),
            source_bindings=_source_bindings(),
            checked_at=NOW,
        )

    assert denied.value.code == "KNOWLEDGE_BASE_SECURITY_STATE_INVALID"


@pytest.mark.parametrize(
    "malicious_authorization",
    [
        replace(_authorization(), actor_id="actor-other"),
        replace(_authorization(), grant_id="grant-other"),
        SimpleNamespace(**asdict(_authorization())),
    ],
)
def test_malicious_current_policy_binding_is_rejected(malicious_authorization: object) -> None:
    with pytest.raises(KnowledgeBaseRealtimeAccessDenied) as denied:
        _guard(authorization=_AuthorizationReader(malicious_authorization)).require_access(
            stage="evidence_ingress",
            grant=_grant(),
            actor_id="actor-1",
            targets=(_target(),),
            source_bindings=_source_bindings(),
            checked_at=NOW,
        )

    assert denied.value.code == "KNOWLEDGE_BASE_SECURITY_STATE_INVALID"


@pytest.mark.parametrize("dependency", ["authorization", "document"])
def test_dependency_exceptions_fail_closed_and_never_leak_raw_details(dependency: str) -> None:
    authorization = _AuthorizationReader()
    documents = _DocumentReader()
    secret = "sqlite:///customer.db?token=super-secret"
    if dependency == "authorization":
        authorization.error = RuntimeError(secret)
    else:
        documents.error = RuntimeError(secret)

    with pytest.raises(KnowledgeBaseRealtimeAccessDenied) as denied:
        _guard(authorization=authorization, documents=documents).require_access(
            stage="delivery",
            grant=_grant(),
            actor_id="actor-1",
            targets=(_target(),),
            source_bindings=_source_bindings(),
            checked_at=NOW,
        )

    assert denied.value.code == "KNOWLEDGE_BASE_SECURITY_STATE_UNAVAILABLE"
    assert str(denied.value) == "KNOWLEDGE_BASE_SECURITY_STATE_UNAVAILABLE"
    assert secret not in str(denied.value)


def test_multi_document_delivery_is_all_or_nothing() -> None:
    documents = _DocumentReader()
    documents.states[("kb-a", "doc-b")] = _document_state(
        document_id="doc-b",
        document_emergency_disabled=True,
    )

    with pytest.raises(KnowledgeBaseRealtimeAccessDenied):
        _guard(documents=documents).require_access(
            stage="delivery",
            grant=_grant(),
            actor_id="actor-1",
            targets=(
                _target(document_id="doc-a"),
                _target(document_id="doc-b"),
            ),
            source_bindings=_source_bindings(),
            checked_at=NOW,
        )

    assert documents.calls == [("kb-a", "doc-a"), ("kb-a", "doc-b")]


def test_exact_source_and_policy_binding_cannot_pass_via_unrelated_overlap() -> None:
    current = _authorization(
        source_knowledge_base_bindings=_source_bindings(
            ("unrelated-source", "kb-a"),
        ),
        row_policy_refs=("row-policy:other",),
        field_policy_refs=("field-policy:other",),
    )
    grant = _grant(authorized_source_ids=("knowledge-source", "unrelated-source"))

    with pytest.raises(KnowledgeBaseRealtimeAccessDenied) as denied:
        _guard(authorization=_AuthorizationReader(current)).require_access(
            stage="backend_read",
            grant=grant,
            actor_id="actor-1",
            targets=(_target(),),
            source_bindings=_source_bindings(),
            checked_at=NOW,
        )

    assert denied.value.code == "KNOWLEDGE_BASE_ACCESS_REVOKED"


def test_original_source_and_kb_sets_cannot_be_cross_joined() -> None:
    grant = _grant(
        authorized_source_ids=("source-a", "source-b"),
        knowledge_base_ids=("kb-a", "kb-b"),
        document_ids=(),
    )

    with pytest.raises(KnowledgeBaseRealtimeAccessDenied) as denied:
        _guard().require_access(
            stage="backend_read",
            grant=grant,
            actor_id="actor-1",
            targets=(
                _target(
                    kb_id="kb-b",
                    document_id=None,
                    source_id="source-a",
                ),
            ),
            source_bindings=_source_bindings(
                ("source-a", "kb-a"),
                ("source-b", "kb-b"),
            ),
            checked_at=NOW,
        )

    assert denied.value.code == "KNOWLEDGE_BASE_ACCESS_CONTEXT_INVALID"


def test_current_source_to_kb_cross_binding_is_rejected() -> None:
    grant = _grant(
        authorized_source_ids=("source-a", "source-b"),
        knowledge_base_ids=("kb-a", "kb-b"),
        document_ids=(),
    )
    current = _authorization(
        knowledge_base_ids=("kb-a", "kb-b"),
        document_ids=(),
        source_knowledge_base_bindings=_source_bindings(
            ("source-a", "kb-a"),
            ("source-b", "kb-b"),
        ),
    )

    with pytest.raises(KnowledgeBaseRealtimeAccessDenied) as denied:
        _guard(authorization=_AuthorizationReader(current)).require_access(
            stage="evidence_ingress",
            grant=grant,
            actor_id="actor-1",
            targets=(
                _target(
                    kb_id="kb-b",
                    document_id=None,
                    source_id="source-a",
                ),
            ),
            source_bindings=_source_bindings(("source-a", "kb-b")),
            checked_at=NOW,
        )

    assert denied.value.code == "KNOWLEDGE_BASE_ACCESS_REVOKED"


def test_current_document_scope_cannot_be_cross_joined_between_sources() -> None:
    bindings = (
        KnowledgeBaseSourceBinding(source_id="source-a", kb_id="kb-a", document_ids=("doc-x",)),
        KnowledgeBaseSourceBinding(source_id="source-b", kb_id="kb-b", document_ids=("doc-y",)),
    )
    grant = _grant(
        authorized_source_ids=("source-a", "source-b"),
        knowledge_base_ids=("kb-a", "kb-b"),
        document_ids=("doc-x", "doc-y"),
    )
    current = _authorization(
        source_knowledge_base_bindings=bindings,
        knowledge_base_ids=("kb-a", "kb-b"),
        document_ids=("doc-x", "doc-y"),
    )
    guard = _guard(authorization=_AuthorizationReader(current))
    original_bindings = (
        KnowledgeBaseSourceBinding(source_id="source-a", kb_id="kb-a"),
        KnowledgeBaseSourceBinding(source_id="source-b", kb_id="kb-b"),
    )

    with pytest.raises(KnowledgeBaseRealtimeAccessDenied) as denied:
        guard.require_access(
            stage="delivery",
            grant=grant,
            actor_id=grant.actor_id,
            targets=(_target(kb_id="kb-b", document_id="doc-x", source_id="source-b"),),
            source_bindings=original_bindings,
            checked_at=NOW,
        )

    assert denied.value.code == "KNOWLEDGE_BASE_ACCESS_REVOKED"


def test_exact_revoked_auth_session_is_not_rescued_by_another_active_session() -> None:
    class _RegistryProvider:
        def snapshot(self, context=None):
            return AgentRunRegistry(
                roles={
                    "analyst": RolePolicy(
                        capabilities={"knowledge_search"},
                        row_policy_refs=frozenset({"row-policy:a"}),
                        field_policy_refs=frozenset({"field-policy:a"}),
                    )
                },
                sources=[
                    SourceRegistration(
                        source_id="knowledge-source",
                        source_type="knowledge",
                        status="enabled",
                        knowledge_base_ids=frozenset({"kb-a"}),
                        document_ids=frozenset({"doc-a"}),
                    )
                ],
            )

        def snapshot_for_source_binding_version(self, source_binding_version, context=None):
            assert source_binding_version == "binding-v1"
            return self.snapshot(context)

        def source_binding_version(self, registry):
            assert isinstance(registry, AgentRunRegistry)
            return "binding-v1"

    class _IdentityReader:
        def __init__(self) -> None:
            self.sessions = {
                "session-revoked": SimpleNamespace(
                    session_id="session-revoked",
                    user_id="actor-1",
                    revoked_at=NOW - timedelta(seconds=1),
                    expires_at=NOW + timedelta(hours=1),
                ),
                "session-active": SimpleNamespace(
                    session_id="session-active",
                    user_id="actor-1",
                    revoked_at=None,
                    expires_at=NOW + timedelta(hours=1),
                ),
            }

        def get_session(self, session_id: str):
            return self.sessions.get(session_id)

        def get_user(self, user_id: str):
            return SimpleNamespace(
                user_id=user_id,
                is_active=True,
                role=SimpleNamespace(value="analyst"),
            )

    current_reader = ScopeRegistryCurrentKnowledgeBaseAuthorizationReader(
        registry_provider=_RegistryProvider(),
        identity_reader=_IdentityReader(),
        clock=lambda: NOW,
    )
    guard = DefaultKnowledgeBaseAccessGuard(
        authorization_reader=current_reader,
        document_state_reader=_DocumentReader(),
        require_identity_session=True,
    )
    grant = _grant(document_ids=("doc-a",))
    binding = KnowledgeBaseSourceBinding(
        source_id="knowledge-source", kb_id="kb-a", document_ids=("doc-a",)
    )

    with pytest.raises(KnowledgeBaseRealtimeAccessDenied) as denied:
        guard.require_access(
            stage="delivery",
            grant=grant,
            actor_id=grant.actor_id,
            auth_session_id="session-revoked",
            identity_version="identity.v1",
            targets=(_target(),),
            source_bindings=(binding,),
            checked_at=NOW,
        )
    assert denied.value.code == "KNOWLEDGE_BASE_ACCESS_REVOKED"

    approval = guard.require_access(
        stage="delivery",
        grant=grant,
        actor_id=grant.actor_id,
        auth_session_id="session-active",
        identity_version="identity.v1",
        targets=(_target(),),
        source_bindings=(binding,),
        checked_at=NOW,
    )
    assert approval.stage == "delivery"


def test_targets_must_be_sorted_and_unique_for_one_all_or_nothing_check() -> None:
    for targets in (
        (_target(document_id="doc-b"), _target(document_id="doc-a")),
        (_target(), _target()),
    ):
        with pytest.raises(KnowledgeBaseRealtimeAccessDenied) as denied:
            _guard().require_access(
                stage="delivery",
                grant=_grant(),
                actor_id="actor-1",
                targets=targets,
                source_bindings=_source_bindings(),
                checked_at=NOW,
            )
        assert denied.value.code == "KNOWLEDGE_BASE_ACCESS_CONTEXT_INVALID"


def test_empty_manifest_uses_kb_only_guard_without_inventing_document_id() -> None:
    documents = _DocumentReader()
    approval = _guard(
        authorization=_AuthorizationReader(_authorization(document_ids=())),
        documents=documents,
    ).require_access(
        stage="backend_read",
        grant=_grant(document_ids=()),
        actor_id="actor-1",
        targets=(
            _target(
                document_id=None,
            ),
        ),
        source_bindings=_source_bindings(),
        checked_at=NOW,
    )

    assert approval.targets[0].document_id is None
    assert documents.calls == []


def test_kb_only_target_cannot_bypass_an_explicit_document_scope() -> None:
    with pytest.raises(KnowledgeBaseRealtimeAccessDenied) as denied:
        _guard().require_access(
            stage="backend_read",
            grant=_grant(),
            actor_id="actor-1",
            targets=(
                _target(
                    document_id=None,
                ),
            ),
            source_bindings=_source_bindings(),
            checked_at=NOW,
        )

    assert denied.value.code == "KNOWLEDGE_BASE_ACCESS_CONTEXT_INVALID"


def test_target_cannot_claim_that_grant_policies_are_not_applicable() -> None:
    with pytest.raises(KnowledgeBaseRealtimeAccessDenied) as denied:
        _guard().require_access(
            stage="backend_read",
            grant=_grant(),
            actor_id="actor-1",
            targets=(
                _target(
                    row_policy_refs=(),
                    field_policy_refs=(),
                ),
            ),
            source_bindings=_source_bindings(),
            checked_at=NOW,
        )

    assert denied.value.code == "KNOWLEDGE_BASE_ACCESS_CONTEXT_INVALID"


@pytest.mark.parametrize(
    "authorization_update",
    [
        {"row_policy_refs": ()},
        {"field_policy_refs": ()},
        {"row_policy_refs": ("row-policy:replacement",)},
        {"field_policy_refs": ("field-policy:replacement",)},
    ],
)
def test_kb_only_empty_manifest_is_blocked_when_current_policy_is_removed_or_replaced(
    authorization_update: dict[str, object],
) -> None:
    current = _authorization(document_ids=(), **authorization_update)

    with pytest.raises(KnowledgeBaseRealtimeAccessDenied) as denied:
        _guard(authorization=_AuthorizationReader(current)).require_access(
            stage="delivery",
            grant=_grant(document_ids=()),
            actor_id="actor-1",
            targets=(_target(document_id=None),),
            source_bindings=_source_bindings(),
            checked_at=NOW,
        )

    assert denied.value.code == "KNOWLEDGE_BASE_ACCESS_REVOKED"


@pytest.mark.parametrize(
    "kb_update",
    [
        {"kb_status": "deleted"},
        {"kb_emergency_disabled": True},
        {"migration_state": "unknown"},
    ],
)
def test_kb_only_empty_manifest_still_checks_current_kb_kill_switch(
    kb_update: dict[str, object],
) -> None:
    documents = _DocumentReader()
    documents.states[("kb-a", "doc-a")] = _document_state(**kb_update)

    with pytest.raises(KnowledgeBaseRealtimeAccessDenied) as denied:
        _guard(
            authorization=_AuthorizationReader(_authorization(document_ids=())),
            documents=documents,
        ).require_access(
            stage="backend_read",
            grant=_grant(document_ids=()),
            actor_id="actor-1",
            targets=(
                _target(
                    document_id=None,
                ),
            ),
            source_bindings=_source_bindings(),
            checked_at=NOW,
        )

    assert denied.value.code == "KNOWLEDGE_BASE_RESOURCE_UNAVAILABLE"


def test_sqlite_kb_only_state_is_payload_minimal_and_current(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{(tmp_path / 'state.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    SqliteKnowledgeRegistry(sessions).create("kb-a", "A")
    store = SqliteKnowledgeBaseChangeStore(sessions)

    state = store.inspect_knowledge_base_admission_state("kb-a")
    missing = store.inspect_knowledge_base_admission_state("kb-missing")

    assert state == KnowledgeBaseAdmissionState(
        kb_id="kb-a",
        kb_status="active",
        migration_state="legacy",
        kb_emergency_disabled=False,
    )
    assert missing == KnowledgeBaseAdmissionState(
        kb_id="kb-missing",
        kb_status=None,
        migration_state=None,
        kb_emergency_disabled=False,
    )
    assert not hasattr(state, "active_release_id")


@pytest.mark.parametrize("stage", ["backend_read", "evidence_ingress", "delivery"])
def test_archived_member_is_excluded_from_new_access_checks_only(stage):
    ref = _snapshot_ref().model_copy(update={"excluded_document_ids": ("doc-b",)})
    guard = _OrderedGuard([])
    retrieval = RetrievalService(
        _Planner([]),
        knowledge_base_artifact_resolver=_OrderedArtifactResolver([], ref),
        knowledge_base_access_guard=guard,
        require_knowledge_base_access_guard=True,
        clock=lambda: NOW,
    )
    retrieval.revalidate_snapshot_access(
        stage=stage,
        snapshot_refs=(ref,),
        scope_grant=_grant(document_ids=()),
        source_bindings=_source_bindings(),
        auth_session_id="session-a",
        identity_version="identity.v1",
    )
    assert guard.targets == (_target(document_id="doc-a"),)


def test_pinned_backend_guard_runs_before_any_physical_artifact_read() -> None:
    events: list[str] = []
    snapshot_ref = _snapshot_ref()
    resolver = _OrderedArtifactResolver(events, snapshot_ref)
    guard = _OrderedGuard(events)
    retrieval = RetrievalService(
        _Planner(events),
        knowledge_base_artifact_resolver=resolver,
        knowledge_base_access_guard=guard,
        require_knowledge_base_access_guard=True,
        clock=lambda: NOW,
    )

    retrieval.retrieve(
        "policy",
        "kb-a",
        snapshot_ref=snapshot_ref,
        scope_grant=_grant(document_ids=()),
        source_bindings=_source_bindings(),
        auth_session_id="session-a",
        identity_version="identity.v1",
    )

    assert events == ["inspect", "guard", "resolve", "plan"]
    assert guard.targets == (
        _target(document_id="doc-a"),
        _target(document_id="doc-b"),
    )


def test_pinned_backend_denial_never_opens_physical_artifacts() -> None:
    events: list[str] = []
    snapshot_ref = _snapshot_ref()
    retrieval = RetrievalService(
        _Planner(events),
        knowledge_base_artifact_resolver=_OrderedArtifactResolver(events, snapshot_ref),
        knowledge_base_access_guard=_OrderedGuard(events, denied=True),
        require_knowledge_base_access_guard=True,
        clock=lambda: NOW,
    )

    with pytest.raises(Exception, match="KNOWLEDGE_BASE_ACCESS_REVOKED"):
        retrieval.retrieve(
            "policy",
            "kb-a",
            snapshot_ref=snapshot_ref,
            scope_grant=_grant(document_ids=()),
            source_bindings=_source_bindings(),
            auth_session_id="session-a",
            identity_version="identity.v1",
        )

    assert events == ["inspect", "guard"]


def _snapshot_ref() -> KnowledgeBaseSnapshotRef:
    return KnowledgeBaseSnapshotRef(
        kb_id="kb-a",
        release_id="release-a",
        release_number=1,
        content_version_id="content-a",
        document_index_version_id="document-index-a",
        table_fact_index_version_id="table-index-a",
        profile_version_id="profile-a",
        profile_index_version_id="profile-index-a",
        release_manifest_hash="a" * 64,
        captured_row_version=1,
    )


def _manifest() -> tuple[ContentVersionManifestItem, ...]:
    return tuple(
        ContentVersionManifestItem(
            document_id=document_id,
            revision_id=f"revision-{document_id}",
            revision_number=1,
            content_hash=("b" if document_id == "doc-a" else "c") * 64,
            display_name=f"{document_id}.pdf",
            enabled=True,
        )
        for document_id in ("doc-a", "doc-b")
    )


class _OrderedArtifactResolver:
    def __init__(self, events: list[str], snapshot_ref: KnowledgeBaseSnapshotRef) -> None:
        self._events = events
        self._snapshot_ref = snapshot_ref

    def inspect_snapshot_document_lineage(self, snapshot_ref):
        self._events.append("inspect")
        assert snapshot_ref == self._snapshot_ref
        return KnowledgeBaseSnapshotDocumentLineageInspection(
            snapshot_ref=snapshot_ref,
            content_manifest_hash="d" * 64,
            content_version_manifest=_manifest(),
        )

    def resolve_knowledge_base_snapshot(self, snapshot_ref):
        self._events.append("resolve")
        assert snapshot_ref == self._snapshot_ref
        return ResolvedKnowledgeBaseRetrievalArtifacts(
            snapshot_ref=snapshot_ref,
            document_index_binding=RetrievalIndexBinding(
                collection="private-candidate",
                index_version=snapshot_ref.document_index_version_id,
            ),
            document_chunk_ids=(),
            table_fact_index_version_id=snapshot_ref.table_fact_index_version_id,
            table_facts=(),
            content_version_manifest=_manifest(),
        )


class _OrderedGuard:
    def __init__(self, events: list[str], *, denied: bool = False) -> None:
        self._events = events
        self._denied = denied
        self.targets = ()

    def require_access(self, **kwargs):
        self._events.append("guard")
        self.targets = kwargs["targets"]
        if self._denied:
            raise KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_ACCESS_REVOKED")
        return SimpleNamespace()


class _Planner:
    def __init__(self, events: list[str]) -> None:
        self._events = events

    def plan(self, query, kb_id, **kwargs):
        self._events.append("plan")
        return EvidencePack(query=query, searched_resource_ids=[kb_id])
