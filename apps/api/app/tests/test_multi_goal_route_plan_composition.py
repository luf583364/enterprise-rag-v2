"""Opt-in RoutePlanService v3 composition uses one existing route owner."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest

from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.access.authorized_scope_service import AuthorizedScopeService
from app.application.query_routing.route_plan_service import (
    MultiGoalRouteCompositionUnavailable,
    RoutePlanService,
)
from app.domain.query_routing.route_plan_validator import RoutePlanValidationError
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.query_routing.query_envelope import RequestedResources
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.tests.test_authorized_knowledge_base_snapshot import NOW, FakeSnapshotSource
from app.tests.test_multi_goal_document_authorization import (
    _issue,
    _record_with_documents,
    _registry_for_documents,
    _same_goal_subject_case,
    _source,
)
from app.tests.test_multi_goal_clarification import _followup, _service_and_inputs
from app.domain.agent_run.resolver import ResolvedGoalsV1
from app.tests.test_multi_goal_route_plan_v3 import GOAL_IDS, _proof
from app.tests.test_multi_goal_scope_issuance import (
    _GOAL_REGISTRY,
    _query_context,
    _resolved,
)


class _NeverCalledRouting:
    def route(self, **_kwargs):
        raise AssertionError("the current chat route must not be called by opt-in composition")


def _service() -> RoutePlanService:
    return RoutePlanService(
        goal_routing=_NeverCalledRouting(),
        validator=RoutePlanValidator(_GOAL_REGISTRY),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    )


def test_existing_route_owner_composes_and_validates_two_document_goals() -> None:
    _, grant, envelope, packet, resolved, decision = _proof()
    route = _service().compose_v3(
        packet=packet,
        envelope=envelope,
        resolved=resolved,
        grant=grant,
        goal_ids=GOAL_IDS,
        goal_registry=_GOAL_REGISTRY,
        document_decision=decision,
    )
    assert route.schema_version == "route-plan.v3"
    assert [item.requirement_id for item in route.goals] == ["g1", "g2"]
    assert route.scope.authorized_scope_grant_ref.grant_hash == grant.grant_hash


def test_one_goal_two_exact_document_subjects_compose_only_with_pair_proof() -> None:
    candidate, envelope, packet = _same_goal_subject_case()
    decision = AuthorizedScopeService(
        _registry_for_documents()
    ).authorize_goal_document_subjects_v2(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, (None,)),
        goal_ids={"g1": "goal:1"},
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:subjects",
        issued_at=NOW,
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            _source(),
            clock=lambda: NOW + timedelta(seconds=1),
        ),
        document_available=lambda _kb, _doc: True,
    )
    kwargs = dict(
        packet=packet,
        envelope=envelope,
        resolved=_resolved(candidate, (None,)),
        grant=decision.grant,
        goal_ids={"g1": "goal:1"},
        goal_registry=_GOAL_REGISTRY,
    )
    route = _service().compose_v3(**kwargs, document_decision=decision)
    assert route.disposition == "proceed"
    assert [item.subject_id for item in route.goals[0].subjects] == [
        "subject-1",
        "subject-2",
    ]
    with pytest.raises(RoutePlanValidationError, match="DOCUMENT_LINEAGE_MISMATCH"):
        _service().compose_v3(**kwargs)


def test_ten_same_type_goals_and_dependency_survive_composition() -> None:
    document_ids = tuple(f"doc-{i:02d}" for i in range(10))
    candidate, envelope, packet = _query_context(
        tuple((f"总结《制度{i:02d}.pdf》", "knowledge.question_answer") for i in range(10))
    )
    last = candidate.goal_candidates[-1].model_copy(update={"depends_on_candidate_ids": ("g9",)})
    candidate = candidate.model_copy(
        update={"goal_candidates": (*candidate.goal_candidates[:-1], last)}
    )
    envelope = envelope.model_copy(
        update={
            "requested_resources": RequestedResources(
                selection_mode="scoped",
                knowledge_base_ids=("kb-a",),
                document_ids=document_ids,
            )
        }
    )
    payload = _registry_for_documents(include_second=False).model_dump(mode="json")
    payload["sources"][0]["document_ids"] = document_ids
    registry = AgentRunRegistry.model_validate(payload)
    source = FakeSnapshotSource(
        (
            _record_with_documents(
                "kb-a",
                tuple(
                    (document_id, f"制度{i:02d}.pdf", True)
                    for i, document_id in enumerate(document_ids)
                ),
            ),
        )
    )
    ids = {f"g{i + 1}": f"goal:{i + 1}" for i in range(10)}
    resolved = _resolved(candidate, (None,) * 10)
    decision = AuthorizedScopeService(registry).authorize_goal_document_instances(
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=ids,
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:ten",
        issued_at=NOW,
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            source,
            clock=lambda: NOW + timedelta(seconds=1),
        ),
        document_available=lambda _kb, _doc: True,
    )
    route = _service().compose_v3(
        packet=packet,
        envelope=envelope,
        resolved=resolved,
        grant=decision.grant,
        goal_ids=ids,
        goal_registry=_GOAL_REGISTRY,
        document_decision=decision,
    )
    assert len(route.goals) == 10
    assert route.goals[-1].depends_on_goal_ids == ("goal:9",)
    assert [item.requirement_id for item in route.goals] == list(ids)
    assert [item.document_ids for item in decision.grant.goal_grants] == [
        (document_id,) for document_id in document_ids
    ]


def test_missing_document_receipt_or_unproven_local_constraint_cannot_compose() -> None:
    _, grant, envelope, packet, resolved, _ = _proof()
    with pytest.raises(ValueError, match="DOCUMENT_LINEAGE_MISMATCH"):
        _service().compose_v3(
            packet=packet,
            envelope=envelope,
            resolved=resolved,
            grant=grant,
            goal_ids=GOAL_IDS,
            goal_registry=_GOAL_REGISTRY,
        )
    first = resolved.goal_resolutions[0].model_copy(
        update={"missing_requirements": ("version_basis",)}
    )
    unresolved = resolved.model_copy(
        update={"goal_resolutions": (first, resolved.goal_resolutions[1])}
    )
    with pytest.raises(MultiGoalRouteCompositionUnavailable, match="PENDING_STATE_MISMATCH"):
        _service().compose_v3(
            packet=packet,
            envelope=envelope,
            resolved=unresolved,
            grant=grant,
            goal_ids=GOAL_IDS,
            goal_registry=_GOAL_REGISTRY,
            document_decision=_issue()[0],
        )


@pytest.mark.parametrize(
    "dependent,blocked_by",
    [
        (False, ()),
        (True, ("req-1",)),
    ],
)
def test_existing_pending_goal_states_bind_one_clarify_route(
    tmp_path, dependent: bool, blocked_by: tuple[str, ...]
) -> None:
    _, _, _, _, envelope, packet, resolved, opened = _service_and_inputs(
        tmp_path, dependent=dependent
    )
    route = _service().compose_v3(
        packet=packet,
        envelope=envelope,
        resolved=resolved,
        grant=opened.grant,
        goal_ids={"g1": "goal-1", "g2": "goal-2"},
        goal_registry=_GOAL_REGISTRY,
        pending=opened.pending,
    )
    assert route.disposition == "clarify"
    assert route.policy_summary.missing_requirements == ("time_scope",)
    assert [item.requirement_id for item in route.goals] == ["req-1", "req-2"]
    assert route.goals[1].blocked_by_requirement_ids == blocked_by
    assert opened.goal_states[1].status == ("blocked" if dependent else "ready")
    assert route.clarification.pending_route_state_ref == opened.pending.state.pending_state_id
    with pytest.raises(ValueError, match="ROUTE_PLAN_VERSION_UNSUPPORTED"):
        RoutePlanValidator(_GOAL_REGISTRY).validate(route, grant=opened.grant)


@pytest.mark.parametrize("tamper", ["grant_hash", "resume_token"])
def test_clarify_route_refuses_changed_pending_lineage(tmp_path, tamper: str) -> None:
    _, _, _, _, envelope, packet, resolved, opened = _service_and_inputs(tmp_path)
    pending = opened.pending
    if tamper == "grant_hash":
        pending = pending.model_copy(
            update={
                "state": pending.state.model_copy(update={"authorization_grant_hash": "f" * 64})
            }
        )
    else:
        pending = pending.model_copy(
            update={"resume_token": "wrong-resume-token-with-enough-length"}
        )
    with pytest.raises(RoutePlanValidationError, match="PENDING_STATE_MISMATCH"):
        _service().compose_v3(
            packet=packet,
            envelope=envelope,
            resolved=resolved,
            grant=opened.grant,
            goal_ids={"g1": "goal-1", "g2": "goal-2"},
            goal_registry=_GOAL_REGISTRY,
            pending=pending,
        )


@pytest.mark.parametrize("resolved_after", [False, True])
def test_followup_route_keeps_requirement_ids_and_lineage(tmp_path, resolved_after: bool) -> None:
    clarification, _, _, authorization, envelope, packet, resolved, opened = _service_and_inputs(
        tmp_path, dependent=True
    )
    previous = opened.pending.state
    envelope, packet = _followup(envelope, packet)
    first = resolved.goal_resolutions[0].model_copy(
        update={
            "missing_requirements": () if resolved_after else ("time_scope",),
            "resolved_slot_refs": ("slot:time_scope:2020",)
            if resolved_after
            else ("slot:partial:1",),
        }
    )
    updated = ResolvedGoalsV1(
        candidate=resolved.candidate,
        goal_resolutions=(first, resolved.goal_resolutions[1]),
    )
    transition = clarification.advance_goals(
        pending_state_id=previous.pending_state_id,
        resume_token=opened.pending.resume_token,
        envelope=envelope,
        packet=packet,
        resolved=updated,
        affected_goal_ids=frozenset({"goal-1"}),
        goal_registry=_GOAL_REGISTRY,
        authorization=authorization,
        grant_id="grant-2",
        now=NOW + timedelta(seconds=1),
    )
    route = _service().compose_v3(
        packet=packet,
        envelope=envelope,
        resolved=updated,
        grant=transition.grant,
        goal_ids={"g1": "goal-1", "g2": "goal-2"},
        goal_registry=_GOAL_REGISTRY,
        pending=transition.pending,
        previous_pending_state=previous,
        transition=transition,
    )
    assert route.revision == 2
    assert route.route_plan_id == previous.route_plan_id
    assert route.lineage.previous_route_plan_id == previous.route_plan_id
    assert route.lineage.previous_route_plan_revision == 1
    assert route.lineage.resumes_pending_state_id == previous.pending_state_id
    assert route.lineage.caused_by_trace_id == previous.current_trace_id
    assert [goal.requirement_id for goal in route.goals] == ["req-1", "req-2"]
    assert route.disposition == ("proceed" if resolved_after else "clarify")
    assert route.goals[1].blocked_by_requirement_ids == (() if resolved_after else ("req-1",))
    with pytest.raises(ValueError, match="ROUTE_PLAN_VERSION_UNSUPPORTED"):
        RoutePlanValidator(_GOAL_REGISTRY).validate(route, grant=transition.grant)


@pytest.mark.parametrize("tamper", ["route_plan", "actor", "release", "requirement"])
def test_followup_route_rejects_missing_or_forged_previous_state(tmp_path, tamper: str) -> None:
    clarification, _, _, authorization, envelope, packet, resolved, opened = _service_and_inputs(
        tmp_path
    )
    previous = opened.pending.state
    envelope, packet = _followup(envelope, packet)
    transition = clarification.advance_goals(
        pending_state_id=previous.pending_state_id,
        resume_token=opened.pending.resume_token,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        affected_goal_ids=frozenset({"goal-1"}),
        goal_registry=_GOAL_REGISTRY,
        authorization=authorization,
        grant_id="grant-2",
        now=NOW + timedelta(seconds=1),
    )
    kwargs = dict(
        packet=packet,
        envelope=envelope,
        resolved=resolved,
        grant=transition.grant,
        goal_ids={"g1": "goal-1", "g2": "goal-2"},
        goal_registry=_GOAL_REGISTRY,
        pending=transition.pending,
        transition=transition,
    )
    with pytest.raises(
        MultiGoalRouteCompositionUnavailable, match="MULTI_GOAL_RESUME_PLAN_UNAVAILABLE"
    ):
        _service().compose_v3(**kwargs)
    if tamper == "route_plan":
        forged = previous.model_copy(update={"route_plan_id": "other-plan"})
    elif tamper == "actor":
        forged = previous.model_copy(update={"actor_id": "other-actor"})
    elif tamper == "release":
        forged = previous.model_copy(update={"release_id": "other-release"})
    else:
        altered = previous.goal_states[0].model_copy(update={"requirement_id": "other-req"})
        forged = previous.model_copy(update={"goal_states": (altered, previous.goal_states[1])})
    with pytest.raises(RoutePlanValidationError, match="PENDING_STATE_MISMATCH"):
        _service().compose_v3(**kwargs, previous_pending_state=forged)


@pytest.mark.parametrize("tamper", ["absent", "grant", "goal_state"])
def test_followup_route_requires_the_current_transition(tmp_path, tamper: str) -> None:
    clarification, _, _, authorization, envelope, packet, resolved, opened = _service_and_inputs(
        tmp_path
    )
    previous = opened.pending.state
    envelope, packet = _followup(envelope, packet)
    transition = clarification.advance_goals(
        pending_state_id=previous.pending_state_id,
        resume_token=opened.pending.resume_token,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        affected_goal_ids=frozenset({"goal-1"}),
        goal_registry=_GOAL_REGISTRY,
        authorization=authorization,
        grant_id="grant-2",
        now=NOW + timedelta(seconds=1),
    )
    if tamper == "absent":
        bad_transition = None
    elif tamper == "grant":
        bad_transition = replace(transition, grant=opened.grant)
    else:
        altered = transition.goal_states[0].model_copy(
            update={"resolved_slot_refs": ("slot:forged",)}
        )
        bad_transition = replace(transition, goal_states=(altered, transition.goal_states[1]))
    with pytest.raises(
        (MultiGoalRouteCompositionUnavailable, RoutePlanValidationError),
        match="PENDING_STATE_MISMATCH|MULTI_GOAL_RESUME_PLAN_UNAVAILABLE",
    ):
        _service().compose_v3(
            packet=packet,
            envelope=envelope,
            resolved=resolved,
            grant=transition.grant,
            goal_ids={"g1": "goal-1", "g2": "goal-2"},
            goal_registry=_GOAL_REGISTRY,
            pending=transition.pending,
            previous_pending_state=previous,
            transition=bad_transition,
        )
