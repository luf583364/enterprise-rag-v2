"""Correct rows with known gaps remain usable without becoming a complete answer."""

import pytest

from app.application.evidence.goal_business_evidence import build_goal_business_evidence
from app.application.delivery.goal_composite_delivery_projection import (
    GoalCompositeDeliveryProjectionV1,
)
from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch
from app.application.execution.plan_executor import PlanExecutor
from app.domain.agent_run.goal_business_analysis import analyze_goal_business
from app.domain.agent_run.goal_business_delivery import project_goal_business
from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1, GoalToolResultV1
from app.tests.test_goal_database_query_access import _case, NOW


async def _delivery(monkeypatch, *, missing=(), truncated=False):
    handoff, context, tool, _, _, compilation = _case(two_orders=True)
    query = tool._service.query

    def with_gaps(*args, **kwargs):
        result = query(*args, **kwargs, requested_fields=list(missing))
        if truncated:
            result = result.model_copy(update={"warnings": [*result.warnings, "result_truncated"]})
        return result

    monkeypatch.setattr(tool._service, "query", with_gaps)
    bound = await tool.bind_request(context, handoff)
    batch = await PlanExecutor(
        (), goal_tools=(bound.tool,), goal_execution_enabled=True, clock=lambda: NOW
    ).execute_goals(context)
    evidence = build_goal_business_evidence(
        handoff, compilation, batch, tool._factory, assessed_at=NOW
    )
    analysis = analyze_goal_business(evidence, handoff.route, handoff.grant, analyzed_at=NOW)
    business = project_goal_business(analysis, handoff.grant, projected_at=NOW)
    status = build_goal_evidence_status_batch(
        handoff.route, compilation, batch, handoff.grant, assessed_at=NOW
    )
    composite = GoalCompositeDeliveryProjectionV1.build(
        route_plan=handoff.route,
        grant=handoff.grant,
        status=status,
        business=business,
        projected_at=NOW,
    )
    return batch, evidence, analysis, composite


@pytest.mark.anyio
@pytest.mark.parametrize(
    "missing,truncated,expected",
    [
        ((), False, "ready"),
        (("采购单价", "采购总额"), False, "partial"),
        (("成交方式", "交期"), False, "partial"),
        ((), True, "partial"),
        (("采购总额",), True, "partial"),
    ],
)
async def test_known_gaps_survive_all_handoffs_and_do_not_erase_valid_rows(
    monkeypatch, missing, truncated, expected
):
    batch, evidence, analysis, composite = await _delivery(
        monkeypatch, missing=missing, truncated=truncated
    )
    assert composite.outcome == expected
    assert batch.disposition == "ok" and batch.used_calls == 2
    assert len(composite.citation_catalog) == 2
    for result, admitted, analyzed in zip(
        batch.results, evidence.entries, analysis.entries, strict=True
    ):
        assert admitted.payload == analyzed.payload == result.typed_payload
        assert analyzed.payload.missing_fields == missing
        assert analyzed.evidence_ids == admitted.evidence_ids
        assert analyzed.citations == admitted.citations
        assert analyzed.limitation_codes == admitted.limitation_codes == result.limitation_codes
        assert ("RESULT_TRUNCATED" in analyzed.limitation_codes) is truncated
    assert "RD0792504250068" in composite.text and "RD87654321" in composite.text
    assert all(field in composite.text for field in missing)
    if truncated:
        assert "不代表全部" in composite.text
    assert type(composite).model_validate(composite.model_dump(mode="json")) == composite


@pytest.mark.anyio
async def test_partial_permission_denial_keeps_independent_business_evidence_deliverable():
    handoff, context, tool, _, _, compilation = _case(two_orders=True)
    binding = await tool.bind_request(context, handoff)
    batch = await PlanExecutor(
        (), goal_tools=(binding.tool,), goal_execution_enabled=True, clock=lambda: NOW
    ).execute_goals(context)
    denied_values = batch.results[1].model_dump(exclude={"content_hash"})
    denied_values.update(
        status="denied",
        typed_payload=None,
        source_versions={},
        error_code="GOAL_EXECUTION_PERMISSION_DENIED",
    )
    denied = GoalToolResultV1.build(**denied_values)
    batch_values = batch.model_dump(exclude={"disposition", "content_hash", "results"})
    batch = GoalExecutionBatchV1.build(
        **batch_values,
        results=(batch.results[0], denied),
    )

    evidence = build_goal_business_evidence(
        handoff, compilation, batch, tool._factory, assessed_at=NOW
    )
    analysis = analyze_goal_business(evidence, handoff.route, handoff.grant, analyzed_at=NOW)
    business = project_goal_business(analysis, handoff.grant, projected_at=NOW)
    status = build_goal_evidence_status_batch(
        handoff.route, compilation, batch, handoff.grant, assessed_at=NOW
    )
    composite = GoalCompositeDeliveryProjectionV1.build(
        route_plan=handoff.route,
        grant=handoff.grant,
        status=status,
        business=business,
        projected_at=NOW,
    )

    assert batch.disposition == "partial"
    assert len(evidence.entries) == len(analysis.entries) == len(business.analysis.entries) == 1
    assert composite.outcome == "partial"
    assert "RD0792504250068" in composite.text
    assert status.entries[1].reason_code == "GOAL_EXECUTION_PERMISSION_DENIED"
    assert "暂无可交付的事实回答" in composite.text


def test_business_payload_families_cannot_be_substituted():
    from app.domain.agent_run.execution_result import (
        AggregateMetricsPayload,
        BusinessRecordsPayload,
        OrderRangeRecordsPayloadV1,
    )
    from app.domain.agent_run.goal_business_analysis import matches_business_payload

    metrics = AggregateMetricsPayload(metrics=(), row_count=0)
    orders = BusinessRecordsPayload.model_construct()
    order_range = OrderRangeRecordsPayloadV1.model_construct()
    for kind in ("business.comparison", "business.descriptive_analysis"):
        assert matches_business_payload(kind, metrics)
        assert not matches_business_payload(kind, orders)
        assert not matches_business_payload(kind, order_range)
    assert not matches_business_payload("business.order.lookup", metrics)
    for payload in (orders, order_range):
        assert matches_business_payload("business.order.lookup", payload)
    for payload in (metrics, orders, order_range, None):
        assert not matches_business_payload("knowledge.question_answer", payload)
