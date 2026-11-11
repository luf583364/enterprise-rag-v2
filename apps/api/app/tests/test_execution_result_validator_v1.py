import asyncio

import pytest

from app.application.execution.agent_tools import ToolExecutionContext, ToolResultEnvelope
from app.application.execution.execution_result_validator import (
    ExecutionResultValidationError,
    ExecutionResultValidator,
)
from app.application.orchestration.orchestration_runtime import ExecutionRunOptions
from app.application.execution.plan_executor import PlanExecutor
from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.agent_run.execution_result import AggregateMetric, AggregateMetricsPayload
from app.tests._execution_control_fixtures import NOW, bound_plan, tool_context


class _SuccessTool:
    tool_name = "descriptive_analytics"

    async def execute(
        self, node: ExecutionNode, context: ToolExecutionContext
    ) -> ToolResultEnvelope:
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


def _valid_case():
    node = ExecutionNode(
        node_id="analytics",
        tool_name="descriptive_analytics",
        requirement_ids=["data"],
        source_ids=("sales_smoke",),
    )
    plan = bound_plan([node])
    context = tool_context(plan)
    options = ExecutionRunOptions(
        idempotency_key="req-1:exec-1:round-1",
        expected_plan_revision=1,
    )
    batch = asyncio.run(
        PlanExecutor([_SuccessTool()], clock=lambda: NOW).execute(
            plan,
            context,
            idempotency_key=options.idempotency_key,
        )
    )
    return batch, context, options


def test_validator_accepts_exact_scope_bound_batch() -> None:
    batch, context, options = _valid_case()

    assert (
        ExecutionResultValidator().validate(batch, control=context.control, options=options)
        == batch
    )


@pytest.mark.parametrize(
    ("field", "value", "expected_code"),
    [
        ("idempotency_key", "wrong-key", "BATCH_IDEMPOTENCY_KEY_MISMATCH"),
        ("status", "failed", "MALFORMED_EXECUTION_BATCH"),
        ("results", (), "MALFORMED_EXECUTION_BATCH"),
    ],
)
def test_validator_rejects_tampered_batch(field, value, expected_code) -> None:
    batch, context, options = _valid_case()
    tampered = batch.model_copy(update={field: value})

    with pytest.raises(ExecutionResultValidationError) as caught:
        ExecutionResultValidator().validate(tampered, control=context.control, options=options)

    assert caught.value.code == expected_code


def test_validator_rejects_stale_expected_revision() -> None:
    batch, context, options = _valid_case()
    stale = options.model_copy(update={"expected_plan_revision": 2})

    with pytest.raises(ExecutionResultValidationError) as caught:
        ExecutionResultValidator().validate(batch, control=context.control, options=stale)

    assert caught.value.code == "STALE_PLAN_REVISION"
