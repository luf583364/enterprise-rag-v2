"""A matched order must still account for the fields requested in each bound goal."""

from dataclasses import replace

import pytest

from app.application.delivery.goal_composite_delivery_projection import (
    GoalCompositeDeliveryProjectionV1,
)
from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch
from app.domain.context.requested_fields import requested_order_fields
from app.tests import test_goal_database_query_access as orders


@pytest.mark.parametrize(
    "query,expected",
    [
        ("查询订单 rd12349876 的详细资料，简要回答。", ()),
        ("订单 RD12349876 详情。请简要回答。", ()),
        ("请查 RD12349876 的币种，税率和折扣。", ("币种", "税率", "折扣")),
        ("RD12349876 的币种，请不要显示合同金额。", ("币种",)),
        ("RD12349876 的税率和计价单位，请用表格回答。", ("税率", "计价单位")),
        ("订单 RD12349876 详情，先不要显示合同金额。", ()),
        (
            "查 RD12349876 的到期日、原来约定的结算时间，不查费用。",
            ("到期日", "原来约定的结算时间"),
        ),
        ("RD12349876，列出税率，币种和折扣，别显示电话。", ("税率", "币种", "折扣")),
        ("请展示付款条件和汇率，单号 RD12349876", ("付款条件", "汇率")),
        ("RD12349876 这单有没有结清？", ("结清状态",)),
        ("订单 RD12349876，请问是否已经结清？", ("结清状态",)),
        ("请列出合同编号，收款银行，订单号 RD12349876", ("合同编号", "收款银行")),
        ("RD12349876 的收款人是谁，是否已签字？", ("收款人", "签字状态")),
        ("RD12349876 的审核状态，显示折扣与折扣。", ("审核状态", "折扣")),
        ("订单 RD12349876 与 RD87654321 的税率", ()),
        ("查 EP12349876 的交接人。", ()),
        ("查询牌号 K800 并列出结算币种。", ()),
    ],
)
def test_order_requirements_are_scoped_and_do_not_rewrite_qualifiers(query, expected):
    assert requested_order_fields(query) == expected


def test_ambiguous_and_masked_fields_cannot_prove_coverage():
    from app.domain.db.models import DbPresentationSpec, DbResultDTO
    from app.domain.db.result_policy import apply_result_policy, missing_order_fields
    from app.domain.db.sql_builder import SqlQuery
    from app.application.execution.tool_payload_adapters import db_result_to_business_records

    query = SqlQuery(
        sql="SELECT NET, TOTAL, CONTACT FROM orders",
        columns=["NET", "TOTAL", "CONTACT"],
        sensitive_fields=["CONTACT"],
        presentation=DbPresentationSpec(
            field_labels={"NET": "金额", "TOTAL": "金额", "CONTACT": "联系人"}
        ),
    )
    result = apply_result_policy(
        DbResultDTO(columns=query.columns, rows=[[3, 4, "restricted"]]), query
    )
    result.missing_fields = missing_order_fields(["金额", "CONTACT", "金额"], result, query)
    payload = db_result_to_business_records(result)
    assert payload.missing_fields == ("金额", "CONTACT的可见值")
    assert payload.records[0].values["CONTACT"] == "***"
    assert "restricted" not in payload.model_dump_json()


@pytest.mark.anyio
async def test_different_order_requests_keep_separate_gaps_and_matching_rows(monkeypatch):
    original = orders._query_context

    def input_queries(parts):
        return original(
            (
                ("请查 RD0792504250068 的结算币种和折扣率。", parts[0][1]),
                ("订单 RD87654321 是否已经签收？", parts[1][1]),
            )
        )

    monkeypatch.setattr(orders, "_query_context", input_queries)
    handoff, context, tool, _, _, compilation = orders._case(two_orders=True)
    bound = await tool.bind_request(context, handoff)
    batch = await orders.PlanExecutor(
        (), goal_tools=(bound.tool,), goal_execution_enabled=True, clock=lambda: orders.NOW
    ).execute_goals(context)
    assert batch.used_calls == 2 and batch.disposition == "ok"
    evidence = orders.build_goal_business_evidence(
        handoff, compilation, batch, tool._factory, assessed_at=orders.NOW
    )
    analysis = orders.analyze_goal_business(
        evidence, handoff.route, handoff.grant, analyzed_at=orders.NOW
    )
    delivery = GoalCompositeDeliveryProjectionV1.build(
        route_plan=handoff.route,
        grant=handoff.grant,
        status=build_goal_evidence_status_batch(
            handoff.route, compilation, batch, handoff.grant, assessed_at=orders.NOW
        ),
        business=orders.project_goal_business(analysis, handoff.grant, projected_at=orders.NOW),
        projected_at=orders.NOW,
    )
    assert delivery.outcome == "partial" and len(delivery.citation_catalog) == 2
    assert [entry.payload.missing_fields for entry in analysis.entries] == [
        ("结算币种", "折扣率"),
        ("签收状态",),
    ]
    assert "缺少所需字段：结算币种、折扣率" in delivery.text
    assert "缺少所需字段：签收状态" in delivery.text


@pytest.mark.anyio
@pytest.mark.parametrize("restricted", ["none", "masked", "hidden", "null"])
async def test_order_fields_use_approved_labels_after_result_policy(monkeypatch, restricted):
    original = orders._query_context
    query = "请查订单 RD0792504250068，列出币种、订单总额、币种。"
    monkeypatch.setattr(orders, "_query_context", lambda parts: original(((query, parts[0][1]),)))
    handoff, context, tool, _, _, compilation = orders._case()
    catalog = tool._factory.access_factory.catalog
    catalog._items[0] = replace(
        catalog._items[0],
        sql="SELECT ORDERNUM, CCY, GROSS FROM orders WHERE ORDERNUM = :order_no",
        result_fields=("ORDERNUM", "CCY", "GROSS"),
        field_labels={"ORDERNUM": "订单号", "CCY": "币种", "GROSS": "订单总额"},
        sensitive_fields=("GROSS",) if restricted == "masked" else (),
        role_fields={"viewer": ("ORDERNUM", "CCY")} if restricted == "hidden" else {},
    )
    value = None if restricted == "null" else 456789
    tool._service._executor = orders.InMemorySqlExecutor(
        {("sales_order", "RD0792504250068"): [["RD0792504250068", "CNY", value]]}
    )
    bound = await tool.bind_request(context, handoff)
    batch = await orders.PlanExecutor(
        (), goal_tools=(bound.tool,), goal_execution_enabled=True, clock=lambda: orders.NOW
    ).execute_goals(context)
    assert batch.used_calls == 1 and batch.disposition == "ok"
    evidence = orders.build_goal_business_evidence(
        handoff, compilation, batch, tool._factory, assessed_at=orders.NOW
    )
    analysis = orders.analyze_goal_business(
        evidence, handoff.route, handoff.grant, analyzed_at=orders.NOW
    )
    projection = orders.project_goal_business(analysis, handoff.grant, projected_at=orders.NOW)
    (entry,) = analysis.entries
    assert "CNY" in projection.text and len(projection.citations) == 1
    if restricted in ("masked", "hidden"):
        assert entry.payload.missing_fields == ("订单总额",) and entry.has_known_gaps
        assert "456789" not in projection.text and "缺少所需字段：订单总额" in projection.text
        if restricted == "hidden":
            assert "GROSS" not in projection.text
    else:
        assert not entry.payload.missing_fields and not entry.has_known_gaps
        assert ("GROSS：未提供" if restricted == "null" else "456789") in projection.text
