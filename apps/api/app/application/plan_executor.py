"""Execute only an already-validated plan and return envelopes, never an answer."""

from __future__ import annotations

from collections.abc import Iterable

import anyio
from pydantic import BaseModel, ConfigDict

from app.application.agent_tools import AgentTool, ToolExecutionContext, ToolResultEnvelope
from app.domain.agent_run.budget import BudgetExceededError, ExecutionBudgetController
from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan
from app.domain.agent_run.planning import AgentExecutionBudget


class PlanExecutionResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    execution_id: str
    envelopes: list[ToolResultEnvelope]


class PlanExecutor:
    """DAG scheduler with explicit dependency and budget gates."""

    def __init__(self, tools: Iterable[AgentTool]) -> None:
        self._tools = {tool.tool_name: tool for tool in tools}

    async def execute(
        self, plan: ExecutionPlan, context: ToolExecutionContext
    ) -> PlanExecutionResult:
        budget = ExecutionBudgetController(
            AgentExecutionBudget(
                max_calls=plan.max_calls,
                max_elapsed_ms=plan.max_elapsed_ms,
            )
        )
        remaining = {node.node_id: node for node in plan.nodes}
        completed: dict[str, ToolResultEnvelope] = {}
        while remaining:
            ready = [
                node
                for node in remaining.values()
                if all(dependency in completed for dependency in node.depends_on)
            ]
            if not ready:
                raise ValueError("validated ExecutionPlan contains unschedulable dependencies")
            runnable = [
                node
                for node in ready
                if all(
                    completed[dependency].status in {"ok", "empty"}
                    for dependency in node.depends_on
                )
            ]
            for node in ready:
                if node not in runnable:
                    completed[node.node_id] = _denied(node, context, "DEPENDENCY_UNAVAILABLE")
                    del remaining[node.node_id]
            if runnable:
                batch_results = await self._execute_ready(
                    runnable,
                    context,
                    budget,
                    max_elapsed_ms=plan.max_elapsed_ms,
                )
                for envelope in batch_results:
                    completed[envelope.node_id] = envelope
                    del remaining[envelope.node_id]
        return PlanExecutionResult(
            execution_id=plan.execution_id,
            envelopes=[completed[node.node_id] for node in plan.nodes],
        )

    async def _execute_ready(
        self,
        nodes: list[ExecutionNode],
        context: ToolExecutionContext,
        budget: ExecutionBudgetController,
        *,
        max_elapsed_ms: int,
    ) -> list[ToolResultEnvelope]:
        results: dict[str, ToolResultEnvelope] = {}

        async def dispatch(node: ExecutionNode) -> None:
            results[node.node_id] = await self._invoke(
                node,
                context,
                budget,
                max_elapsed_ms=max_elapsed_ms,
            )

        async with anyio.create_task_group() as task_group:
            for node in nodes:
                task_group.start_soon(dispatch, node)
        return [results[node.node_id] for node in nodes]

    async def _invoke(
        self,
        node: ExecutionNode,
        context: ToolExecutionContext,
        budget: ExecutionBudgetController,
        *,
        max_elapsed_ms: int,
    ) -> ToolResultEnvelope:
        try:
            reservation = budget.reserve(node.tool_name)
        except BudgetExceededError as exc:
            return _denied(node, context, _budget_error_code(exc))
        tool = self._tools.get(node.tool_name)
        if tool is None:
            return _denied(node, context, "TOOL_NOT_REGISTERED")
        try:
            remaining_seconds = max(
                0.001,
                (max_elapsed_ms - budget.snapshot().elapsed_ms) / 1000,
            )
            with anyio.fail_after(remaining_seconds):
                envelope = await tool.execute(node, context)
            budget.complete(reservation)
            return envelope
        except TimeoutError:
            budget.cancel("TOOL_TIMEOUT")
            return ToolResultEnvelope(
                agent_run_id=context.agent_run_id,
                context_packet_id=context.context_packet_id,
                node_id=node.node_id,
                tool_name=node.tool_name,
                status="timeout",
                permission_scope=context.role,
                error_code="TOOL_TIMEOUT",
            )
        except BudgetExceededError as exc:
            return _denied(node, context, _budget_error_code(exc))
        except Exception:
            return ToolResultEnvelope(
                agent_run_id=context.agent_run_id,
                context_packet_id=context.context_packet_id,
                node_id=node.node_id,
                tool_name=node.tool_name,
                status="failed",
                permission_scope=context.role,
                error_code="TOOL_EXECUTION_FAILED",
            )


def _denied(
    node: ExecutionNode, context: ToolExecutionContext, error_code: str
) -> ToolResultEnvelope:
    return ToolResultEnvelope(
        agent_run_id=context.agent_run_id,
        context_packet_id=context.context_packet_id,
        node_id=node.node_id,
        tool_name=node.tool_name,
        status="denied",
        permission_scope=context.role,
        error_code=error_code,
    )


def _budget_error_code(error: BudgetExceededError) -> str:
    return str(error).upper().replace(" ", "_").replace(":", "")
