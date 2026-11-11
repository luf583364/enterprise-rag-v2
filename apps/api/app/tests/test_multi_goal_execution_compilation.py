"""P5 binding step: verified Goal instances remain non-executable until node compilation."""

from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
)
from app.domain.agent_run.goal_execution_resolution import (
    ExecutionResolutionError,
    GoalExecutionResolutionV2,
)
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.tests.test_multi_goal_route_plan_v3 import GOAL_IDS, _proof, _GOAL_REGISTRY
from app.tests.test_multi_goal_clarification import NOW as CLARIFICATION_NOW, _service_and_inputs
from app.tests.test_multi_goal_route_plan_composition import _service as _route_service


def _resolve(*, available: frozenset[str] = frozenset({"knowledge_search"}), now=NOW):
    plan, grant, envelope, packet, resolved, decision = _proof()
    result = GoalExecutionResolver(
        RoutePlanValidator(_GOAL_REGISTRY),
        clock=lambda: now,
    ).resolve_v3_bindings(
        plan=plan,
        grant=grant,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=GOAL_IDS,
        validator=MultiGoalRoutePlanValidator(_GOAL_REGISTRY),
        available_capability_ids=available,
        document_decision=decision,
    )
    return result, grant


def test_verified_same_type_goals_keep_distinct_identity_and_grant_pin() -> None:
    result, grant = _resolve()
    assert result.schema_version == "goal-execution-resolution.v2"
    assert result.goal_ids == ("goal:1", "goal:2")
    assert [item.requirement_id for item in result.bindings] == ["g1", "g2"]
    assert [item.disposition for item in result.bindings] == ["candidate", "candidate"]
    assert result.bindings[0].goal_grant_hash != result.bindings[1].goal_grant_hash
    assert result.grant_hash == grant.grant_hash
    assert not hasattr(result, "target")


def test_unpublished_capability_is_preserved_as_unavailable_not_remapped() -> None:
    result, _ = _resolve(available=frozenset())
    assert result.goal_ids == ("goal:1", "goal:2")
    assert all(item.disposition == "unavailable" for item in result.bindings)
    assert all(not item.capability_ids for item in result.bindings)


def test_v3_order_goal_cannot_use_legacy_database_access_even_if_tool_is_published() -> None:
    route, grant, envelope, packet, resolved, _ = _proof()
    order_goal = route.goals[0].model_copy(
        update={
            "goal_type": "business.order.lookup",
            "domain": "business",
        }
    )
    route = route.model_copy(update={"goals": (order_goal, route.goals[1])})
    order_grant = grant.goal_grants[0].model_copy(
        update={
            "goal_type": "business.order.lookup",
            "authorized_capability_ids": ("business_lookup",),
        }
    )
    grant = grant.model_copy(update={"goal_grants": (order_grant, grant.goal_grants[1])})

    class AlreadyVerified:
        def validate_v3(self, plan, **_kwargs):
            return plan

    result = GoalExecutionResolver(
        RoutePlanValidator(_GOAL_REGISTRY),
        clock=lambda: NOW,
    ).resolve_v3_bindings(
        plan=route,
        grant=grant,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=GOAL_IDS,
        validator=AlreadyVerified(),
        available_capability_ids=frozenset({"business_lookup", "knowledge_search"}),
    )
    assert result.bindings[0].disposition == "unavailable"
    assert result.bindings[0].capability_ids == ()


def test_expired_instance_grant_cannot_be_bound() -> None:
    _, grant = _resolve()
    with pytest.raises(ExecutionResolutionError, match="SCOPE_GRANT_EXPIRED"):
        _resolve(now=grant.expires_at + timedelta(seconds=1))


def test_binding_hash_and_goal_identity_cannot_be_silently_rewritten() -> None:
    result, _ = _resolve()
    payload = result.model_dump(mode="json")
    payload["bindings"][1]["goal_id"] = "goal:1"
    with pytest.raises(ValidationError):
        GoalExecutionResolutionV2.model_validate(payload)
    payload = result.model_dump(mode="json")
    payload["release_id"] = "release:forged"
    with pytest.raises(ValidationError, match="content hash mismatch"):
        GoalExecutionResolutionV2.model_validate(payload)


@pytest.mark.parametrize(
    "dependent,expected",
    [
        (False, ("needs_clarification", "candidate")),
        (True, ("needs_clarification", "blocked")),
    ],
)
def test_clarification_only_binds_independent_ready_goals(
    tmp_path, dependent: bool, expected: tuple[str, str]
) -> None:
    _, _, _, _, envelope, packet, resolved, opened = _service_and_inputs(
        tmp_path,
        dependent=dependent,
    )
    goal_ids = {"g1": "goal-1", "g2": "goal-2"}
    route = _route_service().compose_v3(
        packet=packet,
        envelope=envelope,
        resolved=resolved,
        grant=opened.grant,
        goal_ids=goal_ids,
        goal_registry=_GOAL_REGISTRY,
        pending=opened.pending,
    )
    bound = GoalExecutionResolver(
        RoutePlanValidator(_GOAL_REGISTRY),
        clock=lambda: CLARIFICATION_NOW + timedelta(seconds=1),
    ).resolve_v3_bindings(
        plan=route,
        grant=opened.grant,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=goal_ids,
        validator=MultiGoalRoutePlanValidator(_GOAL_REGISTRY),
        available_capability_ids=frozenset({"descriptive_analytics"}),
        pending_state=opened.pending.state,
    )
    assert route.disposition == "clarify"
    assert tuple(item.disposition for item in bound.bindings) == expected
    assert bound.pending_state_hash == opened.pending.state.state_hash
    assert bound.route_disposition == "clarify"
    assert all(
        not item.capability_ids for item in bound.bindings if item.disposition != "candidate"
    )


def test_clarification_requires_current_verified_pending_state(tmp_path) -> None:
    _, _, _, _, envelope, packet, resolved, opened = _service_and_inputs(tmp_path)
    goal_ids = {"g1": "goal-1", "g2": "goal-2"}
    route = _route_service().compose_v3(
        packet=packet,
        envelope=envelope,
        resolved=resolved,
        grant=opened.grant,
        goal_ids=goal_ids,
        goal_registry=_GOAL_REGISTRY,
        pending=opened.pending,
    )
    resolver = GoalExecutionResolver(
        RoutePlanValidator(_GOAL_REGISTRY),
        clock=lambda: CLARIFICATION_NOW,
    )
    kwargs = dict(
        plan=route,
        grant=opened.grant,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=goal_ids,
        validator=MultiGoalRoutePlanValidator(_GOAL_REGISTRY),
        available_capability_ids=frozenset({"descriptive_analytics"}),
    )
    with pytest.raises(ExecutionResolutionError, match="PENDING_STATE_REQUIRED"):
        resolver.resolve_v3_bindings(**kwargs)
    tampered = opened.pending.state.model_copy(
        update={
            "goal_states": tuple(
                item.model_copy(update={"status": "ready"}) if item.goal_id == "goal-1" else item
                for item in opened.pending.state.goal_states
            ),
        }
    )
    with pytest.raises(ExecutionResolutionError, match="ROUTE_PLAN_INVALID"):
        resolver.resolve_v3_bindings(**kwargs, pending_state=tampered)
