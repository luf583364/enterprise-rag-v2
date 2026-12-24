"""Opt-in acceptance for topic replacement and requested field coverage.

Run with pytest and app.tests.conftest, using the isolated test configuration.
All semantic decisions and business rows are synthetic. Retain failed runs.
"""

import pytest

from app.tests.supervisor_delivery_evidence import read_chat_delivery
from app.tests.test_semantic_task_context import decision, proposal
from app.tests.test_supervisor_sales_http import (  # noqa: F401
    _events,
    chat_harness,
    configured,
    harness,
    provider,
    routed,
    sales_http,
)


@pytest.mark.parametrize("resume", [False, True], ids=["fresh", "new_question"])
def test_complete_request_independent_of_earlier_clarification(sales_http, resume):  # noqa: F811
    h, body, calls, model, scripted = sales_http
    body["workspace_mode"] = "auto"
    if resume:
        first = "帮忙汇总销售额。"
        model.tasks = iter(
            [proposal(first, "business.descriptive_analysis", output="summary")]
        )
        initial = body | {"message": first}
        response = h.client.post("/api/chat", json=initial)
        clarification = read_chat_delivery(h, initial, response)
        clarification.require_completed()
        assert "时间" in clarification.text and not clarification.citations
        assert not calls and not scripted.inputs
        (pending,) = (
            e["clarification"] for e in _events(response.text) if e.get("clarification")
        )
        body.update(
            expected_session_revision=2,
            client_correlation_id="replacement",
            clarification_resume={
                name: pending[name]
                for name in ("resume_token", "pending_route_state_id")
            },
        )
        model.replies = iter([decision("new_question")])
    query = "换个问题，请查询2024年2月的销售额。"
    body["message"] = query
    model.tasks = iter(
        [proposal(query, "business.descriptive_analysis", output="summary")]
    )
    response = h.client.post("/api/chat", json=body)
    result = read_chat_delivery(h, body, response)
    result.require_completed()
    assert not scripted.inputs
    assert calls == [("sales_amount_total_by_month", ("2024-02-01", "2024-03-01"))]
    assert (
        "413 CNY" in result.text
        and "887" not in result.text
        and "955" not in result.text
    )
    assert len(result.citations) == 2


@pytest.mark.anyio
@pytest.mark.parametrize("field", ["采购单价", "计量单位"])
async def test_matched_order_must_disclose_unavailable_field(monkeypatch, field):
    from app.tests import test_goal_database_query_access as orders

    # Change the input alone. Injecting requested_fields at DbService would hide a lost request.
    build_context = orders._query_context

    def query_context(parts):
        ((_, goal),) = parts
        return build_context(((f"请查询订单 RD0792504250068 的{field}。", goal),))

    monkeypatch.setattr(orders, "_query_context", query_context)
    handoff, context, tool, _, _, _ = orders._case()
    binding = await tool.bind_request(context, handoff)
    batch = await orders.PlanExecutor(
        (),
        goal_tools=(binding.tool,),
        goal_execution_enabled=True,
        clock=lambda: orders.NOW,
    ).execute_goals(context)
    evidence = orders.build_goal_business_evidence(
        handoff, context.compilation, batch, tool._factory, assessed_at=orders.NOW
    )
    projection = orders.project_goal_business(
        orders.analyze_goal_business(
            evidence, handoff.route, handoff.grant, analyzed_at=orders.NOW
        ),
        handoff.grant,
        projected_at=orders.NOW,
    )
    assert len(projection.citations) == 1 and "RD0792504250068" in projection.text
    assert field in projection.analysis.entries[0].payload.missing_fields
    assert field in projection.text and "缺少所需字段" in projection.text
