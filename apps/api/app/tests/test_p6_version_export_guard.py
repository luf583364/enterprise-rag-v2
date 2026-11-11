"""Version and product export requests cannot invent governed data sources."""

import json
from datetime import date

from app.application.access.authorized_scope_service import AuthorizedScopeService
from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.execution.multi_goal_execution_plan_compiler import (
    MultiGoalExecutionPlanCompiler,
)
from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
)
from app.application.query_routing.route_plan_service import RoutePlanService
from app.domain.agent_run.resolver import DeterministicResolver
from app.domain.agent_run.understanding import parse_understanding_candidate_v2
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.tests.test_authorized_scope_grant import NOW, _registry
from app.tests.test_multi_goal_scope_issuance import (
    _GOAL_REGISTRY,
    _query_context,
    _resolved,
)


def test_two_version_request_clarifies_only_its_own_goal():
    from app.tests.test_multi_goal_slot_isolation import _goal, _packet

    query = "比较新版和旧版差旅制度；查订单 RD12345678"
    candidate = parse_understanding_candidate_v2(
        json.dumps(
            {
                "schema_version": "understanding-candidate.v2",
                "workspace_candidate": "hybrid",
                "task_candidate": "multi_goal",
                "goal_candidates": [
                    _goal(query, "比较新版和旧版差旅制度", 1, "knowledge.question_answer"),
                    _goal(query, "查订单 RD12345678", 2),
                ],
                "unmapped_requirements": [],
                "deliverable_spec": {"response_mode": "answer_only"},
                "confidence": 0.95,
            }
        ),
        effective_query=query,
    )
    from app.tests.test_multi_goal_slot_isolation import _REGISTRY

    result = DeterministicResolver(reference_date=date(2026, 9, 29)).resolve_goals(
        candidate,
        _packet(query),
        goal_registry=_REGISTRY,
    )
    assert result.missing_by_goal == (("g1", ("version_basis",)),)
    assert result.goal_resolutions[1].resolved_slot_refs


def test_unregistered_product_export_retains_its_requirement_without_a_grant():
    from app.tests.test_multi_goal_slot_isolation import _candidate, _goal, _resolve

    query = "查订单 RD12345678；导出产品清单"
    export = _goal(query, "导出产品清单", 2, "delivery.product_export")
    export["output_intent"] = "export"
    result = _resolve(
        query,
        _candidate(
            query,
            [
                _goal(query, "查订单 RD12345678", 1),
                export,
            ],
        ),
    )
    assert tuple(goal.candidate_id for goal in result.candidate.goal_candidates) == ("g1",)
    assert result.goal_resolutions[0].missing_requirements == ()
    assert [
        (item.candidate_id, item.ordinal, item.safe_reason_code)
        for item in result.candidate.unmapped_requirements
    ] == [
        ("g2", 2, "UNREGISTERED_GOAL"),
    ]


def test_export_intent_cannot_schedule_an_unrelated_business_tool():
    candidate, envelope, packet = _query_context(
        (
            (
                "导出产品清单",
                "business.descriptive_analysis",
            ),
        )
    )
    candidate = candidate.model_copy(
        update={
            "goal_candidates": (
                candidate.goal_candidates[0].model_copy(update={"output_intent": "export"}),
            )
        }
    )
    resolved = _resolved(candidate, ("company-toray",))
    grant = AuthorizedScopeService(_registry()).authorize_goal_instances(
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids={"g1": "goal:1"},
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:export-unready",
        issued_at=NOW,
    )
    assert grant.scope_outcome == "full"
    validator = RoutePlanValidator(_GOAL_REGISTRY)
    route = RoutePlanService(
        goal_routing=None,
        validator=validator,
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    ).compose_v3(
        packet=packet,
        envelope=envelope,
        resolved=resolved,
        grant=grant,
        goal_ids={"g1": "goal:1"},
        goal_registry=_GOAL_REGISTRY,
    )

    class ExistingAnalyticsTool:
        capability_id = "descriptive_analytics"
        tool_name = "descriptive_analytics"
        output_type = "aggregate_metrics.v1"

    result = MultiGoalExecutionPlanCompiler(
        resolver=GoalExecutionResolver(validator, clock=lambda: NOW),
        validator=MultiGoalRoutePlanValidator(_GOAL_REGISTRY),
        goal_tools=(ExistingAnalyticsTool(),),
    ).compile(
        route=route,
        grant=grant,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids={"g1": "goal:1"},
        max_calls=1,
        max_elapsed_ms=20_000,
    )
    assert result.plan is None
    assert result.decisions[0].disposition == "unavailable"
    assert result.resolution.bindings[0].capability_ids == ()
