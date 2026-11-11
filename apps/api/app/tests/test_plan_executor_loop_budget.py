"""Real scheduler calls with compiled controls and synthetic V2 tool results."""

import asyncio
from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.execution.agent_tools import ToolExecutionContextV2
from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.application.execution.execution_loop_budget import ExecutionLoopBudgetV1
from app.application.execution.plan_executor import PlanExecutor
from app.domain.agent_run.budget import BudgetExceededError, ExecutionCancellation
from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.agent_run.execution_loop import ExecutionLoopAnchorV1
from app.domain.agent_run.planning import AgentExecutionBudget
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1
from app.tests.test_governed_monthly_sales_execution import _compiled
from app.tests.test_plan_executor_v2 import V2_NOW, _NodeInput, _V2Tool, _case


class _TimedTool(_V2Tool):
    def __init__(self, ticks):
        super().__init__()
        self.ticks = ticks
        self.advance_ms = 0

    async def execute_v2(self, *args, **kwargs):
        result = await super().execute_v2(*args, **kwargs)
        self.ticks[0] += self.advance_ms
        return result


def _run(*, max_calls=3, child_ms=1000, deadline_ms=1000):
    first = _case(execution_id="loop-child-1", max_elapsed_ms=child_ms)
    second = _case(execution_id="loop-child-2", max_elapsed_ms=child_ms)
    assert first[1].control.binding.request_ref == second[1].control.binding.request_ref
    assert first[2] == second[2]
    binding = first[1].control.binding
    anchor = ExecutionLoopAnchorV1(
        artifact_id="loop:executor-budget",
        request_ref=binding.request_ref,
        root_plan_ref=binding.plan_ref,
        directive_ref=_compiled().analysis_directive.to_ref(),
        scope_grant_ref=binding.scope_grant_ref,
        runtime_lineage_ref=first[2],
        execution_budget=AgentExecutionBudget(max_calls=max_calls, max_elapsed_ms=1000),
        max_model_steps=3,
        max_parallel_tools=1,
        max_evidence_replans=1,
        started_at=V2_NOW,
        deadline_at=V2_NOW + timedelta(milliseconds=deadline_ms),
    )
    ticks, wall = [100000], [V2_NOW]
    token = ExecutionCancellation()
    budget = ExecutionLoopBudgetV1(
        anchor,
        cancellation=token,
        clock=lambda: wall[0],
        monotonic_ms=lambda: ticks[0],
    )
    tool = _TimedTool(ticks)
    executor = PlanExecutor(
        [],
        tools_v2=[tool],
        clock=lambda: wall[0],
        monotonic_ms=lambda: ticks[0],
    )
    return SimpleNamespace(
        steps=(first, second),
        budget=budget,
        token=token,
        ticks=ticks,
        wall=wall,
        tool=tool,
        executor=executor,
    )


async def _dispatch(run, index, *, shared=True, context=None, lineage=None, typed_input=None):
    plan, original_context, original_lineage, _ = run.steps[index]
    return await run.executor.execute_v2(
        plan,
        context or original_context,
        {"analytics": typed_input or _NodeInput(value=str(index + 1))},
        lineage or original_lineage,
        idempotency_key=f"loop-dispatch-{index + 1}",
        superstep=index,
        cancellation=run.token,
        **({"loop_budget": run.budget} if shared else {}),
    )


def test_default_execute_v2_keeps_independent_dispatch_budgets():
    run = _run(max_calls=1)

    async def execute():
        return await _dispatch(run, 0, shared=False), await _dispatch(run, 1, shared=False)

    batches = asyncio.run(execute())
    assert [item.results[0].status for item in batches] == ["ok", "ok"]
    assert [item.budget_usage.used_calls for item in batches] == [1, 1]
    assert len(run.tool.calls) == 2
    assert run.budget.snapshot().execution.total_calls == 0


def test_root_one_call_limit_refuses_second_real_dispatch_without_reset():
    run = _run(max_calls=1)

    async def execute():
        return await _dispatch(run, 0), await _dispatch(run, 1)

    first, second = asyncio.run(execute())
    assert first.results[0].status == "ok"
    assert second.results[0].status == "denied"
    assert second.budget_usage.used_calls == 0 and second.budget_usage.exhausted
    assert len(run.tool.calls) == run.budget.snapshot().execution.total_calls == 1


def test_child_batches_keep_own_calls_while_root_accumulates_two_dispatches():
    run = _run(max_calls=3)

    async def execute():
        return await _dispatch(run, 0), await _dispatch(run, 1)

    batches = asyncio.run(execute())
    assert [item.results[0].status for item in batches] == ["ok", "ok"]
    assert [item.budget_usage.max_calls for item in batches] == [1, 1]
    assert [item.budget_usage.used_calls for item in batches] == [1, 1]
    assert [item.plan_ref for item in batches] == [
        step[1].control.binding.plan_ref for step in run.steps
    ]
    assert len(run.tool.calls) == run.budget.snapshot().execution.total_calls == 2


def test_shorter_anchor_deadline_denies_later_dispatch_before_provider_call():
    run = _run(deadline_ms=100)

    async def execute():
        first = await _dispatch(run, 0)
        run.ticks[0] += 100
        return first, await _dispatch(run, 1)

    first, second = asyncio.run(execute())
    assert first.results[0].status == "ok"
    assert second.results[0].status == "denied"
    assert second.budget_usage.used_calls == 0
    assert second.budget_usage.reason_code == "ELAPSED_BUDGET_EXHAUSTED"
    assert len(run.tool.calls) == 1
    assert run.budget.snapshot().execution.elapsed_ms == 100


def test_tool_timeout_is_bounded_by_root_remaining_time():
    run = _run(deadline_ms=60)

    async def execute():
        await _dispatch(run, 0)
        run.ticks[0] += 50
        run.tool.delay_seconds = 0.03
        return await _dispatch(run, 1)

    batch = asyncio.run(execute())
    assert batch.results[0].status == "timeout"
    assert len(run.tool.calls) == run.budget.snapshot().execution.total_calls == 2
    assert run.token.is_cancelled


def test_child_timeout_and_usage_start_at_its_own_dispatch_not_root_start():
    run = _run(child_ms=100)

    async def execute():
        first = await _dispatch(run, 0)
        run.ticks[0] += 500
        run.tool.delay_seconds = 0.02
        run.tool.advance_ms = 20
        return first, await _dispatch(run, 1)

    first, second = asyncio.run(execute())
    assert first.results[0].status == second.results[0].status == "ok"
    assert first.budget_usage.elapsed_ms == 0 and second.budget_usage.elapsed_ms == 20
    assert second.budget_usage.used_calls == 1
    assert run.budget.snapshot().execution.elapsed_ms == 520
    assert not run.token.is_cancelled


def test_cancelled_run_cannot_dispatch_again_or_charge_a_second_call():
    run = _run()

    async def execute():
        await _dispatch(run, 0)
        run.token.cancel("OWNER_CANCELLED")
        return await _dispatch(run, 1)

    second = asyncio.run(execute())
    assert second.results[0].status == "cancelled"
    assert second.budget_usage.used_calls == 0
    assert len(run.tool.calls) == run.budget.snapshot().execution.total_calls == 1


def test_expired_original_grant_still_refuses_second_dispatch():
    run = _run()

    async def execute():
        await _dispatch(run, 0)
        run.wall[0] = run.steps[0][1].control.binding.scope_grant_ref.expires_at
        with pytest.raises(ExecutionScopeViolation):
            await _dispatch(run, 1)

    asyncio.run(execute())
    assert len(run.tool.calls) == run.budget.snapshot().execution.total_calls == 1


def test_changed_requested_source_is_denied_before_spending_shared_budget():
    run = _run()

    async def execute():
        await _dispatch(run, 0)
        changed = run.steps[1][1].model_copy(update={"source_ids": ("unapproved-source",)})
        return await _dispatch(run, 1, context=changed)

    second = asyncio.run(execute())
    assert second.results[0].status == "denied"
    assert second.results[0].error.code == "SOURCE_SCOPE_MISMATCH"
    assert second.budget_usage.used_calls == 0
    assert len(run.tool.calls) == run.budget.snapshot().execution.total_calls == 1


def test_wrong_runtime_lineage_still_fails_before_spending_shared_budget():
    run = _run()
    lineage = run.steps[1][2]
    wrong = RuntimeLineageRefV1.build(
        release_id="different-release",
        runtime_data_profile_refs=lineage.runtime_data_profile_refs,
        capability_registry_version=lineage.capability_registry_version,
        source_binding_versions=lineage.source_binding_versions,
        policy_snapshot_version=lineage.policy_snapshot_version,
    )

    async def execute():
        await _dispatch(run, 0)
        with pytest.raises(ValueError):
            await _dispatch(run, 1, lineage=wrong)

    asyncio.run(execute())
    assert len(run.tool.calls) == run.budget.snapshot().execution.total_calls == 1


def test_copied_invalid_input_cannot_spend_shared_budget():
    run = _run()

    async def execute():
        await _dispatch(run, 0)
        with pytest.raises(ValueError):
            await _dispatch(
                run,
                1,
                typed_input=_NodeInput(value="1").model_copy(
                    update={"value": ""},
                ),
            )

    asyncio.run(execute())
    assert len(run.tool.calls) == run.budget.snapshot().execution.total_calls == 1


def test_runtime_forwards_shared_budget_and_exact_replay_does_not_reserve_again():
    run = _run(max_calls=1)
    runtime = CurrentOrchestrationRuntime(run.executor, clock=lambda: run.wall[0])

    async def execute():
        first_plan, first_context, lineage, options = run.steps[0]
        options = options.model_copy(update={"idempotency_key": "loop-runtime-first"})
        first = await runtime.execute_v2(
            first_plan,
            first_context,
            options,
            {"analytics": _NodeInput(value="1")},
            lineage,
            cancellation=run.token,
            loop_budget=run.budget,
        )
        replay = await runtime.execute_v2(
            first_plan,
            first_context,
            options,
            {"analytics": _NodeInput(value="1")},
            lineage,
            cancellation=run.token,
            loop_budget=run.budget,
        )
        second_plan, second_context, _, second_options = run.steps[1]
        second_options = second_options.model_copy(
            update={
                "idempotency_key": "loop-runtime-second",
                "superstep": 1,
            }
        )
        second = await runtime.execute_v2(
            second_plan,
            second_context,
            second_options,
            {"analytics": _NodeInput(value="2")},
            lineage,
            cancellation=run.token,
            loop_budget=run.budget,
        )
        return first, replay, second

    first, replay, second = asyncio.run(execute())
    assert first == replay
    assert second.results[0].status == "denied" and second.budget_usage.used_calls == 0
    assert len(run.tool.calls) == run.budget.snapshot().execution.total_calls == 1


@pytest.mark.parametrize("deadline", ["root", "child"])
def test_late_provider_result_is_not_accepted_past_either_deadline(deadline):
    run = _run(
        child_ms=100 if deadline == "child" else 1000,
        deadline_ms=100 if deadline == "root" else 1000,
    )
    run.tool.advance_ms = 100
    batch = asyncio.run(_dispatch(run, 0))
    assert batch.results[0].status == "denied"
    assert batch.budget_usage.exhausted and batch.budget_usage.used_calls == 1
    assert batch.budget_usage.reason_code == (
        "ELAPSED_BUDGET_EXHAUSTED" if deadline == "root" else "DISPATCH_ELAPSED_BUDGET_EXHAUSTED"
    )
    assert run.budget.snapshot().execution.state == ("limited" if deadline == "root" else "active")


def test_child_call_limit_never_spends_root_spare_allowance():
    run = _run()
    source_ids = run.steps[0][0].nodes[0].source_ids
    plan, context, lineage, _ = _case(
        [
            ExecutionNode(
                node_id=name,
                tool_name="descriptive_analytics",
                requirement_ids=["data"],
                source_ids=source_ids,
            )
            for name in ("first", "second")
        ],
        execution_id="loop-child-cap",
    )
    # Rebind through the existing producer fixture with a one-call child cap.
    from app.application.execution.execution_control_context import (
        bind_execution_plan_v2,
        build_execution_control_context_v2,
    )

    compiled = _compiled()
    plan = plan.model_copy(update={"max_calls": 1})
    binding = bind_execution_plan_v2(
        plan,
        binding_id="loop-child-cap-binding",
        grant=compiled.scope_grant,
        request_ref=context.control.binding.request_ref,
        runtime_ref=lineage,
        query_spec=compiled.query_spec,
        data_profiles=(compiled.data_profile,),
        source_bindings=(compiled.source_binding,),
        row_policies=(compiled.row_policy,),
        field_policies=(compiled.field_policy,),
        route_plan_id="route:p0-sales-v2",
        route_plan_revision=1,
        route_plan_hash="b" * 64,
    )
    control = build_execution_control_context_v2(
        plan,
        context_id="loop-child-cap-control",
        binding=binding,
        grant=compiled.scope_grant,
        query_spec=compiled.query_spec,
        data_profiles=(compiled.data_profile,),
        source_bindings=(compiled.source_binding,),
        row_policies=(compiled.row_policy,),
        field_policies=(compiled.field_policy,),
        validated_at=V2_NOW,
    )
    context = ToolExecutionContextV2(
        control=control,
        effective_query="synthetic child cap",
        source_ids=source_ids,
    )
    batch = asyncio.run(
        run.executor.execute_v2(
            plan,
            context,
            {name: _NodeInput(value="1") for name in ("first", "second")},
            lineage,
            cancellation=run.token,
            loop_budget=run.budget,
        )
    )
    assert [item.status for item in batch.results] == ["ok", "denied"]
    assert batch.budget_usage.used_calls == batch.budget_usage.max_calls == 1
    assert batch.budget_usage.exhausted
    assert batch.budget_usage.reason_code == "DISPATCH_CALL_LIMIT_EXHAUSTED"
    assert run.budget.snapshot().execution.total_calls == len(run.tool.calls) == 1
    assert run.budget.snapshot().execution.state == "active"


@pytest.mark.parametrize("stop", ["cancel", "deadline"])
def test_cached_replay_cannot_deliver_after_shared_run_is_terminal(stop):
    run = _run(deadline_ms=100)
    runtime = CurrentOrchestrationRuntime(run.executor, clock=lambda: run.wall[0])

    async def execute():
        plan, context, lineage, options = run.steps[0]
        arguments = (plan, context, options, {"analytics": _NodeInput(value="1")}, lineage)
        first = await runtime.execute_v2(
            *arguments,
            cancellation=run.token,
            loop_budget=run.budget,
        )
        if stop == "cancel":
            run.token.cancel("OWNER_CANCELLED")
        else:
            run.ticks[0] += 100
        with pytest.raises(BudgetExceededError):
            await runtime.execute_v2(*arguments, cancellation=run.token, loop_budget=run.budget)
        return first

    first = asyncio.run(execute())
    assert first.budget_usage.used_calls == 1
    assert len(run.tool.calls) == run.budget.snapshot().execution.total_calls == 1


def test_cached_replay_checks_current_node_authorization_again(monkeypatch):
    run = _run()
    runtime = CurrentOrchestrationRuntime(run.executor, clock=lambda: run.wall[0])
    checks = []
    original = ToolExecutionContextV2.assert_node_authorized

    def check(context, node, *, at=None):
        checks.append(node.node_id)
        if len(checks) > 1:
            raise ExecutionScopeViolation("SYNTHETIC_SCOPE_REVOKED")
        return original(context, node, at=at)

    monkeypatch.setattr(ToolExecutionContextV2, "assert_node_authorized", check)

    async def execute():
        plan, context, lineage, options = run.steps[0]
        arguments = (plan, context, options, {"analytics": _NodeInput(value="1")}, lineage)
        await runtime.execute_v2(*arguments, cancellation=run.token, loop_budget=run.budget)
        with pytest.raises(ExecutionScopeViolation):
            await runtime.execute_v2(*arguments, cancellation=run.token, loop_budget=run.budget)

    asyncio.run(execute())
    assert checks == ["analytics", "analytics"]
    assert len(run.tool.calls) == run.budget.snapshot().execution.total_calls == 1


def test_default_runtime_does_not_pass_new_keyword_to_legacy_executor_signature():
    run = _run()

    class LegacyExecutor:
        async def execute_v2(
            self,
            plan,
            context,
            node_inputs,
            lineage,
            *,
            idempotency_key=None,
            execution_round=1,
            superstep=0,
            cancellation=None,
        ):
            return await run.executor.execute_v2(
                plan,
                context,
                node_inputs,
                lineage,
                idempotency_key=idempotency_key,
                execution_round=execution_round,
                superstep=superstep,
                cancellation=cancellation,
            )

    runtime = CurrentOrchestrationRuntime(LegacyExecutor(), clock=lambda: run.wall[0])
    plan, context, lineage, options = run.steps[0]
    batch = asyncio.run(
        runtime.execute_v2(
            plan,
            context,
            options,
            {"analytics": _NodeInput(value="1")},
            lineage,
        )
    )
    assert batch.results[0].status == "ok" and len(run.tool.calls) == 1
    assert run.budget.snapshot().execution.total_calls == 0


def test_shared_child_composite_never_exceeds_one_actual_provider_call_at_a_time():
    run = _run()
    source_ids = run.steps[0][0].nodes[0].source_ids
    plan, context, lineage, _ = _case(
        [
            ExecutionNode(
                node_id=name,
                tool_name="descriptive_analytics",
                requirement_ids=["data"],
                source_ids=source_ids,
            )
            for name in ("first", "second")
        ],
        execution_id="loop-child-serial",
    )

    class ObservedTool(_V2Tool):
        def __init__(self):
            super().__init__(delay_seconds=0.01)
            self.active = self.peak = 0

        async def execute_v2(self, *args, **kwargs):
            self.active += 1
            self.peak = max(self.peak, self.active)
            try:
                return await super().execute_v2(*args, **kwargs)
            finally:
                self.active -= 1

    tool = ObservedTool()
    executor = PlanExecutor(
        [],
        tools_v2=[tool],
        clock=lambda: run.wall[0],
        monotonic_ms=lambda: run.ticks[0],
    )
    batch = asyncio.run(
        executor.execute_v2(
            plan,
            context,
            {name: _NodeInput(value="1") for name in ("first", "second")},
            lineage,
            cancellation=run.token,
            loop_budget=run.budget,
        )
    )
    assert [item.status for item in batch.results] == ["ok", "ok"]
    assert tool.peak == batch.dependency_summary.max_parallel_nodes == 1
    assert batch.budget_usage.used_calls == run.budget.snapshot().execution.total_calls == 2
