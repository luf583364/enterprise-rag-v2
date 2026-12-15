from datetime import timedelta

import pytest

from app.application.execution.plan_executor import PlanExecutor
from app.application.execution.multi_goal_execution_context import GoalToolExecutionContext
from app.domain.agent_run.goal_execution_plan import GoalExecutionPlanCompilationV1
from app.domain.agent_run.goal_execution_result import GoalToolResponseV1
from app.domain.agent_run.goal_recovery import GoalRecoveryPolicyV1
from app.tests.test_multi_goal_result_binding import (
    _dependent_context,
    _FakeAnalyticsTool,
    CLARIFICATION_NOW,
)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "code, spare, enabled, expected_calls",
    [
        ("TEMPORARILY_UNAVAILABLE", True, True, 3),
        ("TEMPORARILY_UNAVAILABLE", False, True, 1),
        ("TEMPORARILY_UNAVAILABLE", True, False, 1),
        ("NO_MATCH", True, True, 1),
        ("IDENTITY_AMBIGUOUS", True, True, 1),
    ],
)
async def test_non_knowledge_read_recovery_uses_same_scope_and_shared_budget(
    tmp_path, code, spare, enabled, expected_calls
):
    class Tool(_FakeAnalyticsTool):
        recovery_policy = GoalRecoveryPolicyV1(retryable_error_codes=("TEMPORARILY_UNAVAILABLE",))
        seen = []

        async def execute_goal(self, invocation, dependencies, cancellation):
            self.seen.append(invocation)
            if len(self.seen) == 1:
                return GoalToolResponseV1(status="failed", error_code=code)
            return await super().execute_goal(invocation, dependencies, cancellation)

    context, _ = _dependent_context(tmp_path)
    if spare:
        compilation = context.compilation
        values = {
            key: getattr(compilation, key)
            for key in type(compilation).model_fields
            if key not in {"schema_version", "content_hash"}
        }
        values["plan"] = compilation.plan.model_copy(update={"max_calls": 3})
        context = GoalToolExecutionContext(
            GoalExecutionPlanCompilationV1.build(**values), context.route, context.grant
        )
    tool = Tool()
    batch = await PlanExecutor(
        (),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        goal_feedback_enabled=enabled,
        clock=lambda: CLARIFICATION_NOW + timedelta(seconds=2),
    ).execute_goals(context)
    assert len(tool.seen) == batch.used_calls == expected_calls
    if expected_calls == 3:
        assert tool.seen[0].scope == tool.seen[1].scope
        assert tool.seen[0].query == tool.seen[1].query
        assert [r.status for r in batch.results] == ["ok", "ok"]
    else:
        assert [r.status for r in batch.results] == ["failed", "blocked"]


@pytest.mark.parametrize(
    "code", ["SCOPE_CHANGED", "AUTH_REVOKED", "PERMISSION_DENIED", "IDENTITY_AMBIGUOUS"]
)
def test_recovery_contract_cannot_retry_security_or_identity_failures(code):
    with pytest.raises(ValueError):
        GoalRecoveryPolicyV1(retryable_error_codes=(code,))
