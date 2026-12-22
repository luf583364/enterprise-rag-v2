"""Synthetic execution counts and relationship coverage, never row contents."""

from datetime import UTC, datetime
from types import SimpleNamespace as NS

import pytest
from pydantic import ValidationError

from app.application.execution.execution_progress import ExecutionProgress, query_activity
from app.domain.agent_run.execution_result import BusinessRecordsPayload, BusinessRecord
from app.domain.agent_run.goal_execution_result import GoalToolResultV1
from app.domain.agent_run.task_progress_v2 import (
    ExecutionTaskProgressV2,
    ExecutionOperationProgressV2,
)
from app.domain.db.lf_order_detail import SALES_DETAIL, SHIPMENT_DETAIL
from app.domain.db.result_relations import APPROVED_RESULT_RELATIONS
from app.domain.entity_registry.relations import (
    verify_relation_result,
    select_result_relation,
    ResultRelationProofV1,
)


def receipt(rule, rows):
    now = datetime.now(UTC)
    payload = (
        BusinessRecordsPayload(
            columns=tuple(rows[0]),
            records=tuple(
                BusinessRecord(record_id=f"private-{i}", values=row) for i, row in enumerate(rows)
            ),
        )
        if rows
        else None
    )
    return GoalToolResultV1.build(
        request_id="req",
        trace_id="trace",
        goal_id="goal",
        node_id=rule,
        requirement_id="requirement",
        actor_id="actor",
        release_id="release",
        parent_grant_hash="1" * 64,
        node_scope_hash="2" * 64,
        tool_name=rule,
        capability_id=rule,
        status="ok" if rows else "empty",
        typed_payload=payload,
        started_at=now,
        completed_at=now,
        duration_ms=0,
    )


def test_distinct_orders_and_shipments_and_persisted_snapshot():
    orders = receipt(SALES_DETAIL, [{"order_num": x} for x in ("secret-a", "secret-b", "secret-c")])
    shipments = receipt(
        SHIPMENT_DETAIL,
        [{"order_num": "secret-b", "express_num": x} for x in ("shipment-1", "shipment-2")],
    )
    relation = select_result_relation(APPROVED_RESULT_RELATIONS, SALES_DETAIL, SHIPMENT_DETAIL)
    proof = ResultRelationProofV1(
        relation=relation,
        source_goal_id="goal",
        source_result_hash=orders.content_hash,
        record_links=verify_relation_result(
            relation, orders.typed_payload, shipments.typed_payload
        ),
    )
    results = (orders, shipments)
    entries = [
        NS(
            result_hash=r.content_hash,
            node_id=r.node_id,
            relation_proofs=(proof,) if r is shipments else (),
        )
        for r in results
    ]
    nodes = [NS(node_id=r.node_id, capability_id=r.capability_id) for r in results]
    progress = ExecutionProgress("req", lambda: None)
    progress.update(agent_run_id="run", plan_revision=1)
    progress.business(
        NS(request_id="req", entries=entries, assessed_at=datetime.now(UTC)),
        NS(compilation=NS(plan=NS(nodes=nodes)), batch=NS(results=results)),
        include_queries=True,
    )
    data = progress.finish("limited").model_dump_json()
    assert "secret-" not in data and "private-" not in data and "shipment-1" not in data
    ops = ExecutionTaskProgressV2.model_validate_json(data).operations
    assert [(op.observation.kind, op.observation.count) for op in ops] == [
        ("orders", 3),
        ("shipments", 2),
        ("matches", 1),
    ]
    assert ops[-1].observation.unmatched == 2
    assert ops[0].operation_id == query_activity("run", 1, nodes[0])["operation_id"]


def test_empty_is_not_failed_or_limited():
    node = NS(node_id="sales", capability_id=SALES_DETAIL)
    empty = receipt(SALES_DETAIL, [])
    assert query_activity("run", 0, node, empty)["observation"]["count"] == 0
    for status in ("denied", "failed", "cancelled", "blocked", "timeout"):
        assert "observation" not in query_activity(
            "run", 0, node, empty.model_copy(update={"status": status})
        )
    assert "observation" not in query_activity(
        "run", 0, node, empty.model_copy(update={"limitation_codes": ("limited",)})
    )


@pytest.mark.parametrize(
    "bad",
    [
        {"kind": "matches", "count": 2},
        {"kind": "orders", "count": True},
        {"kind": "orders", "count": -1},
        {"kind": "orders", "count": 1, "unmatched": 0},
        {"kind": "orders", "count": 1, "rows": ["raw"]},
    ],
)
def test_invalid_observation_rejected(bad):
    with pytest.raises(ValidationError):
        ExecutionOperationProgressV2(
            operation_id="op-0000000000000001",
            kind="query",
            ordinal=1,
            label="query",
            status="completed",
            observation=bad,
        )
