"""User phrasing must not change an approved metric or erase a clarification."""

import pytest

from app.domain.query_routing.lf_metric_intent import (
    analytical_metric_status,
    select_lf_metric_intent,
)
from app.tests.test_v2_lf_sales_projection import _candidate, _routing
from app.tests.test_goal_routing_service import _envelope, _packet


@pytest.mark.parametrize(
    "query",
    [
        "帮我查下一下，去年7月份的销售数据",
        "看看2025年7月销售情况",
        "分析2025年的业务表现",
    ],
)
def test_analytical_request_without_metric_requires_confirmation(query):
    assert analytical_metric_status(query) == "unconfirmed"
    result = _routing(_candidate(query)).route(packet=_packet(query), envelope=_envelope(query))
    assert result.status == "clarify"
    assert "objective" in result.missing_requirements
    assert not result.goals
    assert result.grant is None


@pytest.mark.parametrize(
    "query",
    [
        "查询2025年7月销售额",
        "查找2025年7月销售总额",
        "请输出2025年7月销售额",
        "帮我看一下2025年7月的销售额吧",
        "统计2025年7月销售额",
    ],
)
def test_same_metric_phrasings_reach_same_governed_route(query):
    intent = select_lf_metric_intent(query)
    assert intent is not None and intent.metric_id == "sales_amount_total"
    checked = []
    result = _routing(_candidate(query), guard=lambda e, rules: checked.append(rules)).route(
        packet=_packet(query), envelope=_envelope(query)
    )
    assert result.status == "proceed"
    assert checked == [("sales_amount_total",)]
    assert result.goals[0].goal_type == "business.descriptive_analysis"


@pytest.mark.parametrize(
    "query",
    [
        "查询订单记录，输出销售总额",
        "列出2025年7月订单明细的销售额",
        "查询RD3601803140042的销售总额",
    ],
)
def test_record_field_request_is_not_an_aggregate_metric(query):
    assert select_lf_metric_intent(query) is None


def test_metric_presence_is_not_the_same_as_single_metric_execution_support():
    assert analytical_metric_status("2025年销售额和销售订单数") is None
    assert analytical_metric_status("2025年PP销量") == "unapproved"


def test_native_metric_clarification_resumes_same_plan_and_preserves_time(tmp_path):
    from app.application.query_routing.route_plan_service import RoutePlanService
    from app.domain.query_routing.pending_state import PendingRouteResume
    from app.domain.query_routing.route_plan_validator import RoutePlanValidator
    from app.tests.test_route_plan_fixtures import _clarification
    from app.tests.test_goal_routing_service import NOW, _registries

    original = "看看2025年7月销售情况"
    routing = _routing(_candidate(original))
    service = RoutePlanService(
        goal_routing=routing,
        validator=RoutePlanValidator(_registries()[0]),
        clarification=_clarification(tmp_path),
        pending_enabled=True,
        clock=lambda: NOW,
        multi_goal_route_entry_enabled=True,
        multi_goal_execution_enabled=True,
    )
    first = service.plan(packet=_packet(original), envelope=_envelope(original))
    assert first.plan.disposition == "clarify"
    assert "指标" in first.plan.clarification.safe_question
    reply = "销售额"
    effective = original + "，指标：" + reply
    routing._understanding._understander.response = _candidate(effective)
    final = service.plan(
        packet=_packet(reply, effective_query=effective),
        envelope=_envelope(reply),
        continuation=PendingRouteResume(
            pending_route_state_id=first.plan.clarification.pending_route_state_ref,
            resume_token=first.plan.clarification.resume_token,
        ),
    )
    assert final.plan.disposition == "proceed", final
    assert final.multi_goal_handoff is None
    assert final.plan.route_plan_id == first.plan.route_plan_id
    assert final.plan.revision == first.plan.revision + 1
    assert final.plan.goals[0].standalone_query == effective
    assert all(
        r.time_scope == "2025-07-01/2025-07-31" for r in final.plan.goals[0].evidence_requirements
    )


@pytest.mark.parametrize(
    "metric", ["销售额", "销售订单数", "实际应付金额", "物流运单数", "实际出库吨数"]
)
@pytest.mark.parametrize("edit", ["改成2024年，月份不变", "改成去年", "改为2024年，其他条件不变"])
def test_edit_after_bare_metric_keeps_original_user_time_and_never_uses_answer_facts(metric, edit):
    from app.domain.context.tool import ConversationContextTool
    from app.domain.agent_run.models import AgentRunEnvelope
    from app.schemas.chat import ChatTurn

    history = [
        ChatTurn(role="user", content="看看2025年7月业务情况，先不要查询，只解释需求"),
        ChatTurn(role="assistant", content="请确认指标。"),
        ChatTurn(role="user", content=metric),
        ChatTurn(role="assistant", content="错误示例：2030年1月，总数9000。这不是用户条件。"),
    ]
    packet = ConversationContextTool().build_packet(
        full_history=history,
        envelope=AgentRunEnvelope(
            raw_query=edit, workspace_mode="auto", request_id="edit", session_id=None
        ),
    )
    assert packet.query_plan.action == "rewrite"
    assert packet.selected_count == 2
    assert [t.content for t in packet.selected_turns if t.role == "user"] == [
        history[0].content,
        metric,
    ]
    assert all(
        token in packet.effective_query for token in (metric, "7月", "先不要查询", "只解释需求")
    )
    assert ("去年" if "去年" in edit else "2024年") in packet.effective_query
    assert all(token not in packet.effective_query for token in ("2025年", "2030年", "9000"))


@pytest.mark.parametrize(
    ("original_period", "period", "metric"),
    [
        ("2019年", "2019年整年", "销售额"),
        ("2023年7月份", "2024年全年", "销售订单数"),
        ("2023年全年", "2024年第三季度", "实际应付金额"),
    ],
)
def test_period_reply_after_an_unsuccessful_query_retains_user_metric(
    original_period, period, metric
):
    from app.domain.agent_run.models import AgentRunEnvelope
    from app.domain.context.tool import ConversationContextTool
    from app.schemas.chat import ChatTurn

    history = [
        ChatTurn(role="user", content=f"{original_period}华东的销售数据是多少？"),
        ChatTurn(role="assistant", content="请确认指标。"),
        ChatTurn(role="user", content=metric),
        ChatTurn(role="assistant", content="该时段无法查询，数据始于2030年。"),
    ]
    packet = ConversationContextTool().build_packet(
        full_history=history,
        envelope=AgentRunEnvelope(
            raw_query=period, workspace_mode="auto", request_id="period", session_id=None
        ),
    )
    assert packet.query_plan.action == "rewrite"
    assert packet.effective_query == f"{period}华东的销售数据是多少？；本次指标：{metric}"
    assert [turn.content for turn in packet.selected_turns if turn.role == "user"] == [
        history[0].content,
        metric,
    ]
    assert packet.query_plan.rule_hit == "explicit_condition_edit"


def test_explanation_after_condition_edit_retains_dependency_chain_in_memory():
    from app.domain.context.working_memory import select_working_memory
    from app.schemas.chat import ChatTurn

    turns = [
        ChatTurn(role="user", content=text)
        for text in (
            "看看2025年7月销售情况",
            "销售额",
            "改成2024年，月份不变",
        )
    ]
    selected = select_working_memory("不要查询，只告诉我你理解的需求", turns, config={})
    assert selected.selected_turns == turns


@pytest.mark.parametrize(
    "query,start,end",
    [
        ("去年7月份销售额", "2025-07-01", "2025-07-31"),
        ("今年三月销售额", "2026-03-01", "2026-03-31"),
        ("前年12月销售额", "2024-12-01", "2024-12-31"),
        ("去年7月至8月销售额", "2025-07-01", "2025-08-31"),
    ],
)
def test_relative_year_with_month_keeps_explicit_month_grain(query, start, end):
    from datetime import date
    from app.domain.analytics.time_model import resolve_time_expression

    result = resolve_time_expression(
        query,
        reference_date=date(2026, 10, 26),
        relative_periods=True,
        compact_same_year_ranges=True,
    )
    assert result.time_range.start.isoformat() == start
    assert result.time_range.end.isoformat() == end
    assert result.time_range.timezone == "Asia/Shanghai"
    disabled = resolve_time_expression(
        query,
        reference_date=date(2026, 10, 26),
        relative_periods=False,
        compact_same_year_ranges=True,
    )
    assert disabled.time_range is None and disabled.missing_slots


@pytest.mark.parametrize(
    "query,start,end",
    [
        ("查询去年7月份销售额", "2025-07-01", "2025-07-31"),
        ("查找上月销售订单数", "2026-06-01", "2026-06-30"),
        ("统计今年销售额", "2026-01-01", "2026-07-20"),
        ("查询2024年7月份销售额", "2024-07-01", "2024-07-31"),
    ],
)
@pytest.mark.parametrize("cutoff", ["2020-04-02", "2025-12-31"])
def test_business_period_is_independent_of_data_cutoff(query, start, end, cutoff):
    from datetime import date

    routing = _routing(_candidate(query))
    routing._source_reference_date = date.fromisoformat(cutoff)
    routing._relative_time_enabled = True
    result = routing.route(packet=_packet(query), envelope=_envelope(query))
    assert result.status == "proceed"
    assert result.resolved.time_range.start.isoformat() == start
    assert result.resolved.time_range.end.isoformat() == end
    assert all(r.time_scope == f"{start}/{end}" for r in result.goals[0].evidence_requirements)


def test_business_last_year_uses_declared_timezone_at_year_boundary():
    from datetime import datetime, UTC, date

    query = "查询去年7月份销售额"
    envelope = _envelope(query)
    envelope = envelope.model_copy(
        update={
            "request_context": envelope.request_context.model_copy(
                update={"received_at": datetime(2025, 12, 31, 16, 30, tzinfo=UTC)}
            )
        }
    )
    routing = _routing(_candidate(query))
    routing._relative_time_enabled = True
    routing._source_reference_date = date(2020, 4, 2)
    result = routing.route(packet=_packet(query), envelope=envelope)
    assert result.status == "proceed"
    assert result.resolved.time_range.start == date(2025, 7, 1)
    assert result.resolved.time_range.end == date(2025, 7, 31)


def test_report_and_business_last_month_share_the_envelope_clock():
    from datetime import date, timedelta
    from app.application.reporting.report_request_resolver import ReportRequestResolver

    query = "查询上月销售额"
    routing = _routing(_candidate(query))
    routing._relative_time_enabled = True
    routing._source_reference_date = date(2020, 4, 2)
    business = routing.route(packet=_packet(query), envelope=_envelope(query))
    report = ReportRequestResolver(sales_interaction_enabled=True).resolve(
        envelope=_envelope("生成上月销售报表")
    )
    assert report.status == "resolved" and business.status == "proceed"
    assert (
        report.request.main_period.period_start
        == business.resolved.time_range.start
        == date(2026, 6, 1)
    )
    assert (
        report.request.main_period.period_end_exclusive
        == business.resolved.time_range.end + timedelta(days=1)
    )


def test_business_with_unavailable_timezone_fails_closed_before_execution(monkeypatch):
    from zoneinfo import ZoneInfoNotFoundError

    def missing_timezone(_name):
        raise ZoneInfoNotFoundError

    monkeypatch.setattr(
        "app.application.query_routing.goal_routing_service.ZoneInfo", missing_timezone
    )
    query = "查询去年7月份销售额"
    routing = _routing(_candidate(query))
    routing._relative_time_enabled = True
    result = routing.route(
        packet=_packet(query), envelope=_envelope(query, timezone_name="America/New_York")
    )
    assert result.status == "reject"
    assert result.reason_codes == ("TIMEZONE_DATA_UNAVAILABLE",)
    assert not result.goals and result.grant is None


@pytest.mark.parametrize("value", [None, "0"])
def test_request_outside_data_cutoff_keeps_scope_and_missing_is_not_zero(monkeypatch, value):
    from datetime import date
    from decimal import Decimal
    from app.application.execution.governed_analytics_execution_v2 import (
        compile_governed_lf_analytics_execution_v2,
    )
    from app.application.execution.governed_analytics_tool_v2 import _map_rows_to_payload
    from app.tests.test_governed_analytics_execution_v2 import _fixture, _ref

    query_id = "sales_amount_total_by_month"
    catalog, closure, grant, directive, runtime, rows, fields, policies = _fixture(
        monkeypatch, query_id
    )
    query = "查询上月销售额"
    routing = _routing(_candidate(query))
    routing._relative_time_enabled = True
    routing._source_reference_date = closure.data_profile.data_as_of.date()
    result = routing.route(packet=_packet(query), envelope=_envelope(query))
    start = result.resolved.time_range.start
    assert start == date(2026, 6, 1) and start > closure.data_profile.data_as_of.date()
    execution_input, _ = compile_governed_lf_analytics_execution_v2(
        execution_input_id="input:request-clock",
        catalog=catalog,
        query_id=query_id,
        closure=closure,
        grant=grant,
        directive=directive,
        runtime_lineage=runtime,
        query_envelope_ref=_ref(grant.request_id, "query-envelope.v1", "c"),
        route_plan_ref=_ref("route:request-clock", "route-plan.v1", "d"),
        row_policy_refs=rows,
        field_policy_refs=fields,
        resolved_policies=policies,
        period_start=start,
        period_end_exclusive=date(2026, 7, 1),
    )
    assert execution_input.query_spec.period_start == start
    assert execution_input.data_profile.data_as_of == closure.data_profile.data_as_of
    actual = None if value is None else Decimal(value)
    payload = _map_rows_to_payload(
        execution_input,
        rows=((start, actual),),
        data_view_id="view:request-clock",
        source_provenance_hash="f" * 64,
    )
    observation = payload.observations[0]
    assert observation.period_start == start
    assert observation.value_decimal == actual
    assert observation.null_state == ("missing" if value is None else "present")
    assert "PARTIAL_PERIOD_DATA_AS_OF" in observation.limitation_codes
