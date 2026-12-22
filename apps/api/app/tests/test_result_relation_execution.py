"""Approved relation contracts through the existing compiler and scheduler."""

from datetime import timedelta

import pytest

from app.application.execution.plan_executor import PlanExecutor
from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.application.execution.result_relation_binding import bind_result_relation
from app.domain.agent_run.goal_execution_result import GoalToolResponseV1
from app.tests.test_multi_goal_result_binding import (
    _dependent_context,
    _FakeAnalyticsTool,
    CLARIFICATION_NOW,
)
from app.tests.test_result_relations import records, relation


@pytest.mark.anyio
@pytest.mark.parametrize(
    "case", ["ready", "no_match", "empty", "failed", "denied", "relation_changed", "source_changed"]
)
async def test_registered_invoice_relation_consumes_actual_predecessor_keys(tmp_path, case):
    now = CLARIFICATION_NOW + timedelta(seconds=2)
    contract = relation(
        source_capability="descriptive_analytics", target_capability="descriptive_analytics"
    )
    invoices = records(
        dict(company_id="c1", invoice_id="i1"), dict(company_id="c1", invoice_id="i2")
    )
    payments = records(
        dict(company_id="c1", invoice_ref="i1", payment_id="p1"),
        dict(company_id="c1", invoice_ref="i1", payment_id="p2"),
    )

    class Tool(_FakeAnalyticsTool):
        output_type = "business_records.v1"
        supports_goal_dependencies = True
        dependency_input_types = ("business_records.v1",)
        result_relations = (contract,)

        async def execute_goal(self, invocation, dependencies, cancellation):
            self.calls.append(invocation.goal_id)
            if not dependencies:
                if case in {"empty", "failed", "denied"}:
                    return GoalToolResponseV1(
                        status=case,
                        source_versions={"fixture": "1"},
                        error_code="SYNTHETIC_FAILURE" if case != "empty" else None,
                    )
                return GoalToolResponseV1(
                    status="ok", typed_payload=invoices, source_versions={"fixture": "1"}
                )
            node = next(
                n for n in context.compilation.plan.nodes if n.node_id == invocation.node_id
            )
            selected, keys = bind_result_relation(
                context,
                None,
                node,
                dependencies,
                relations=(
                    relation(
                        source_capability="descriptive_analytics",
                        target_capability="descriptive_analytics",
                        version="2",
                    ),
                )
                if case == "relation_changed"
                else (contract,),
                current_versions=lambda *args: {
                    "fixture": "2" if case == "source_changed" else "1"
                },
                now=now,
            )
            assert keys == {("c1", "i1"): ("record-0",), ("c1", "i2"): ("record-1",)}
            assert selected == contract
            return GoalToolResponseV1(
                status="empty" if case == "no_match" else "ok",
                typed_payload=None if case == "no_match" else payments,
                source_versions={"fixture": "1"},
            )

    tool = Tool()
    context, _ = _dependent_context(tmp_path, tool)
    consumer = context.compilation.plan.nodes[1]
    assert consumer.inputs[f"relation:{consumer.depends_on[0]}"] == contract.content_hash
    executor = PlanExecutor(
        (),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        goal_result_binding_enabled=True,
        clock=lambda: now,
    )
    batch = await executor.execute_goals(context)
    if case == "denied":
        assert tool.calls == ["goal-1"]
        assert batch.disposition == "denied"
        assert [r.status for r in batch.results] == ["denied", "blocked"]
        assert batch.results[1].error_code == "DEPENDENCY_UNAVAILABLE"
        return
    if case.endswith("changed"):
        assert tool.calls == ["goal-1", "goal-2"]
        assert batch.disposition == "partial"
        assert [r.status for r in batch.results] == ["ok", "denied"]
        assert batch.results[1].typed_payload is None
        return
    if case in {"empty", "failed"}:
        assert tool.calls == ["goal-1"]
        assert batch.used_calls == 1
        assert batch.results[0].status == case
        assert batch.results[1].status in {"blocked", "cancelled"}
    else:
        assert [r.status for r in batch.results] == ["ok", "empty" if case == "no_match" else "ok"]
        assert batch.used_calls == 2
        assert tool.calls == ["goal-1", "goal-2"]


@pytest.mark.parametrize(
    "contracts", [(), (relation(status="candidate"),), (relation(), relation(relation_id="other"))]
)
def test_draft_or_ambiguous_relation_does_not_dispatch_dependent_tool(tmp_path, contracts):
    tool = _FakeAnalyticsTool()
    tool.output_type = "business_records.v1"
    tool.supports_goal_dependencies = True
    tool.dependency_input_types = (tool.output_type,)
    tool.result_relations = tuple(
        c.model_copy(
            update={
                "source_capability": tool.capability_id,
                "target_capability": tool.capability_id,
            }
        )
        for c in contracts
    )
    context, _ = _dependent_context(tmp_path, tool)
    assert [d.disposition for d in context.compilation.decisions] == ["scheduled", "unavailable"]
    assert len(context.compilation.plan.nodes) == 1
