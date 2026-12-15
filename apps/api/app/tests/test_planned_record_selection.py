"""Synthetic test adapter only. Production has no published sales-to-shipment bridge."""

from datetime import timedelta
import sqlite3

import pytest

from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.application.execution.plan_executor import PlanExecutor
from app.application.execution.result_relation_binding import bind_result_relation
from app.domain.agent_run.execution_result import BusinessRecord, BusinessRecordsPayload
from app.domain.agent_run.goal_execution_result import GoalToolResponseV1
from app.tests.test_multi_goal_result_binding import _dependent_context, CLARIFICATION_NOW
from app.tests.test_result_relations import relation


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def records():
    db = sqlite3.connect(":memory:")
    db.executescript("""
        CREATE TABLE sales(id TEXT, customer TEXT, month TEXT, amount INTEGER);
        CREATE TABLE shipments(id TEXT, waybill TEXT);
        INSERT INTO sales VALUES ('RD2025060001','test','2025-06',100),
          ('RD2025060002','test','2025-06',200), ('RD2025060003','other','2025-06',400),
          ('RD2025050004','test','2025-05',800);
        INSERT INTO shipments VALUES ('RD2025060001','WB01'), ('RD2025060001','WB02'),
          ('RD2025060001','WB02'), ('RD2025060003','WB03'), ('RD2025050004','WB04');
    """)
    yield db
    db.close()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "case", ["matched", "empty_sales", "no_shipments", "failed", "denied", "expired"]
)
async def test_only_predecessor_order_ids_enter_synthetic_logistics_adapter(
    tmp_path, records, case
):
    calls = []
    now = CLARIFICATION_NOW + timedelta(seconds=2)
    contract = relation(
        relation_id="test.orders.shipments",
        entity_namespace="test.order",
        source_capability="descriptive_analytics",
        target_capability="descriptive_analytics",
        source_fields=("id",),
        target_fields=("id",),
        source_grain=("id",),
        target_grain=("id", "waybill"),
    )

    class SyntheticRecordLookup:
        # Reuse a registered test scope and the real DAG scheduler. The adapter and rows are synthetic.
        tool_name = capability_id = "descriptive_analytics"
        output_type = "business_records.v1"
        supports_goal_dependencies = True
        dependency_input_types = ("business_records.v1",)
        result_relations = (contract,)

        async def execute_goal(self, invocation, dependencies, cancellation):
            versions = {"fixture": "fixture-v1"}
            if invocation.goal_id == "goal-1":
                assert not dependencies
                rows = records.execute(
                    "SELECT id, amount FROM sales WHERE customer=? AND month=? ORDER BY id",
                    ("test", "2025-07" if case == "empty_sales" else "2025-06"),
                ).fetchall()
                columns = ("id", "amount")
            else:
                node = next(
                    node
                    for node in context.compilation.plan.nodes
                    if node.node_id == invocation.node_id
                )
                _, keys = bind_result_relation(
                    context,
                    None,
                    node,
                    dependencies,
                    relations=self.result_relations,
                    current_versions=lambda *_: versions,
                    now=now,
                )
                ids = tuple(order_id for (order_id,) in keys)
                calls.append(ids)
                if case == "expired":
                    return GoalToolResponseV1(status="denied", error_code="SCOPE_GRANT_EXPIRED")
                if case in ("failed", "denied"):
                    return GoalToolResponseV1(
                        status=case, error_code="FIXTURE_LOGISTICS_UNAVAILABLE"
                    )
                placeholders = ",".join("?" for _ in ids)
                rows = records.execute(
                    f"SELECT DISTINCT id,waybill FROM shipments WHERE id IN ({placeholders}) ORDER BY id,waybill",
                    ids,
                ).fetchall()
                columns = ("id", "waybill")
            if not rows:
                return GoalToolResponseV1(status="empty", source_versions=versions)
            payload = BusinessRecordsPayload(
                columns=columns,
                records=tuple(
                    BusinessRecord(
                        record_id=f"row-{i}", values=dict(zip(columns, row, strict=True))
                    )
                    for i, row in enumerate(rows)
                ),
            )
            return GoalToolResponseV1(status="ok", typed_payload=payload, source_versions=versions)

    if case == "no_shipments":
        records.execute("DELETE FROM shipments WHERE id='RD2025060001'")
    tool = SyntheticRecordLookup()
    context, _ = _dependent_context(tmp_path, tool)
    consumer = context.compilation.plan.nodes[1]
    assert consumer.inputs[f"relation:{consumer.depends_on[0]}"] == contract.content_hash
    executor = PlanExecutor(
        tools=(),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        goal_result_binding_enabled=True,
        clock=lambda: now,
    )
    if case == "expired":
        with pytest.raises(ExecutionScopeViolation, match="SCOPE_GRANT_EXPIRED"):
            await executor.execute_goals(context)
        assert calls == [("RD2025060001", "RD2025060002")]
        return
    batch = await executor.execute_goals(context)
    sales, logistics = batch.results
    if case == "empty_sales":
        assert (sales.status, logistics.error_code, calls) == (
            "empty",
            "DEPENDENCY_INPUT_EMPTY",
            [],
        )
        return
    assert calls == [("RD2025060001", "RD2025060002")]
    orders = sales.typed_payload.records
    assert sum(row.values["amount"] for row in orders) == 300
    if case in ("failed", "denied"):
        assert logistics.status == case and logistics.typed_payload is None
        return
    assert logistics.status == ("empty" if case == "no_shipments" else "ok")
    waybills = logistics.typed_payload.records if logistics.typed_payload else ()
    # Reference projection only: preserve the sales grain, including orders without a matching row.
    table = {
        row.values["id"]: [
            w.values["waybill"] for w in waybills if w.values["id"] == row.values["id"]
        ]
        for row in orders
    }
    assert table == {
        "RD2025060001": [] if case == "no_shipments" else ["WB01", "WB02"],
        "RD2025060002": [],
    }
