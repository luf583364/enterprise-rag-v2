import asyncio
import logging

import anyio

from app.application.execution.agent_tools import ToolExecutionContext, ToolResultEnvelope
from app.application.execution.plan_executor import PlanExecutor
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan
from app.domain.agent_run.execution_result import (
    AggregateMetric,
    AggregateMetricsPayload,
    DocumentExcerpt,
    DocumentExcerptsPayload,
)
from app.domain.agent_run.planning import ToolName
from app.domain.retrieval.errors import RetrievalOperationalError
from app.infrastructure.embedding.base import EmbeddingError
from app.tests._execution_control_fixtures import NOW, bound_plan, tool_context


class _RecordingTool:
    def __init__(
        self,
        tool_name: ToolName,
        calls: list[str],
        *,
        status: str = "ok",
        delay_seconds: float = 0,
        raises: bool = False,
        error: Exception | None = None,
    ) -> None:
        self.tool_name = tool_name
        self._calls = calls
        self._status = status
        self._delay_seconds = delay_seconds
        self._raises = raises
        self._error = error

    async def execute(
        self, node: ExecutionNode, context: ToolExecutionContext
    ) -> ToolResultEnvelope:
        self._calls.append(node.node_id)
        if self._delay_seconds:
            await anyio.sleep(self._delay_seconds)
        if self._error is not None:
            raise self._error
        if self._raises:
            raise RuntimeError("private customer stack detail")
        return ToolResultEnvelope(
            agent_run_id=context.agent_run_id,
            context_packet_id=context.context_packet_id,
            node_id=node.node_id,
            tool_name=node.tool_name,
            status=self._status,
            source_versions={"test": "v1"},
            permission_scope=context.role,
            typed_payload=(_typed_payload(node.tool_name) if self._status == "ok" else None),
        )


def _typed_payload(tool_name: ToolName):
    if tool_name == "knowledge_search":
        return DocumentExcerptsPayload(
            excerpts=(
                DocumentExcerpt(
                    excerpt_id="excerpt-1",
                    source_type="chunk",
                    text="approved test evidence",
                    knowledge_base_id="kb_default",
                    file_id="file-1",
                ),
            )
        )
    return AggregateMetricsPayload(
        metrics=(AggregateMetric(metric_id="orders", value=1, unit="count"),),
        row_count=1,
    )


def _plan(
    nodes: list[ExecutionNode], *, max_calls: int = 3, max_elapsed_ms: int = 1000
) -> ExecutionPlan:
    return bound_plan(nodes, max_calls=max_calls, max_elapsed_ms=max_elapsed_ms)


def _context(plan: ExecutionPlan) -> ToolExecutionContext:
    return tool_context(plan, knowledge_base_id="kb_default")


def _executor(tools) -> PlanExecutor:
    return PlanExecutor(tools, clock=lambda: NOW)


def test_single_plan_calls_only_its_approved_tool_and_returns_canonical_batch() -> None:
    calls: list[str] = []
    executor = _executor([_RecordingTool("descriptive_analytics", calls)])
    plan = _plan(
        [
            ExecutionNode(
                node_id="analytics",
                tool_name="descriptive_analytics",
                requirement_ids=["data"],
                source_ids=("sales_smoke",),
            )
        ]
    )

    result = asyncio.run(executor.execute(plan, _context(plan)))

    assert calls == ["analytics"]
    assert result.results[0].status == "ok"
    assert result.results[0].payload is not None
    assert result.results[0].provenance[0].source_id == "sales_smoke"
    assert result.plan_ref.execution_plan_id == plan.execution_id


def test_composite_plan_dispatches_ready_nodes_and_waits_for_dependencies() -> None:
    calls: list[str] = []
    executor = _executor(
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
                source_ids=("sales_smoke",),
            ),
            ExecutionNode(
                node_id="knowledge",
                tool_name="knowledge_search",
                requirement_ids=["knowledge"],
                source_ids=("kb_default",),
            ),
            ExecutionNode(
                node_id="after_analytics",
                tool_name="knowledge_search",
                requirement_ids=["follow_up"],
                source_ids=("kb_default",),
                depends_on=["analytics"],
            ),
        ]
    )

    result = asyncio.run(executor.execute(plan, _context(plan)))

    assert set(calls[:2]) == {"analytics", "knowledge"}
    assert calls[-1] == "after_analytics"
    assert [item.status for item in result.results] == ["ok", "ok", "ok"]
    assert result.partial is False


def test_failed_dependency_is_not_invoked_and_batch_is_not_partial() -> None:
    calls: list[str] = []
    executor = _executor(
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
                source_ids=("sales_smoke",),
            ),
            ExecutionNode(
                node_id="knowledge",
                tool_name="knowledge_search",
                requirement_ids=["knowledge"],
                source_ids=("kb_default",),
                depends_on=["analytics"],
            ),
        ],
        max_calls=1,
    )

    result = asyncio.run(executor.execute(plan, _context(plan)))

    assert calls == ["analytics"]
    assert result.results[1].status == "denied"
    assert result.results[1].error is not None
    assert result.results[1].error.code == "DEPENDENCY_UNAVAILABLE"
    assert result.partial is False


def test_call_budget_denies_one_parallel_node_without_bypass() -> None:
    calls: list[str] = []
    executor = _executor(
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
                source_ids=("sales_smoke",),
            ),
            ExecutionNode(
                node_id="knowledge",
                tool_name="knowledge_search",
                requirement_ids=["knowledge"],
                source_ids=("kb_default",),
            ),
        ],
        max_calls=1,
    )

    result = asyncio.run(executor.execute(plan, _context(plan)))

    assert len(calls) == 1
    assert {item.status for item in result.results} == {"ok", "denied"}
    assert result.partial is True


def test_timeout_is_safe_and_stops_implicit_retry() -> None:
    calls: list[str] = []
    executor = _executor([_RecordingTool("descriptive_analytics", calls, delay_seconds=0.2)])
    plan = _plan(
        [
            ExecutionNode(
                node_id="analytics",
                tool_name="descriptive_analytics",
                requirement_ids=["data"],
                source_ids=("sales_smoke",),
            )
        ],
        max_elapsed_ms=100,
    )
    context = _context(plan)

    result = asyncio.run(executor.execute(plan, context))

    assert calls == ["analytics"]
    assert result.results[0].status == "timeout"
    assert result.results[0].error is not None
    assert result.results[0].error.code == "TOOL_TIMEOUT"


def test_pre_cancelled_run_invokes_no_tools() -> None:
    calls: list[str] = []
    executor = _executor([_RecordingTool("descriptive_analytics", calls)])
    plan = _plan(
        [
            ExecutionNode(
                node_id="analytics",
                tool_name="descriptive_analytics",
                requirement_ids=["data"],
                source_ids=("sales_smoke",),
            )
        ]
    )
    cancellation = ExecutionCancellation()
    cancellation.cancel("OWNER_CANCELLED")

    result = asyncio.run(executor.execute(plan, _context(plan), cancellation=cancellation))

    assert calls == []
    assert result.results[0].status == "cancelled"
    assert result.results[0].error is not None
    assert result.results[0].error.code == "OWNER_CANCELLED"


def test_cancellation_during_tool_call_discards_payload_and_stops_success() -> None:
    calls: list[str] = []
    executor = _executor([_RecordingTool("descriptive_analytics", calls, delay_seconds=0.03)])
    plan = _plan(
        [
            ExecutionNode(
                node_id="analytics",
                tool_name="descriptive_analytics",
                requirement_ids=["data"],
                source_ids=("sales_smoke",),
            )
        ]
    )
    cancellation = ExecutionCancellation()

    async def cancel_while_running():
        task = asyncio.create_task(
            executor.execute(plan, _context(plan), cancellation=cancellation)
        )
        await asyncio.sleep(0.01)
        cancellation.cancel("OWNER_CANCELLED")
        return await task

    result = asyncio.run(cancel_while_running())

    assert calls == ["analytics"]
    assert result.results[0].status == "cancelled"
    assert result.results[0].payload is None
    assert result.results[0].error is not None
    assert result.results[0].error.code == "OWNER_CANCELLED"


def test_unexpected_tool_error_never_leaks_internal_exception_text(caplog) -> None:
    calls: list[str] = []
    executor = _executor([_RecordingTool("descriptive_analytics", calls, raises=True)])
    plan = _plan(
        [
            ExecutionNode(
                node_id="analytics",
                tool_name="descriptive_analytics",
                requirement_ids=["data"],
                source_ids=("sales_smoke",),
            )
        ]
    )

    with caplog.at_level(logging.WARNING, logger="app.application.execution.plan_executor"):
        result = asyncio.run(executor.execute(plan, _context(plan)))
    serialized = result.model_dump_json()

    assert result.results[0].status == "failed"
    assert result.results[0].error is not None
    assert result.results[0].error.code == "TOOL_EXECUTION_FAILED"
    assert "private customer stack detail" not in serialized
    records = [
        record
        for record in caplog.records
        if record.name == "app.application.execution.plan_executor"
    ]
    assert len(records) == 1
    diagnostic = records[0].getMessage()
    assert "node_id=analytics" in diagnostic
    assert "tool_name=descriptive_analytics" in diagnostic
    assert "exception_type=RuntimeError" in diagnostic
    assert "private customer stack detail" not in diagnostic
    assert records[0].exc_info is None


def test_unexpected_tool_error_logs_only_allowlisted_cause_codes(caplog) -> None:
    private = EmbeddingError("private provider response")
    embedding = EmbeddingError("MODEL_PROVIDER_REJECTED")
    embedding.__context__ = private
    error = RetrievalOperationalError("RETRIEVAL_BACKEND_UNAVAILABLE")
    error.__cause__ = embedding
    calls: list[str] = []
    executor = _executor([_RecordingTool("descriptive_analytics", calls, error=error)])
    plan = _plan(
        [
            ExecutionNode(
                node_id="analytics",
                tool_name="descriptive_analytics",
                requirement_ids=["data"],
                source_ids=("sales_smoke",),
            )
        ]
    )

    with caplog.at_level(logging.WARNING, logger="app.application.execution.plan_executor"):
        result = asyncio.run(executor.execute(plan, _context(plan)))

    assert result.results[0].error is not None
    assert result.results[0].error.code == "TOOL_EXECUTION_FAILED"
    diagnostic = caplog.records[-1].getMessage()
    assert (
        "cause_chain=RetrievalOperationalError:RETRIEVAL_BACKEND_UNAVAILABLE>"
        "EmbeddingError:MODEL_PROVIDER_REJECTED>EmbeddingError:unavailable"
    ) in diagnostic
    assert "private provider response" not in diagnostic


def test_executor_enforces_scope_even_if_tool_omits_its_own_guard() -> None:
    calls: list[str] = []
    executor = _executor([_RecordingTool("descriptive_analytics", calls)])
    node = ExecutionNode(
        node_id="analytics",
        tool_name="descriptive_analytics",
        requirement_ids=["data"],
        source_ids=("sales_smoke",),
        entity_refs=("company-allowed",),
    )
    plan = bound_plan([node], entities=("company-allowed",))
    mismatched_context = tool_context(plan, entities=("company-denied",))

    result = asyncio.run(executor.execute(plan, mismatched_context))

    assert calls == []
    assert result.results[0].status == "denied"
    assert result.results[0].error is not None
    assert result.results[0].error.code == "ENTITY_SCOPE_MISMATCH"
