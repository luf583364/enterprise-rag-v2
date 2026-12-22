"""P5c: exact instance-scope DAG compilation without invoking a tool."""

from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
)
from app.application.execution.multi_goal_execution_plan_compiler import (
    GoalPlanCompilationError,
    MultiGoalExecutionPlanCompiler,
)
from app.domain.agent_run.goal_execution_plan import GoalNodeScopeBindingV1
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.tests.test_multi_goal_clarification import (
    NOW as CLARIFICATION_NOW,
    _service_and_inputs,
)
from app.tests.test_multi_goal_route_plan_v3 import GOAL_IDS, _proof, _GOAL_REGISTRY
from app.tests.test_multi_goal_route_plan_composition import _service as _route_service


class _PublishedTestTool:
    def __init__(self, capability_id, tool_name, output_type):
        self.capability_id = capability_id
        self.tool_name = tool_name
        self.output_type = output_type

    async def execute_goal(self, invocation, dependencies, cancellation):
        raise AssertionError("compiler must not invoke a Goal tool")


def _compiler(*, now=NOW, tools=None):
    return MultiGoalExecutionPlanCompiler(
        resolver=GoalExecutionResolver(
            RoutePlanValidator(_GOAL_REGISTRY),
            clock=lambda: now,
        ),
        validator=MultiGoalRoutePlanValidator(_GOAL_REGISTRY),
        goal_tools=(
            _PublishedTestTool("knowledge_search", "knowledge_search", "document_excerpts.v1"),
        )
        if tools is None
        else tools,
    )


def test_same_type_goals_compile_distinct_scoped_nodes() -> None:
    route, grant, envelope, packet, resolved, document_decision = _proof()
    result = _compiler().compile(
        route=route,
        grant=grant,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=GOAL_IDS,
        document_decision=document_decision,
        max_calls=2,
        max_elapsed_ms=20_000,
    )
    assert result.plan is not None
    assert len(result.plan.nodes) == len(result.node_scopes) == 2
    assert [item.goal_id for item in result.node_scopes] == ["goal:1", "goal:2"]
    assert [item.disposition for item in result.decisions] == ["scheduled", "scheduled"]
    assert result.plan.max_calls == 2
    assert result.plan.max_elapsed_ms == 20_000
    assert result.node_scopes[0].goal_grant_hash != result.node_scopes[1].goal_grant_hash
    assert all(item.parent_grant_hash == grant.grant_hash for item in result.node_scopes)


def test_missing_tool_is_explicit_unavailable_and_no_plan_is_forged() -> None:
    route, grant, envelope, packet, resolved, document_decision = _proof()
    result = _compiler(tools=()).compile(
        route=route,
        grant=grant,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=GOAL_IDS,
        document_decision=document_decision,
        max_calls=2,
        max_elapsed_ms=20_000,
    )
    assert result.plan is None
    assert [item.disposition for item in result.decisions] == ["unavailable", "unavailable"]


def test_one_request_budget_is_not_multiplied_per_goal() -> None:
    route, grant, envelope, packet, resolved, document_decision = _proof()
    with pytest.raises(GoalPlanCompilationError, match="REQUEST_CALL_BUDGET_INSUFFICIENT"):
        _compiler().compile(
            route=route,
            grant=grant,
            envelope=envelope,
            packet=packet,
            resolved=resolved,
            goal_ids=GOAL_IDS,
            document_decision=document_decision,
            max_calls=1,
            max_elapsed_ms=20_000,
        )


@pytest.mark.parametrize(
    "dependent,expected",
    [
        (False, ("needs_clarification", "scheduled")),
        (True, ("needs_clarification", "blocked")),
    ],
)
def test_clarify_compiles_only_independent_ready_goal(tmp_path, dependent, expected) -> None:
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
    result = _compiler(
        now=CLARIFICATION_NOW + timedelta(seconds=1),
        tools=(
            _PublishedTestTool(
                "descriptive_analytics",
                "descriptive_analytics",
                "aggregate_metrics.v1",
            ),
        ),
    ).compile(
        route=route,
        grant=opened.grant,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=goal_ids,
        pending_state=opened.pending.state,
        max_calls=2,
        max_elapsed_ms=20_000,
    )
    assert tuple(item.disposition for item in result.decisions) == expected
    if dependent:
        assert result.plan is None
    else:
        assert result.plan is not None and len(result.plan.nodes) == 1


def test_node_scope_hash_cannot_be_silently_rewritten() -> None:
    route, grant, envelope, packet, resolved, document_decision = _proof()
    result = _compiler().compile(
        route=route,
        grant=grant,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=GOAL_IDS,
        document_decision=document_decision,
        max_calls=2,
        max_elapsed_ms=20_000,
    )
    payload = result.node_scopes[0].model_dump(mode="json")
    payload["release_id"] = "release:forged"
    with pytest.raises(ValidationError, match="content hash mismatch"):
        GoalNodeScopeBindingV1.model_validate(payload)


@pytest.mark.anyio
async def test_report_dependency_is_retained_for_verified_analysis_not_executed_as_tool():
    from app.application.access.authorized_scope_service import AuthorizedScopeService
    from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch
    from app.application.execution.multi_goal_execution_context import GoalToolExecutionContext
    from app.application.execution.plan_executor import PlanExecutor
    from app.application.query_routing.route_plan_service import RoutePlanService
    from app.domain.agent_run.goal_execution_result import GoalToolResponseV1
    from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
    from app.tests.test_authorized_scope_grant import _registry
    from app.tests.test_multi_goal_scope_issuance import _query_context, _resolved

    registry = GoalRegistry(
        registry_version="test-v1",
        goals=(
            *_GOAL_REGISTRY.goals,
            GoalDefinition(goal_type="delivery.report_request", domain="business"),
        ),
    )
    candidate, envelope, packet = _query_context(
        (
            ("分析东丽2020年销售额", "business.descriptive_analysis"),
            ("将前面的分析生成报告", "delivery.report_request"),
        )
    )
    candidate = candidate.model_copy(
        update={
            "goal_candidates": (
                candidate.goal_candidates[0],
                candidate.goal_candidates[1].model_copy(
                    update={
                        "depends_on_candidate_ids": ("g1",),
                        "output_intent": "report",
                    }
                ),
            )
        }
    )
    envelope = envelope.model_copy(
        update={
            "delivery_preference": envelope.delivery_preference.model_copy(
                update={"mode": "report"}
            )
        }
    )
    resolved = _resolved(candidate, ("company-toray", None))
    ids = {"g1": "goal:1", "g2": "goal:2"}
    grant = AuthorizedScopeService(_registry()).authorize_goal_instances(
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=ids,
        goal_registry=registry,
        grant_id="grant:report",
        issued_at=NOW,
    )
    validator = RoutePlanValidator(registry)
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
        goal_ids=ids,
        goal_registry=registry,
    )
    compiler = MultiGoalExecutionPlanCompiler(
        resolver=GoalExecutionResolver(validator, clock=lambda: NOW),
        validator=MultiGoalRoutePlanValidator(registry),
        goal_tools=(
            _PublishedTestTool(
                "descriptive_analytics", "descriptive_analytics", "aggregate_metrics.v1"
            ),
            _PublishedTestTool("report_generation", "report_generate", "document_excerpts.v1"),
        ),
    )
    result = compiler.compile(
        route=route,
        grant=grant,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=ids,
        max_calls=2,
        max_elapsed_ms=20_000,
    )
    assert [item.disposition for item in result.decisions] == ["scheduled", "delivery_only"]
    assert [node.tool_name for node in result.plan.nodes] == ["descriptive_analytics"]
    assert route.goals[1].depends_on_goal_ids == ("goal:1",)

    unavailable = MultiGoalExecutionPlanCompiler(
        resolver=GoalExecutionResolver(validator, clock=lambda: NOW),
        validator=MultiGoalRoutePlanValidator(registry),
        goal_tools=(
            _PublishedTestTool("report_generation", "report_generate", "document_excerpts.v1"),
        ),
    ).compile(
        route=route,
        grant=grant,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=ids,
        max_calls=2,
        max_elapsed_ms=20_000,
    )
    assert [item.disposition for item in unavailable.decisions] == ["unavailable", "blocked"]
    assert unavailable.plan is None

    class FailedAnalysisTool(_PublishedTestTool):
        async def execute_goal(self, invocation, dependencies, cancellation):
            return GoalToolResponseV1(status="failed", error_code="FAKE_FAILURE")

    failed_tool = FailedAnalysisTool(
        "descriptive_analytics",
        "descriptive_analytics",
        "aggregate_metrics.v1",
    )
    batch = await PlanExecutor(
        tools=(),
        goal_tools=(failed_tool,),
        goal_execution_enabled=True,
        clock=lambda: NOW,
    ).execute_goals(GoalToolExecutionContext(result, route, grant))
    status = build_goal_evidence_status_batch(
        route,
        result,
        batch,
        grant,
        assessed_at=NOW + timedelta(seconds=1),
    )
    assert [entry.outcome for entry in status.entries] == ["failed", "blocked"]
    assert all(not entry.evidence_ids and not entry.citation_ids for entry in status.entries)
    from app.application.conversation.chat_service import _goal_unexecuted_status_message

    message = _goal_unexecuted_status_message(unavailable, route, grant)
    assert "1. 当前没有已批准的执行能力" in message
    assert "2. 依赖目标尚未完成" in message
