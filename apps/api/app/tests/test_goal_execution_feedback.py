"""Exercise capability admission and bounded recovery through the real Goal scheduler."""

from collections import Counter

import pytest

from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.execution.multi_goal_execution_context import GoalToolExecutionContext
from app.application.execution.multi_goal_execution_plan_compiler import (
    MultiGoalExecutionPlanCompiler,
)
from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
)
from app.application.execution.plan_executor import PlanExecutor
from app.domain.agent_run.execution_result import DocumentExcerpt, DocumentExcerptsPayload
from app.domain.agent_run.goal_execution_result import GoalToolResponseV1
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.domain.retrieval.errors import RetrievalOperationalError
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.tests.test_multi_goal_route_plan_v3 import GOAL_IDS, _GOAL_REGISTRY, _proof


class _KnowledgeTool:
    tool_name = capability_id = "knowledge_search"
    output_type = "document_excerpts.v1"
    supports_goal_dependencies = False

    def __init__(self, *, error=None, persistent=False, empty=False):
        self.error, self.persistent, self.empty = error, persistent, empty
        self.calls = []
        self.attempts = Counter()

    async def execute_goal(self, invocation, dependencies, cancellation):
        self.calls.append(invocation)
        self.attempts[invocation.goal_id] += 1
        if self.error is not None and (self.persistent or self.attempts[invocation.goal_id] == 1):
            raise self.error
        if self.empty:
            return GoalToolResponseV1(status="empty")
        scope = invocation.scope.goal_grant
        return GoalToolResponseV1(
            status="ok",
            typed_payload=DocumentExcerptsPayload(
                excerpts=(
                    DocumentExcerpt(
                        excerpt_id=f"excerpt:{invocation.goal_id}",
                        source_type="chunk",
                        text="Approved synthetic company information.",
                        knowledge_base_id=scope.knowledge_base_ids[0],
                        file_id=scope.document_ids[0],
                    ),
                )
            ),
        )


def _context(tool, *, enabled=True, dependent=False, max_calls=3, result_binding=False):
    route, grant, envelope, packet, resolved, decision = _proof()
    if dependent:
        candidate = resolved.candidate
        resolved = resolved.model_copy(
            update={
                "candidate": candidate.model_copy(
                    update={
                        "goal_candidates": (
                            candidate.goal_candidates[0],
                            candidate.goal_candidates[1].model_copy(
                                update={"depends_on_candidate_ids": ("g1",)}
                            ),
                        ),
                    }
                )
            }
        )
        route = route.model_copy(
            update={
                "goals": (
                    route.goals[0],
                    route.goals[1].model_copy(update={"depends_on_goal_ids": ("goal:1",)}),
                )
            }
        )
    compilation = MultiGoalExecutionPlanCompiler(
        resolver=GoalExecutionResolver(RoutePlanValidator(_GOAL_REGISTRY), clock=lambda: NOW),
        validator=MultiGoalRoutePlanValidator(_GOAL_REGISTRY),
        goal_tools=(tool,),
        feedback_enabled=enabled,
        result_binding_enabled=result_binding,
    ).compile(
        route=route,
        grant=grant,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=GOAL_IDS,
        document_decision=decision,
        max_calls=max_calls,
        max_elapsed_ms=20_000,
    )
    return GoalToolExecutionContext(compilation, route, grant)


@pytest.mark.parametrize(
    "enabled,expected",
    [
        (True, ["scheduled", "unavailable"]),
        (False, ["scheduled", "scheduled"]),
    ],
)
def test_dependency_support_is_checked_before_scheduling(enabled, expected):
    context = _context(_KnowledgeTool(), enabled=enabled, dependent=True)
    assert [d.disposition for d in context.compilation.decisions] == expected
    assert len(context.compilation.plan.nodes) == expected.count("scheduled")


@pytest.mark.anyio
async def test_one_shared_retry_recovers_a_read_without_starving_an_independent_goal():
    tool = _KnowledgeTool(error=RetrievalOperationalError("RETRIEVAL_BACKEND_UNAVAILABLE"))
    context = _context(tool)
    batch = await PlanExecutor(
        (),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        goal_feedback_enabled=True,
        clock=lambda: NOW,
    ).execute_goals(context)
    assert batch.used_calls == 3
    assert sorted(tool.attempts.values()) == [1, 2]
    assert sorted(r.status for r in batch.results) == ["failed", "ok"]
    repeated = next(goal for goal, count in tool.attempts.items() if count == 2)
    calls = [call for call in tool.calls if call.goal_id == repeated]
    assert calls[0] == calls[1]  # Original query and exact Grant remain unchanged.


@pytest.mark.anyio
@pytest.mark.parametrize(
    "enabled,max_calls,expected_calls", [(False, 3, 2), (True, 2, 2), (True, 3, 3)]
)
async def test_recovery_is_bounded_and_reserves_initial_calls(enabled, max_calls, expected_calls):
    tool = _KnowledgeTool(error=RetrievalOperationalError("RETRIEVAL_TIMEOUT"), persistent=True)
    context = _context(tool, max_calls=max_calls)
    batch = await PlanExecutor(
        (),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        goal_feedback_enabled=enabled,
        clock=lambda: NOW,
    ).execute_goals(context)
    assert batch.used_calls == expected_calls
    assert len(tool.calls) == expected_calls
    assert set(tool.attempts) == {"goal:1", "goal:2"}
    expected_code = "RETRIEVAL_TIMEOUT" if enabled else "TOOL_EXECUTION_FAILED"
    assert all(r.status == "failed" and r.error_code == expected_code for r in batch.results)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "error",
    [
        RetrievalOperationalError("RETRIEVAL_READ_FAILURE"),
        ValueError("private source body must not be projected"),
    ],
)
async def test_unknown_or_nontransient_failures_are_never_retried(error):
    tool = _KnowledgeTool(error=error, persistent=True)
    batch = await PlanExecutor(
        (),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        goal_feedback_enabled=True,
        clock=lambda: NOW,
    ).execute_goals(_context(tool))
    assert batch.used_calls == 2
    assert len(tool.calls) == 2
    assert "private source body" not in batch.model_dump_json()


@pytest.mark.anyio
async def test_empty_results_do_not_trigger_a_second_search():
    tool = _KnowledgeTool(empty=True)
    batch = await PlanExecutor(
        (),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        goal_feedback_enabled=True,
        clock=lambda: NOW,
    ).execute_goals(_context(tool))
    assert batch.used_calls == 2
    assert all(r.status == "empty" for r in batch.results)


@pytest.mark.anyio
async def test_persistent_failure_explains_the_service_problem_without_answer_payload():
    from app.application.conversation.chat_service import _goal_terminal_status_message
    from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch

    tool = _KnowledgeTool(error=RetrievalOperationalError("RETRIEVAL_TIMEOUT"), persistent=True)
    context = _context(tool)
    batch = await PlanExecutor(
        (),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        goal_feedback_enabled=True,
        clock=lambda: NOW,
    ).execute_goals(context)
    status = build_goal_evidence_status_batch(
        context.route, context.compilation, batch, context.grant, assessed_at=NOW
    )
    assert all(entry.reason_code == "RETRIEVAL_TIMEOUT" for entry in status.entries)
    assert "知识检索超时" in _goal_terminal_status_message(status)
    assert all(result.typed_payload is None for result in batch.results)


@pytest.mark.anyio
async def test_cancellation_during_the_first_failure_never_retries():
    class CancelledTool(_KnowledgeTool):
        async def execute_goal(self, invocation, dependencies, cancellation):
            self.calls.append(invocation)
            cancellation.cancel("EXECUTION_CANCELLED")
            raise RetrievalOperationalError("RETRIEVAL_TIMEOUT")

    tool = CancelledTool()
    batch = await PlanExecutor(
        (),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        goal_feedback_enabled=True,
        clock=lambda: NOW,
    ).execute_goals(_context(tool))
    assert len(tool.calls) == batch.used_calls == 1
    assert all(
        result.status == "cancelled" and result.typed_payload is None for result in batch.results
    )


@pytest.mark.anyio
async def test_expired_authorization_is_rechecked_before_recovery():
    from datetime import timedelta
    from app.application.execution.execution_control_context import ExecutionScopeViolation

    clock = [NOW]

    class ExpiringTool(_KnowledgeTool):
        async def execute_goal(self, invocation, dependencies, cancellation):
            self.calls.append(invocation)
            clock[0] = NOW + timedelta(days=1)
            raise RetrievalOperationalError("RETRIEVAL_TIMEOUT")

    tool = ExpiringTool()
    with pytest.raises(ExecutionScopeViolation):
        await PlanExecutor(
            (),
            goal_tools=(tool,),
            goal_execution_enabled=True,
            goal_feedback_enabled=True,
            clock=lambda: clock[0],
        ).execute_goals(_context(tool))
    assert len(tool.calls) == 1


@pytest.mark.parametrize("declared,expected", [(True, "scheduled"), ("true", "unavailable")])
def test_only_an_explicit_dependency_contract_admits_a_dependent_tool(declared, expected):
    tool = _KnowledgeTool()
    tool.supports_goal_dependencies = declared
    context = _context(tool, dependent=True)
    assert context.compilation.decisions[1].disposition == expected


@pytest.mark.anyio
async def test_bound_tool_cannot_change_its_published_dependency_contract():
    from app.application.execution.execution_control_context import ExecutionScopeViolation

    published, bound = _KnowledgeTool(), _KnowledgeTool()
    bound.supports_goal_dependencies = True
    with pytest.raises(ExecutionScopeViolation, match="GOAL_TOOL_PUBLICATION_MISMATCH"):
        await PlanExecutor(
            (),
            goal_tools=(published,),
            goal_execution_enabled=True,
            goal_feedback_enabled=True,
            clock=lambda: NOW,
        ).execute_goals(_context(published), bound_tools=(bound,))
    assert bound.calls == []


@pytest.mark.anyio
async def test_provider_timeout_can_recover_but_does_not_reset_the_request_deadline():
    tool = _KnowledgeTool(error=TimeoutError())
    batch = await PlanExecutor(
        (),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        goal_feedback_enabled=True,
        clock=lambda: NOW,
    ).execute_goals(_context(tool))
    assert batch.used_calls == 3
    assert sorted(r.status for r in batch.results) == ["ok", "timeout"]


@pytest.mark.anyio
async def test_shared_deadline_exhaustion_cancels_without_recovery():
    from app.domain.agent_run.budget import ExecutionCancellation

    ticks, cancellation = [0], ExecutionCancellation()

    class DeadlineTool(_KnowledgeTool):
        async def execute_goal(self, invocation, dependencies, cancellation):
            self.calls.append(invocation)
            ticks[0] = 20_001
            raise TimeoutError()

    tool = DeadlineTool()
    batch = await PlanExecutor(
        (),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        goal_feedback_enabled=True,
        clock=lambda: NOW,
        monotonic_ms=lambda: ticks[0],
    ).execute_goals(_context(tool), cancellation=cancellation)
    assert cancellation.is_cancelled
    assert batch.used_calls == len(tool.calls) == 1
    assert all(result.typed_payload is None for result in batch.results)


def test_feedback_flag_is_default_off_and_requires_the_existing_execution_chain(monkeypatch):
    from app.core.config import FeatureFlags

    monkeypatch.delenv("FF_V2_GOAL_EXECUTION_FEEDBACK_V1", raising=False)
    assert FeatureFlags(_env_file=None).goal_execution_feedback_v1 is False
    with pytest.raises(ValueError, match="GOAL_EXECUTION_FEEDBACK_V1 requires"):
        FeatureFlags(_env_file=None, goal_execution_feedback_v1=True)


def test_feedback_configuration_is_explicit_in_all_safe_mirrors():
    from pathlib import Path
    import yaml
    from app.tests._configuration_surface_fixtures import configuration_surface_path

    root = Path(__file__).resolve().parents[4]
    for filename, enabled in ((".env", True), (".env.example", False)):
        lines = configuration_surface_path(root, filename).read_text(encoding="utf-8").splitlines()
        entry = lines.index("FF_V2_GOAL_EXECUTION_FEEDBACK_V1=" + str(enabled).lower())
        assert lines[entry - 1].startswith("#") and "关闭" in lines[entry - 1]
        assert "授权数据范围" in lines[entry - 1]
    for filename, enabled in (
        ("application.local.yaml", True),
        ("application.example.yaml", False),
    ):
        path = configuration_surface_path(root, "apps/api/config/" + filename)
        flags = yaml.safe_load(path.read_text(encoding="utf-8"))["feature_flags"]
        assert flags["goal_execution_feedback_v1"] is enabled
