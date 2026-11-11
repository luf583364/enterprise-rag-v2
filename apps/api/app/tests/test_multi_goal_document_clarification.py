"""A document identity gap opens one non-executable, goal-targeted pending state."""

from __future__ import annotations

from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.access.authorized_scope_service import AuthorizedScopeService
from app.application.query_routing.route_clarification_service import (
    RouteClarificationService,
    document_identity_question,
)
from app.domain.query_routing.pending_state import (
    PendingRouteStateUnavailable,
    PendingRouteStateV3,
)
from app.domain.query_routing.query_envelope import RequestedResources
from app.domain.query_routing.route_plan import ScopeIntent
from app.tests.test_authorized_knowledge_base_snapshot import NOW, FakeSnapshotSource
from app.tests.test_multi_goal_clarification import TOKEN, _store
from app.tests.test_multi_goal_document_authorization import (
    _case,
    _registry_for_documents,
    _source,
)
from app.tests.test_multi_goal_document_identity import _record_with_documents
from app.tests.test_multi_goal_scope_issuance import _GOAL_REGISTRY, _resolved


def _open(tmp_path, *, source=None, registry=None):
    candidate, envelope, packet = _case()
    source = source or _source(second_name="另一本手册.pdf")
    registry = registry or _registry_for_documents()
    store = _store(tmp_path)
    service = RouteClarificationService(
        store,
        token_factory=lambda: TOKEN,
        state_id_factory=lambda: "pending-doc-1",
    )
    issued = service.open_document_identity_goals(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, (None, None)),
        goal_ids={"g1": "goal:1", "g2": "goal:2"},
        requirement_ids={"g1": "req:1", "g2": "req:2"},
        goal_registry=_GOAL_REGISTRY,
        authorization=AuthorizedScopeService(registry),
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
    return service, store, source, envelope, issued


def test_document_gap_opens_one_goal_targeted_v3_state(tmp_path) -> None:
    service, store, _, envelope, issued = _open(tmp_path)
    state = issued.state
    assert isinstance(state, PendingRouteStateV3)
    assert state.authorization_grant_hash is None
    assert state.authorization_ceiling_grant_ref.grant_version != "authorized-scope-grant.v3"
    assert state.clarification_target_goal_id == "goal:2"
    assert state.clarification_target_requirement_id == "req:2"
    assert [goal.status for goal in state.goal_states] == ["ready", "needs_clarification"]
    assert state.missing_requirements == ("document_identity",)
    assert document_identity_question(state) == "请明确第 2 项所指的文档完整名称。"
    assert state.expires_at <= state.authorization_ceiling_grant_ref.expires_at
    assert "另一本手册.pdf" not in state.model_dump_json()
    assert issued.resume_token not in state.model_dump_json()
    restored = store.get_for_resume(
        pending_state_id=state.pending_state_id,
        actor_id=state.actor_id,
        session_id=state.conversation_session_id,
        now=NOW,
    )
    assert isinstance(restored, PendingRouteStateV3)
    assert restored.state_hash == state.state_hash
    forged = state.model_dump(mode="json")
    forged["authorization_grant_hash"] = "f" * 64
    with pytest.raises(ValidationError, match="unbound target"):
        PendingRouteStateV3.model_validate(forged)
    forged = state.model_dump(mode="json")
    forged["clarification_target_goal_id"] = "goal:1"
    with pytest.raises(ValidationError, match="unbound target"):
        PendingRouteStateV3.model_validate(forged)
    forged = state.model_dump(mode="json")
    forged["authorization_ceiling_grant_ref"]["authorization_revalidate_at"] = (
        NOW + timedelta(seconds=1)
    ).isoformat()
    with pytest.raises(ValidationError, match="unbound target"):
        PendingRouteStateV3.model_validate(forged)
    with pytest.raises(PendingRouteStateUnavailable):
        service.resume_goals_with_token(
            pending_state_id=state.pending_state_id,
            resume_token=issued.resume_token,
            envelope=envelope,
            goal_registry=_GOAL_REGISTRY,
            now=NOW,
        )


def test_two_missing_documents_target_only_first_goal(tmp_path) -> None:
    source = FakeSnapshotSource(
        (
            _record_with_documents("kb-a", (("doc-a", "另一份制度.pdf", True),)),
            _record_with_documents("kb-b", (("doc-b", "另一本手册.pdf", True),)),
        )
    )
    _, _, _, _, issued = _open(tmp_path, source=source)
    state = issued.state
    assert isinstance(state, PendingRouteStateV3)
    assert [goal.status for goal in state.goal_states] == [
        "needs_clarification",
        "needs_clarification",
    ]
    assert state.clarification_target_goal_id == "goal:1"
    assert document_identity_question(state) == "请明确第 1 项所指的文档完整名称。"


def _followup(envelope):
    return envelope.model_copy(
        update={
            "request_context": envelope.request_context.model_copy(
                update={
                    "request_id": "request-2",
                    "trace_id": "request-2",
                }
            ),
            "query_input": envelope.query_input.model_copy(
                update={
                    "raw_query": "产品手册.pdf",
                }
            ),
        }
    )


def test_v3_read_only_resume_keeps_one_target_and_original_state(tmp_path) -> None:
    service, store, _, envelope, issued = _open(tmp_path)
    resumed = service.resume_document_identity_with_token(
        pending_state_id=issued.state.pending_state_id,
        resume_token=issued.resume_token,
        envelope=_followup(envelope),
        goal_registry=_GOAL_REGISTRY,
        now=NOW + timedelta(seconds=1),
    )
    assert resumed.state_hash == issued.state.state_hash
    assert resumed.clarification_target_goal_id == "goal:2"
    assert (
        store.find_open(
            actor_id=issued.state.actor_id,
            session_id=issued.state.conversation_session_id,
            now=NOW + timedelta(seconds=1),
        ).state_hash
        == issued.state.state_hash
    )


@pytest.mark.parametrize(
    "tamper",
    [
        "token",
        "actor",
        "session",
        "release",
        "authorization_revision",
        "resources",
    ],
)
def test_v3_read_only_resume_rejects_changed_boundary(tmp_path, tamper: str) -> None:
    service, store, _, envelope, issued = _open(tmp_path)
    followup = _followup(envelope)
    token = issued.resume_token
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
    elif tamper == "release":
        followup = followup.model_copy(
            update={
                "runtime_snapshot": followup.runtime_snapshot.model_copy(
                    update={
                        "release_id": "other-release",
                    }
                ),
            }
        )
    elif tamper == "authorization_revision":
        followup = followup.model_copy(
            update={
                "actor_context": followup.actor_context.model_copy(
                    update={
                        "authorization_revision": followup.actor_context.authorization_revision + 1,
                    }
                ),
            }
        )
    else:
        followup = followup.model_copy(
            update={
                "requested_resources": RequestedResources(
                    selection_mode="scoped",
                    knowledge_base_ids=("kb-a",),
                    document_ids=("doc-a",),
                ),
            }
        )
    with pytest.raises(PendingRouteStateUnavailable):
        service.resume_document_identity_with_token(
            pending_state_id=issued.state.pending_state_id,
            resume_token=token,
            envelope=followup,
            goal_registry=_GOAL_REGISTRY,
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


def test_v3_read_only_resume_rejects_expired_ceiling(tmp_path) -> None:
    service, _, _, envelope, issued = _open(tmp_path)
    with pytest.raises(PendingRouteStateUnavailable):
        service.resume_document_identity_with_token(
            pending_state_id=issued.state.pending_state_id,
            resume_token=issued.resume_token,
            envelope=_followup(envelope),
            goal_registry=_GOAL_REGISTRY,
            now=issued.state.expires_at,
        )
