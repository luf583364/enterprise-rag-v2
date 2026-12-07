"""Versioned, non-executable document identity state; no v3 migration."""

from __future__ import annotations

from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.access.authorized_scope_service import (
    AuthorizedScopeService,
    MultiGoalDocumentClarificationRequiredV2,
)
from app.application.query_routing.route_clarification_service import (
    RouteClarificationService,
    document_identity_question,
)
from app.domain.query_routing.pending_state import (
    PendingRouteStateConflict,
    PendingRouteStateUnavailable,
    PendingRouteStateV3,
    PendingRouteStateV4,
)
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.tests.test_multi_goal_clarification import TOKEN, _store
from app.tests.test_multi_goal_document_authorization import (
    _case,
    _registry_for_documents,
    _source,
)
from app.tests.test_multi_goal_document_clarification import _followup, _open
from app.tests.test_multi_goal_scope_issuance import _GOAL_REGISTRY, _resolved
from app.domain.query_routing.route_plan import ScopeIntent


def _v4(tmp_path):
    source = _source(second_name="另一本手册.pdf")
    _, old_store, _, envelope, issued = _open(tmp_path, source=source)
    candidate, _, packet = _case()
    with pytest.raises(MultiGoalDocumentClarificationRequiredV2) as caught:
        AuthorizedScopeService(_registry_for_documents()).authorize_goal_document_clarification_v2(
            envelope=envelope,
            packet=packet,
            resolved=_resolved(candidate, (None, None)),
            goal_ids={"g1": "goal:1", "g2": "goal:2"},
            requirement_ids={"g1": "req:1", "g2": "req:2"},
            goal_registry=_GOAL_REGISTRY,
            grant_id="grant:docs",
            issued_at=NOW,
            snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
                source,
                clock=lambda: NOW + timedelta(seconds=1),
            ),
            document_available=lambda _kb, _doc: True,
        )
    proof = caught.value.proof
    payload = issued.state.model_dump(mode="json") | {
        "schema_version": "pending-route-state.v4",
        "authorization_scope_seal": proof.authorization_scope_seal.model_dump(mode="json"),
        "confirmed_document_identities": [
            item.model_dump(mode="json") for item in proof.confirmed_document_identities
        ],
        "document_identity_proof_hash": proof.proof_hash,
        "knowledge_snapshot_hash": proof.knowledge_snapshot_hash,
    }
    return PendingRouteStateV4.model_validate(payload), issued.state, old_store


def _open_v4(tmp_path):
    candidate, envelope, packet = _case()
    store = _store(tmp_path)
    service = RouteClarificationService(
        store,
        token_factory=lambda: TOKEN,
        state_id_factory=lambda: "pending-doc-1",
    )
    issued = service.open_document_identity_goals_v4(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, (None, None)),
        goal_ids={"g1": "goal:1", "g2": "goal:2"},
        requirement_ids={"g1": "req:1", "g2": "req:2"},
        goal_registry=_GOAL_REGISTRY,
        authorization=AuthorizedScopeService(_registry_for_documents()),
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            _source(second_name="another-manual.pdf"),
            clock=lambda: NOW + timedelta(seconds=1),
        ),
        document_available=lambda _kb, _doc: True,
        route_plan_id="route:docs",
        grant_id="grant:docs",
        scope_intent=ScopeIntent(
            requested_resource_refs=envelope.requested_resources,
            derivation="explicit_user_selection",
        ),
        now=NOW,
    )
    return service, store, envelope, issued


def test_v4_service_opens_sealed_initial_identity_without_execution_grant(tmp_path) -> None:
    service, store, envelope, issued = _open_v4(tmp_path)
    state = issued.state
    assert type(state) is PendingRouteStateV4
    assert state.authorization_grant_hash is None
    assert (
        state.authorization_scope_seal.original_grant_ref == state.authorization_ceiling_grant_ref
    )
    assert [item.goal_id for item in state.confirmed_document_identities] == ["goal:1"]
    assert state.clarification_target_goal_id == "goal:2"
    assert document_identity_question(state)
    assert (
        type(
            store.get_for_resume(
                pending_state_id=state.pending_state_id,
                actor_id=state.actor_id,
                session_id=state.conversation_session_id,
                now=NOW,
            )
        )
        is PendingRouteStateV4
    )
    assert "another-manual.pdf" not in state.model_dump_json()
    with pytest.raises(PendingRouteStateUnavailable):
        service.resume_document_identity_with_token(
            pending_state_id=state.pending_state_id,
            resume_token=issued.resume_token,
            envelope=envelope,
            goal_registry=_GOAL_REGISTRY,
            now=NOW,
        )


def test_v4_read_only_resume_preserves_pinned_state(tmp_path) -> None:
    service, store, envelope, issued = _open_v4(tmp_path)
    resumed = service.resume_document_identity_v4_with_token(
        pending_state_id=issued.state.pending_state_id,
        resume_token=issued.resume_token,
        envelope=_followup(envelope),
        goal_registry=_GOAL_REGISTRY,
        now=NOW + timedelta(seconds=1),
    )
    assert type(resumed) is PendingRouteStateV4
    assert resumed.state_hash == issued.state.state_hash
    assert resumed.clarification_target_goal_id == "goal:2"
    assert [item.goal_id for item in resumed.confirmed_document_identities] == ["goal:1"]
    assert (
        store.find_open(
            actor_id=resumed.actor_id,
            session_id=resumed.conversation_session_id,
            now=NOW + timedelta(seconds=1),
        ).state_hash
        == resumed.state_hash
    )


@pytest.mark.parametrize(
    "tamper",
    [
        "token",
        "actor",
        "session",
        "auth_session",
        "identity_version",
        "role",
        "authorization_revision",
        "release",
        "configuration",
        "goal_registry",
        "capability_registry",
        "business_model",
        "source_binding",
        "data_profile",
        "resources",
    ],
)
def test_v4_read_only_resume_rejects_changed_boundary(tmp_path, tamper: str) -> None:
    service, store, envelope, issued = _open_v4(tmp_path)
    followup = _followup(envelope)
    token = issued.resume_token
    registry = _GOAL_REGISTRY
    if tamper == "token":
        token = "wrong-token-value-with-at-least-24-chars"
    elif tamper == "actor":
        followup = followup.model_copy(
            update={
                "actor_context": followup.actor_context.model_copy(update={"actor_id": "other"}),
            }
        )
    elif tamper == "session":
        followup = followup.model_copy(
            update={
                "conversation_context": followup.conversation_context.model_copy(
                    update={
                        "conversation_session_id": "other",
                    }
                ),
            }
        )
    elif tamper in {"auth_session", "identity_version", "role", "authorization_revision"}:
        field = {
            "auth_session": "auth_session_id",
            "identity_version": "identity_version",
            "role": "role",
            "authorization_revision": "authorization_revision",
        }[tamper]
        value = getattr(followup.actor_context, field)
        followup = followup.model_copy(
            update={
                "actor_context": followup.actor_context.model_copy(
                    update={
                        field: value + 1 if isinstance(value, int) else "other",
                    }
                ),
            }
        )
    elif tamper == "goal_registry":
        registry = _GOAL_REGISTRY.model_copy(update={"registry_version": "other"})
    elif tamper == "resources":
        followup = followup.model_copy(
            update={
                "requested_resources": followup.requested_resources.model_copy(
                    update={
                        "knowledge_base_ids": ("kb-a",),
                    }
                ),
            }
        )
    else:
        field = {
            "release": "release_id",
            "configuration": "configuration_version",
            "capability_registry": "capability_registry_version",
            "business_model": "standard_business_model_version",
            "source_binding": "source_binding_version",
            "data_profile": "data_profile_version",
        }[tamper]
        followup = followup.model_copy(
            update={
                "runtime_snapshot": followup.runtime_snapshot.model_copy(update={field: "other"}),
            }
        )
    with pytest.raises(PendingRouteStateUnavailable):
        service.resume_document_identity_v4_with_token(
            pending_state_id=issued.state.pending_state_id,
            resume_token=token,
            envelope=followup,
            goal_registry=registry,
            now=NOW + timedelta(seconds=1),
        )
    assert (
        store.find_open(
            actor_id=issued.state.actor_id,
            session_id=issued.state.conversation_session_id,
            now=NOW + timedelta(seconds=1),
        )
        is not None
    )


def test_v4_read_only_resume_rejects_v3_and_expired_state(tmp_path) -> None:
    service, _, envelope, issued = _open_v4(tmp_path)
    with pytest.raises(PendingRouteStateUnavailable):
        service.resume_document_identity_v4_with_token(
            pending_state_id=issued.state.pending_state_id,
            resume_token=issued.resume_token,
            envelope=_followup(envelope),
            goal_registry=_GOAL_REGISTRY,
            now=issued.state.expires_at,
        )

    old_path = tmp_path / "old"
    old_path.mkdir()
    old_service, _, _, old_envelope, old_issued = _open(old_path)
    with pytest.raises(PendingRouteStateUnavailable):
        old_service.resume_document_identity_v4_with_token(
            pending_state_id=old_issued.state.pending_state_id,
            resume_token=old_issued.resume_token,
            envelope=_followup(old_envelope),
            goal_registry=_GOAL_REGISTRY,
            now=NOW + timedelta(seconds=1),
        )


def test_v4_service_denied_scope_never_opens_state_or_reads_catalog(tmp_path) -> None:
    candidate, envelope, packet = _case()
    source = _source(second_name="another-manual.pdf")
    store = _store(tmp_path)
    service = RouteClarificationService(store)
    with pytest.raises(PendingRouteStateUnavailable, match="authorization unavailable"):
        service.open_document_identity_goals_v4(
            envelope=envelope,
            packet=packet,
            resolved=_resolved(candidate, (None, None)),
            goal_ids={"g1": "goal:1", "g2": "goal:2"},
            requirement_ids={"g1": "req:1", "g2": "req:2"},
            goal_registry=_GOAL_REGISTRY,
            authorization=AuthorizedScopeService(_registry_for_documents(include_second=False)),
            snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
                source,
                clock=lambda: NOW + timedelta(seconds=1),
            ),
            document_available=lambda _kb, _doc: True,
            route_plan_id="route:docs",
            grant_id="grant:docs",
            scope_intent=ScopeIntent(
                requested_resource_refs=envelope.requested_resources,
                derivation="explicit_user_selection",
            ),
            now=NOW,
        )
    assert source.calls == []
    assert (
        store.find_open(
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
            now=NOW,
        )
        is None
    )


def test_v4_state_roundtrip_preserves_initial_binding_and_v3_dispatch(tmp_path) -> None:
    state, old, old_store = _v4(tmp_path)
    assert state.authorization_grant_hash is None
    assert state.confirmed_document_identities[0].goal_id == "goal:1"
    assert "差旅制度.pdf" not in state.model_dump_json()
    assert "doc-a" not in state.confirmed_document_identities[0].model_dump_json()
    assert (
        type(
            old_store.get_for_resume(
                pending_state_id=old.pending_state_id,
                actor_id=old.actor_id,
                session_id=old.conversation_session_id,
                now=NOW,
            )
        )
        is PendingRouteStateV3
    )

    v4_path = tmp_path / "v4"
    v4_path.mkdir()
    store = _store(v4_path)
    store.create(state)
    loaded = store.get_for_resume(
        pending_state_id=state.pending_state_id,
        actor_id=state.actor_id,
        session_id=state.conversation_session_id,
        now=NOW + timedelta(seconds=1),
    )
    assert type(loaded) is PendingRouteStateV4
    assert loaded.state_hash == state.state_hash
    with pytest.raises(PendingRouteStateUnavailable):
        RouteClarificationService(store).resume_document_identity_with_token(
            pending_state_id=state.pending_state_id,
            resume_token=TOKEN,
            envelope=_case()[1],
            goal_registry=_GOAL_REGISTRY,
            now=NOW,
        )


@pytest.mark.parametrize("tamper", ["missing_initial", "target_confirmed", "wrong_seal"])
def test_v4_state_rejects_incomplete_or_mismatched_identity(tmp_path, tamper: str) -> None:
    state, _, _ = _v4(tmp_path)
    payload = state.model_dump(mode="json")
    if tamper == "missing_initial":
        payload["confirmed_document_identities"] = []
    elif tamper == "target_confirmed":
        target = dict(payload["confirmed_document_identities"][0])
        target.update(goal_id="goal:2", requirement_id="req:2", candidate_id="g2")
        payload["confirmed_document_identities"].append(target)
    else:
        payload["authorization_scope_seal"]["original_grant_ref"]["grant_hash"] = "f" * 64
    with pytest.raises(ValidationError, match="document identity|seal"):
        PendingRouteStateV4.model_validate(payload)


def test_v3_cannot_be_silently_superseded_by_v4(tmp_path) -> None:
    state, old, store = _v4(tmp_path)
    successor = state.model_copy(
        update={
            "pending_state_id": "pending-doc-2",
            "previous_pending_state_id": old.pending_state_id,
            "route_plan_revision": old.route_plan_revision + 1,
            "attempt": old.attempt + 1,
        }
    )
    with pytest.raises(PendingRouteStateConflict, match="version"):
        store.supersede(old, successor, expected_state_hash=old.state_hash)
