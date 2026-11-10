import asyncio

from app.application.execution.agent_tools import ToolExecutionContext, ToolResultEnvelope
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.execution.execution_result_validator import ExecutionResultValidationError
from app.application.orchestration.orchestration_runtime import ExecutionRunOptions
from app.application.execution.plan_executor import PlanExecutor
from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.agent_run.execution_result import AggregateMetric, AggregateMetricsPayload
from app.tests._execution_control_fixtures import NOW, bound_plan, tool_context


class _CountingTool:
    tool_name = "descriptive_analytics"

    def __init__(self) -> None:
        self.calls = 0

    async def execute(
        self, node: ExecutionNode, context: ToolExecutionContext
    ) -> ToolResultEnvelope:
        self.calls += 1
        await asyncio.sleep(0)
        return ToolResultEnvelope(
            agent_run_id=context.agent_run_id,
            context_packet_id=context.context_packet_id,
            node_id=node.node_id,
            tool_name=node.tool_name,
            status="ok",
            source_versions={"analytics": "snapshot-v1"},
            permission_scope=context.role,
            typed_payload=AggregateMetricsPayload(
                metrics=(AggregateMetric(metric_id="orders", value=1),),
                row_count=1,
            ),
        )


def _setup(*, execution_id: str = "exec-1"):
    node = ExecutionNode(
        node_id="analytics",
        tool_name="descriptive_analytics",
        requirement_ids=["data"],
        source_ids=("sales_smoke",),
    )
    plan = bound_plan([node], execution_id=execution_id)
    context = tool_context(plan)
    tool = _CountingTool()
    runtime = CurrentOrchestrationRuntime(
        PlanExecutor([tool], clock=lambda: NOW),
        clock=lambda: NOW,
    )
    options = ExecutionRunOptions(
        idempotency_key=f"req-1:{execution_id}:round-1",
        expected_plan_revision=plan.revision,
    )
    return runtime, tool, plan, context, options


def test_same_idempotency_key_replays_exact_batch_without_second_tool_call() -> None:
    runtime, tool, plan, context, options = _setup()

    async def run_twice():
        first = await runtime.execute(plan, context, options)
        second = await runtime.execute(plan, context, options)
        return first, second

    first, second = asyncio.run(run_twice())

    assert tool.calls == 1
    assert first == second
    assert first.batch_hash == second.batch_hash


def test_concurrent_same_key_is_coalesced_to_one_execution() -> None:
    runtime, tool, plan, context, options = _setup()

    async def run_concurrently():
        return await asyncio.gather(
            runtime.execute(plan, context, options),
            runtime.execute(plan, context, options),
        )

    first, second = asyncio.run(run_concurrently())

    assert tool.calls == 1
    assert first.batch_hash == second.batch_hash


def test_stale_revision_is_rejected_before_any_tool_call() -> None:
    runtime, tool, plan, context, options = _setup()
    stale = options.model_copy(update={"expected_plan_revision": plan.revision + 1})

    try:
        asyncio.run(runtime.execute(plan, context, stale))
    except ExecutionResultValidationError as exc:
        assert exc.code == "STALE_PLAN_REVISION"
    else:  # pragma: no cover - fail-closed assertion
        raise AssertionError("stale plan revision must be rejected")

    assert tool.calls == 0


def test_replay_key_cannot_be_reused_for_a_different_plan() -> None:
    runtime, tool, plan, context, options = _setup()
    asyncio.run(runtime.execute(plan, context, options))
    other_node = plan.nodes[0]
    other_plan = bound_plan([other_node], execution_id="exec-other")
    other_context = tool_context(other_plan)

    try:
        asyncio.run(runtime.execute(other_plan, other_context, options))
    except ExecutionResultValidationError as exc:
        assert exc.code == "BATCH_PLAN_REF_MISMATCH"
    else:  # pragma: no cover - fail-closed assertion
        raise AssertionError("cross-plan replay must be rejected")

    assert tool.calls == 1


def test_release_removes_request_scoped_replay_material() -> None:
    runtime, tool, plan, context, options = _setup()

    asyncio.run(runtime.execute(plan, context, options))
    runtime.release(context.agent_run_id)
    asyncio.run(runtime.execute(plan, context, options))

    assert tool.calls == 2
