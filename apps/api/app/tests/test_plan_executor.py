import asyncio

from app.application.agent_tools import ToolExecutionContext, ToolResultEnvelope
from app.application.plan_executor import PlanExecutor
from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan
from app.domain.agent_run.planning import ToolName


class _RecordingTool:
    def __init__(self, tool_name: ToolName, calls: list[str], *, status: str = "ok") -> None:
        self.tool_name = tool_name
        self._calls = calls
        self._status = status

    async def execute(
        self, node: ExecutionNode, context: ToolExecutionContext
    ) -> ToolResultEnvelope:
        self._calls.append(node.node_id)
        return ToolResultEnvelope(
            agent_run_id=context.agent_run_id,
            context_packet_id=context.context_packet_id,
            node_id=node.node_id,
            tool_name=node.tool_name,
            status=self._status,
            source_versions={"test": "v1"},
            permission_scope=context.role,
        )


def _plan(nodes: list[ExecutionNode], *, max_calls: int = 3) -> ExecutionPlan:
    return ExecutionPlan(
        shape="single" if len(nodes) == 1 else "composite",
        nodes=nodes,
        dependencies={node.node_id: node.depends_on for node in nodes},
        approved_capabilities=["descriptive_analytics", "knowledge_search"],
        source_binding_id="sales_smoke",
        required_evidence_ids=[
            requirement for node in nodes for requirement in node.requirement_ids
        ],
        max_calls=max_calls,
        max_elapsed_ms=1_000,
    )


def _context() -> ToolExecutionContext:
    return ToolExecutionContext(
        agent_run_id="run-1",
        context_packet_id="packet-1",
        effective_query="2020年销售额",
        role="analyst",
    )


def test_single_plan_calls_only_its_approved_tool() -> None:
    calls: list[str] = []
    executor = PlanExecutor([_RecordingTool("descriptive_analytics", calls)])
    plan = _plan(
        [
            ExecutionNode(
                node_id="analytics",
                tool_name="descriptive_analytics",
                requirement_ids=["data"],
            )
        ]
    )

    result = asyncio.run(executor.execute(plan, _context()))

    assert calls == ["analytics"]
    assert result.envelopes[0].status == "ok"


def test_composite_plan_dispatches_ready_nodes_and_waits_for_dependencies() -> None:
    calls: list[str] = []
    executor = PlanExecutor(
        [
            _RecordingTool("descriptive_analytics", calls),
            _RecordingTool("knowledge_search", calls),
        ]
    )
    plan = _plan(
        [
            ExecutionNode(
                node_id="analytics",
                tool_name="descriptive_analytics",
                requirement_ids=["data"],
            ),
            ExecutionNode(
                node_id="knowledge",
                tool_name="knowledge_search",
                requirement_ids=["knowledge"],
            ),
            ExecutionNode(
                node_id="after_analytics",
                tool_name="knowledge_search",
                requirement_ids=["follow_up"],
                depends_on=["analytics"],
            ),
        ]
    )

    result = asyncio.run(executor.execute(plan, _context()))

    assert set(calls[:2]) == {"analytics", "knowledge"}
    assert calls[-1] == "after_analytics"
    assert [item.status for item in result.envelopes] == ["ok", "ok", "ok"]


def test_failed_dependency_and_budget_exhaustion_do_not_trigger_bypass_calls() -> None:
    calls: list[str] = []
    executor = PlanExecutor(
        [
            _RecordingTool("descriptive_analytics", calls, status="failed"),
            _RecordingTool("knowledge_search", calls),
        ]
    )
    plan = _plan(
        [
            ExecutionNode(
                node_id="analytics",
                tool_name="descriptive_analytics",
                requirement_ids=["data"],
            ),
            ExecutionNode(
                node_id="knowledge",
                tool_name="knowledge_search",
                requirement_ids=["knowledge"],
                depends_on=["analytics"],
            ),
        ],
        max_calls=1,
    )

    result = asyncio.run(executor.execute(plan, _context()))

    assert calls == ["analytics"]
    assert result.envelopes[1].status == "denied"
    assert result.envelopes[1].error_code == "DEPENDENCY_UNAVAILABLE"
