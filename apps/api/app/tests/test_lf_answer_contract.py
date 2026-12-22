"""Independent LF contract checks, no held-out dialogues or online providers."""

from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.application.delivery.goal_composite_delivery_projection import (
    GoalCompositeDeliveryProjectionV1,
)
from app.application.evidence import goal_business_evidence
from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch
from app.domain.analytics.time_model import complete_time_expression, resolve_time_expression
from app.tests.test_analysis_proposal import Talk, deliver, provider  # noqa: F401
from app.tests.test_multi_goal_route_plan_v6 import proposal, route
from app.tests.test_semantic_task_context import decision


@pytest.mark.parametrize("year,first,size", [(2032, 1, 4), (2028, 5, 3), (2035, 9, 4)])
def test_month_set_never_changes_membership(year, first, size):
    months = list(range(first, first + size))
    for sep in ("、", "月、"):
        period = calendar(f"{year}年" + sep.join(map(str, months)) + "月").time_range
        assert period and period.start == date(year, first, 1)
        assert period.end.month == months[-1] and period.end.year == year
    for bad in (months[::2], months + [months[-1]], months + [13]):
        query = f"{year}年" + "、".join(map(str, bad)) + "月"
        assert calendar(query).time_range is None


@pytest.mark.parametrize("phrase", ["开具了几张凭证", "发了多少票", "总笔数"])
def test_count_is_not_a_document_type(phrase):
    query = "2031年3月" + phrase
    task = proposal(query, "business.descriptive_analysis", output="summary")
    task["requirements"][0]["constraints"] = [
        dict(
            kind="metric",
            value_candidate="sales_order_count",
            span=dict(start=query.index(phrase), end=len(query)),
        )
    ]
    route(query, task=task, clarification=True, expect_clarify=True)


@pytest.mark.parametrize(
    "value,amount",
    [
        ("人民币12.8万元", "128000"),
        ("六十四万元", "640000"),
        ("两千三百元", "2300"),
        ("人民币三十二万六千元", "326000"),
        ("十万零四十元", "100040"),
        ("两亿三千零四万零九元", "230040009"),
        ("一亿零三万六千元", "100036000"),
    ],
)
def test_exact_decimal_has_one_source(value, amount):
    from app.domain.query_routing.analysis_binding import AnalysisAnswerV1

    answer = AnalysisAnswerV1(
        operation="threshold", presentation="brief", operator="ge", threshold=value
    )
    assert answer.limit("应收款达到" + value, "sales_amount_total") == Decimal(amount)
    with pytest.raises(ValueError):
        answer.limit("应收款达到" + value + "或九元", "sales_amount_total")


def test_compact_relative_range_is_not_a_day():
    period = calendar("去年2至4月").time_range
    assert (period.start, period.end) == (date(2030, 2, 1), date(2030, 4, 30))


@pytest.mark.parametrize(
    "text",
    [
        "前年淡季",
        "二九年年终那个月",
        "2031年4、5、7月",
        "2031年1、2、3月共四个月",
        "2030年4、5月排除4月",
        "2030年5、6月以及上年同期",
        "2031年7、8、9月到11月",
    ],
)
def test_unresolved_period_must_not_fall_back_to_year_or_month(text):
    assert calendar(text).time_range is None


@pytest.mark.parametrize(
    "period,months",
    [
        ("2027年下半年，按6个月汇总", (7, 12)),
        ("去年上半年，共六个月", (1, 6)),
        ("2028年前四个月", (1, 4)),
        ("2030年按月列出", (1, 12)),
    ],
)
def test_year_veto_only_applies_to_an_unresolved_fallback(period, months):
    scoped = calendar(period).time_range
    assert scoped and (scoped.start.month, scoped.end.month) == months


def test_explicit_year_with_two_operands_preserves_subtraction_order():
    signed = calendar("2028年，三月减去二月")
    assert signed.time_range.start == date(2028, 3, 1)
    assert signed.comparison_time_range.end == date(2028, 2, 29)
    assert not calendar("三月减二月").time_range


def test_quarter_metric_correction_then_year_clears_its_dependents():
    correction = "更正为实际应付金额"
    _, handoff = route(
        "第一季度销售额",
        correction,
        "2027年",
        clarification=True,
        decisions=[
            decision(
                "correct",
                slot_type="metric",
                metric_id_candidate="sales_actual_payable_total",
                value_span={"start": 3, "end": len(correction)},
            ),
            decision(value_span={"start": 0, "end": 5}),
        ],
    )
    binding = handoff.route.goals[0].analysis_binding
    assert binding.metric_id == "sales_actual_payable_total"
    assert binding.primary_period.bounds == (date(2027, 1, 1), date(2027, 4, 1))


@pytest.mark.parametrize(
    "text",
    [
        "两千三元",
        "五百零六十元",
        "十二百元",
        "人民币3单",
        "三点五万元",
        "一万三元",
        "一万零三千元",
        "一亿三万元",
        "三万万元",
        "一万两亿元",
        "二万零元",
        "负五万六千元",
        "一万三千元/笔",
    ],
)
def test_threshold_never_guesses_missing_places_or_units(text):
    from app.domain.query_routing.analysis_binding import AnalysisAnswerV1

    answer = AnalysisAnswerV1(
        operation="threshold", presentation="brief", operator="gt", threshold=text
    )
    with pytest.raises(ValueError):
        answer.limit(text, "sales_amount_total")


@pytest.mark.parametrize(
    "query,threshold,operator",
    [
        ("订单数超过两万六千单或低于一千单", "两万六千单", "gt"),
        ("订单数超过两万六千单，还差一单吗", "两万六千单", "gt"),
        ("订单数至少两万六千单", "两万六千单", "gt"),
        ("订单数低于两万六千单", "两万六千单", "ge"),
        ("订单数超过68单", "68单", "ge"),
    ],
)
def test_threshold_keeps_all_source_quantities_and_operators(query, threshold, operator):
    from app.domain.query_routing.analysis_binding import AnalysisAnswerV1

    answer = AnalysisAnswerV1(
        operation="threshold",
        presentation="brief",
        operator=operator,
        threshold=threshold,
    )
    with pytest.raises(ValueError):
        answer.limit(query, "sales_order_count")


def test_reporting_unit_preserves_exact_verified_number(monkeypatch, provider):
    result = project(
        monkeypatch,
        provider,
        SCOPE + "用万元表示",
        dict(operation="total", presentation="brief"),
        ROWS,
    )
    assert "0.00095万元" in result.text
    assert "【" in result.text


@pytest.mark.parametrize("metric", ["实际应付金额", "销售订单数", "销售总额"])
def test_period_roles_are_independent_of_metric_position(metric):
    query = f"2025年三月的{metric}相比2024年十二月有何差别"
    _, h = route(query, clarification=True, review_operation="period_change")
    b = h.route.goals[0].analysis_binding
    assert b.primary_period.start == date(2025, 3, 1)
    assert b.comparison_period.start == date(2024, 12, 1)


@pytest.mark.parametrize("base", ["前一个月", "再前一自然月"])
def test_relative_baseline_is_anchored_to_the_primary(base):
    resolved = calendar(f"2030年1月相比{base}的变化")
    assert resolved.time_range.start == date(2030, 1, 1)
    assert resolved.comparison_time_range.start == date(2029, 12, 1)


def test_supplement_can_have_framing_around_verified_year():
    reply = "年份按2024年来看"
    start = reply.index("2")
    _, h = route(
        "六月实际应付金额",
        reply,
        clarification=True,
        decisions=[decision(value_span=dict(start=start, end=start + 5))],
    )
    assert h.route.goals[0].analysis_binding.primary_period.start == date(2024, 6, 1)


@pytest.mark.parametrize("reply", ["不是2024年", "2024年或2025年", "2024年11月", "2024年一季度"])
def test_year_span_must_not_hide_another_period_or_negation(reply):
    assert complete_time_expression("三月", reply, year_text="2024年") == reply


@pytest.mark.parametrize(
    "reply,span",
    [
        ("二九年的预算，按2029年的算", "029年的"),
        ("那份是2029年的账", "是2029"),
        ("年份填二〇二九年", "二〇二九年"),
    ],
)
def test_pending_year_uses_consistent_calendar_evidence(reply, span):
    start = reply.index(span)
    dialog = Talk("第三季度销售额", review=False)
    dialog.router._relative_time_enabled = True
    result = dialog.send(reply, "supplement", value_span=dict(start=start, end=start + len(span)))
    h = result.multi_goal_handoff
    assert h.route.goals[0].analysis_binding.primary_period.bounds == (
        date(2029, 7, 1),
        date(2029, 10, 1),
    )


@pytest.mark.parametrize(
    "reply,span",
    [
        ("二八年还是2029年", "2029年"),
        ("去年或者2029年", "2029年"),
        ("不看2029年", "029年"),
        ("2029年只查八月", "2029年"),
        ("预算是2029年的", "预算"),
        ("2029年降到50单", "2029年"),
    ],
)
def test_year_recovery_cannot_discard_other_conditions(reply, span):
    assert (
        complete_time_expression("第三季度", reply, year_text=span, reference_date=date(2026, 5, 1))
        == reply
    )


@pytest.mark.parametrize(
    "relation", ["同比环比", "不要环比", "比前一个月再同比", "比前一个月再比前一个月"]
)
def test_ambiguous_relative_baseline_is_not_executable(relation):
    assert calendar("2025年7月" + relation).comparison_time_range is None


def test_redundant_target_is_verified_against_both_value_and_source():
    from app.domain.query_routing.analysis_binding import AnalysisAnswerV1

    answer = AnalysisAnswerV1(
        operation="threshold", presentation="brief", operator="ge", threshold="42万元"
    )
    text = "销售额达到42万元了吗"
    assert answer.repeats_limit("至少42万元", text, 3, 7)
    assert not answer.repeats_limit("至少142万元", text, 3, 7)
    assert not answer.repeats_limit("至少42万元", text, 0, 3)
    assert not answer.repeats_limit("42万元或43万元", text, 3, 7)


def test_verbatim_catalog_metric_is_canonicalized_before_signing():
    query = "统计2025年7月的销售订单数"
    task = proposal(query, "business.descriptive_analysis", output="summary")
    task["requirements"][0]["constraints"] = [
        dict(
            kind="metric",
            value_candidate="销售订单数",
            span=dict(start=query.index("销售"), end=len(query)),
        )
    ]
    _, handoff = route(query, task=task, clarification=True)
    assert handoff.route.goals[0].analysis_binding.metric_id == "sales_order_count"


@pytest.mark.parametrize("unit_in_span", [True, False])
def test_numeric_target_does_not_also_require_a_comparison_month(unit_in_span):
    q = "2025年3月销售订单数低于817笔吗"
    task = proposal(q, "business.descriptive_analysis", output="summary")
    req = task["requirements"][0]
    req["analysis_answer"] = dict(
        operation="threshold", presentation="brief", operator="lt", threshold="817笔"
    )
    req["constraints"] = [
        dict(
            kind="comparison_basis",
            value_candidate="低于817笔",
            span=dict(start=q.index("低"), end=q.index("笔") + int(unit_in_span)),
        )
    ]
    _, h = route(q, task=task, clarification=True)
    assert h.route.goals[0].analysis_binding.comparison_period is None


@pytest.mark.parametrize("baseline", [-8, 0, 8])
def test_signed_difference_and_rate_require_a_positive_base(monkeypatch, provider, baseline):
    def rows(start):
        month = str(start)[:7]
        return [(month, Decimal(baseline if month == "2025-02" else 4))]

    result = project(
        monkeypatch,
        provider,
        "2025年4月比2025年2月实际应付金额变化多少",
        None,
        rows,
        review_operation="period_change",
    )
    assert f"{4 - baseline} CNY" in result.text
    if baseline > 0:
        assert "-50.00%" in result.text
    else:
        assert "%" not in result.text and "基期" in result.text and "不计算变化率" in result.text


def calendar(text):
    return resolve_time_expression(
        text,
        reference_date=date(2031, 1, 9),
        compact_same_year_ranges=True,
        relative_periods=True,
        require_contiguous_months=True,
    )


def test_calendar_keeps_month_precision_across_year_rollover():
    assert calendar("上一个自然月").time_range == calendar("上月").time_range
    assert calendar("上一个自然月").time_range.start == date(2030, 12, 1)
    assert calendar("八月").time_range is None


@pytest.mark.parametrize(
    ("text", "primary", "base"),
    [
        ("上月环比", date(2030, 12, 1), date(2030, 11, 1)),
        ("上个月同比", date(2030, 12, 1), date(2029, 12, 1)),
        ("2030年2月与上年同期相比", date(2030, 2, 1), date(2029, 2, 1)),
        ("2030年7月比2031年3月", date(2030, 7, 1), date(2031, 3, 1)),
    ],
)
def test_monthly_roles(text, primary, base):
    resolved = calendar(text)
    assert resolved.time_range.start == primary
    assert resolved.comparison_time_range.start == base


def test_proposal_metric_and_month_are_corrected_together():
    dialog = Talk()
    query = "改成9月到10月的实际应付金额"
    start = query.index("实际")
    result = dialog.send(
        query,
        "correct",
        slot_type="metric",
        metric_id_candidate="sales_actual_payable_total",
        value_span={"start": start, "end": len(query)},
    )
    binding = result.multi_goal_handoff.route.goals[0].analysis_binding
    assert binding.metric_id == "sales_actual_payable_total"
    assert binding.primary_period.bounds == (date(2026, 9, 1), date(2026, 11, 1))
    assert binding.origin == "explicit"


def test_proposal_combined_correction_uses_current_request_year():
    dialog = Talk()
    dialog.router._relative_time_enabled = True
    query = "改查去年四月和五月的销售订单数"
    result = dialog.send(
        query,
        "correct",
        slot_type="metric",
        metric_id_candidate="sales_order_count",
        value_span={"start": query.index("销售"), "end": len(query)},
        presentation="monthly_only",
    )
    binding = result.multi_goal_handoff.route.goals[0].analysis_binding
    assert binding.metric_id == "sales_order_count"
    assert binding.primary_period.bounds == (date(2025, 4, 1), date(2025, 6, 1))
    assert result.multi_goal_handoff.route.goals[0].analysis_answer.presentation == "monthly_only"


def test_withdraw_comparison_keeps_only_pinned_primary(provider):
    from app.tests.test_multi_goal_route_plan_v6 import compile_route, execute

    query = "2025年四月销售额相比原先差多少"
    service, handoff = route(
        query,
        "撤销对比，仅报四月的数",
        clarification=True,
        task=proposal(query, "business.comparison", output="comparison"),
        decisions=[decision("drop_comparison", target_ordinal=1)],
    )
    goal = handoff.route.goals[0]
    assert not goal.analysis_binding.comparison_period
    assert goal.analysis_binding.primary_period.bounds == (date(2025, 4, 1), date(2025, 5, 1))
    execute(compile_route(service, handoff), handoff, provider)


@pytest.mark.parametrize(
    "reply",
    [
        "改查三月",
        "换成实际应付金额",
        "查2028年四月到六月",
        "改成下个月",
        "还要核对有没有超过一千元",
        "销售额和实际应付金额",
    ],
)
def test_withdraw_cannot_overwrite_primary(reply):
    from app.tests.test_analysis_proposal import no_query

    dialog = Talk("2028年四月销售额对比原先差多少", review=False)
    assert dialog.first.clarification
    no_query(dialog.send(reply, "drop_comparison"))


def _completed_analysis(
    query,
    operation,
    *,
    enabled=True,
    denied=False,
    previous=True,
    threshold=None,
    context_plan=None,
    initial="2025年12月销售额，简要说",
):
    from app.domain.context.tool import ConversationContextTool
    from app.domain.query_routing.analysis_binding import AnalysisAnchorV1
    from app.schemas.chat import ChatTurn

    task = proposal(initial, "business.descriptive_analysis", output="summary")
    task["requirements"][0]["analysis_answer"] = dict(operation="total", presentation="brief")
    if threshold:
        initial = "2025年12月销售额是否超过500元"
        task = proposal(initial, "business.descriptive_analysis", output="summary")
        task["requirements"][0]["analysis_answer"] = dict(
            operation="threshold", presentation="brief", operator="gt", threshold="500元"
        )
    _, last = route(initial, task=task, clarification=True)
    anchor = AnalysisAnchorV1.capture(last.envelope, last, "ready")
    assert anchor and not AnalysisAnchorV1.capture(last.envelope, last, "partial")
    comparison = operation == "prior_year_comparison"
    followup = proposal(
        query,
        "business.comparison" if comparison else "business.descriptive_analysis",
        output="comparison" if comparison else "summary",
    )
    followup["requirements"][0]["analysis_followup"] = operation
    if threshold:
        followup["requirements"][0]["analysis_answer"] = threshold
    if operation == "previous_month":
        followup["requirements"][0]["analysis_answer"] = dict(
            operation="total", presentation="standard"
        )
    dialog = Talk(initial, review=False, extra=(followup,))
    if comparison:
        dialog.model.sales_review["operation"] = "period_change"
    dialog.router._relative_time_enabled = True
    dialog.router._analysis_clarification_enabled = enabled
    if denied:
        dialog.guard.side_effect = PermissionError
    env = last.envelope
    rid = "next-analysis"
    env = env.model_copy(
        update={
            "request_context": env.request_context.model_copy(
                update={"request_id": rid, "trace_id": rid}
            ),
            "query_input": env.query_input.model_copy(update={"raw_query": query}),
        }
    )
    packet = ConversationContextTool().build_packet(
        envelope=dialog.packet.envelope.model_copy(update={"request_id": rid, "raw_query": query}),
        query_plan=context_plan,
        full_history=[
            ChatTurn(role="user", content=initial),
            ChatTurn(role="assistant", content="该期间销售额为25元。"),
        ],
    )
    if previous:
        from app.application.conversation.server_memory_service import AnalysisTurn

        packet = AnalysisTurn(previous=anchor).attach(packet)
    return dialog, dialog.service.plan(packet=packet, envelope=env), anchor, env


def test_missing_threshold_supplement_keeps_authorized_period(provider):
    query = "2024年3月销售额完成目标了吗"
    task = proposal(query, "business.descriptive_analysis", output="summary")
    task["requirements"][0]["analysis_answer"] = dict(operation="threshold", presentation="brief")
    route(query, task=task, clarification=True, expect_clarify=True)
    answer = dict(operation="threshold", presentation="standard", operator="ge", threshold="620元")
    service, h = route(
        query,
        "至少620元",
        task=task,
        clarification=True,
        decisions=[decision(threshold_answer=answer)],
    )
    goal = h.route.goals[0]
    assert goal.standalone_query == query and goal.analysis_answer.operator == "ge"
    assert goal.analysis_binding.primary_period.start == date(2024, 3, 1)
    result = deliver(SimpleNamespace(service=service), h, [("2024-03", Decimal("620"))], provider)
    assert "达到" in result.text and "620" in result.text


def test_threshold_change_uses_fresh_literal_and_reauthorizes(provider):
    answer = dict(operation="threshold", presentation="brief", operator="gt", threshold="700元")
    dialog, result, anchor, _ = _completed_analysis(
        "同一期间重新算，要求高于700元",
        "replace_threshold",
        threshold=answer,
    )
    h = result.multi_goal_handoff
    assert h and h.route.disposition == "proceed", result.reason_codes
    assert h.route.goals[0].analysis_binding.primary_period == anchor.primary_period
    assert dialog.guard.called and "500元" not in anchor.model_dump_json()
    record = deliver(dialog, h, [("2025-12", Decimal("700"))], provider)
    assert "未超过" in record.text and "700" in record.text


def test_threshold_with_explicit_reference_reaches_semantics_before_clarifying():
    from app.domain.context.agent import ConversationQueryAgent

    answer = dict(operation="threshold", presentation="brief", operator="lt", threshold="250元")
    query = "改为低于250元，刚才那个月的金额再算一次"
    _, result, anchor, _ = _completed_analysis(
        query,
        "replace_threshold",
        threshold=answer,
        context_plan=ConversationQueryAgent._clarify(
            query, rule_hit="llm_fallback_context_dependent"
        ),
    )
    h = result.multi_goal_handoff
    assert h and h.route.disposition == "proceed", result.reason_codes
    assert h.route.goals[0].analysis_binding.primary_period == anchor.primary_period


@pytest.mark.parametrize(
    "rule, tags",
    [
        ("ambiguous_pronoun", []),
        ("llm_fallback_context_dependent", ["llm_called", "llm_failed"]),
        ("output_reference_unavailable", []),
    ],
)
def test_threshold_reference_cannot_bypass_a_real_clarification(rule, tags):
    from app.domain.context.agent import ConversationQueryAgent
    from app.tests.test_analysis_proposal import no_query

    answer = dict(operation="threshold", presentation="brief", operator="lt", threshold="250元")
    query = "刚才的数现在要低于250元"
    _, result, _, _ = _completed_analysis(
        query,
        "replace_threshold",
        threshold=answer,
        context_plan=ConversationQueryAgent._clarify(query, rule_hit=rule, reason_tags=tags),
    )
    no_query(result)


@pytest.mark.parametrize(
    "reply",
    [
        "超过620元",
        "至少620单",
        "至少720元",
        "至少620元并比较2026年",
        "620元",
        "至少620元或低于620元",
        "只统计下个月至少620元",
        "实际应付金额至少620元",
    ],
)
def test_incomplete_or_conflicting_threshold_keeps_pending(reply):
    query = "2025年6月销售额是否达标"
    task = proposal(query, "business.descriptive_analysis", output="summary")
    task["requirements"][0]["analysis_answer"] = dict(operation="threshold", presentation="brief")
    answer = dict(operation="threshold", presentation="brief", operator="ge", threshold="620元")
    route(
        query,
        reply,
        task=task,
        clarification=True,
        decisions=[decision(threshold_answer=answer)],
        expect_clarify=True,
    )


@pytest.mark.parametrize(
    ("text", "extra"),
    [
        ("同一范围改为至少700元", {}),
        ("换成5月，超过700元吗", {}),
        ("重新算是否超过700元", {"denied": True}),
        ("重新算是否超过700元", {"previous": False}),
        ("重新算是否超过700元", {"enabled": False}),
    ],
)
def test_changed_threshold_never_assumes_a_source_or_authority(text, extra):
    from app.tests.test_analysis_proposal import no_query

    answer = dict(operation="threshold", presentation="brief", operator="gt", threshold="700元")
    _, result, _, _ = _completed_analysis(text, "replace_threshold", threshold=answer, **extra)
    no_query(result)


@pytest.mark.parametrize(("position", "expected"), [("middle", 4), ("first", 2), ("last", 6)])
def test_year_and_contiguous_subset_preserve_original_query(position, expected):
    query = "二月到七月销售额多少"
    reply = "2029年，只要" + {"first": "前", "middle": "中间", "last": "后"}[position] + "两个月"
    _, h = route(
        query,
        reply,
        clarification=True,
        decisions=[
            decision(value_span=dict(start=0, end=5), month_subset=dict(position=position, count=2))
        ],
    )
    assert h.route.goals[0].analysis_binding.primary_period.bounds == (
        date(2029, expected, 1),
        date(2029, expected + 2, 1),
    )


@pytest.mark.parametrize(
    ("months", "reply"),
    [
        ("三月到九月", "2025年中间两个月"),
        ("三月和九月", "2025年中间两个月"),
        ("二月到七月", "2025年中间三个月"),
        ("二月到七月", "2025年或2026年中间两个月"),
        ("二月到七月", "2025年中间两个月以及十二月"),
        ("二月到七月", "2025年"),
        ("二月到七月", "2025年改成实际应付金额的中间两个月"),
        ("二月到七月", "2025年只要后两个月"),
        ("二月到七月", "2025年中间两个月再环比"),
    ],
)
def test_ambiguous_subset_never_silently_becomes_a_year(months, reply):
    route(
        months + "销售额多少",
        reply,
        clarification=True,
        expect_clarify=True,
        decisions=[
            decision(value_span=dict(start=0, end=5), month_subset=dict(position="middle", count=2))
        ],
    )


def test_subrange_with_both_removed_and_retained_counts():
    _, h = route(
        "3月至9月的实际应付金额",
        "2024年，去掉首尾共两个月，保留中间五个月",
        clarification=True,
        decisions=[
            decision(value_span=dict(start=0, end=5), month_subset=dict(position="middle", count=5))
        ],
    )
    assert h.route.goals[0].analysis_binding.primary_period.bounds == (
        date(2024, 4, 1),
        date(2024, 9, 1),
    )


@pytest.mark.parametrize(
    "query,operation,start",
    [
        ("接着看下一个月", "next_month", date(2026, 1, 1)),
        ("再往前一个月呢", "previous_month", date(2025, 11, 1)),
        ("月份纠正为七月份", "replace_month", date(2025, 7, 1)),
        ("同一口径再做同比", "prior_year_comparison", date(2025, 12, 1)),
    ],
)
def test_completed_followup_reauthorizes_and_executes(query, operation, start, provider):
    from app.tests.test_multi_goal_route_plan_v6 import compile_route, execute

    dialog, result, _, env = _completed_analysis(query, operation)
    handoff = result.multi_goal_handoff
    assert handoff and handoff.route.disposition == "proceed", (
        result.reason_codes,
        result.clarification,
    )
    goal = handoff.route.goals[0]
    assert goal.analysis_binding.primary_period.start == start
    assert goal.analysis_binding.metric_id == "sales_amount_total"
    assert dialog.guard.call_args.args == (env, ("sales_amount_total",))
    if operation == "prior_year_comparison":
        assert goal.analysis_binding.comparison_period.start == date(2024, 12, 1)
    else:
        assert not goal.analysis_binding.comparison_period
        assert goal.analysis_answer.presentation == "brief"
    execute(compile_route(dialog.service, handoff), handoff, provider)


@pytest.mark.parametrize(
    "text,extra",
    [
        ("对照前一个月", {}),
        ("下个月和十月", {}),
        ("不要查下月", {}),
        ("下月改成实际应付金额", {}),
        ("下月", {"enabled": False}),
        ("下月超过三万元了吗", {}),
        ("下月销售额和实际应付金额", {}),
        ("下月", {"previous": False}),
        ("下月", {"denied": True}),
    ],
)
def test_completed_followup_must_not_guess_or_reuse_authority(text, extra):
    from app.tests.test_analysis_proposal import no_query

    _, result, _, _ = _completed_analysis(text, "next_month", **extra)
    no_query(result)


@pytest.mark.parametrize(
    "initial,reply,operation,bounds",
    [
        (
            "2023年7月销售额",
            "更正为2021年二月份",
            "replace_year_month",
            (date(2021, 2, 1), date(2021, 3, 1)),
        ),
        (
            "2024年第一季度销售额",
            "上一季度呢",
            "previous_quarter",
            (date(2023, 10, 1), date(2024, 1, 1)),
        ),
        (
            "2023年第四季度销售额",
            "那下一个季度呢",
            "next_quarter",
            (date(2024, 1, 1), date(2024, 4, 1)),
        ),
    ],
)
def test_completed_calendar_edits_recheck_access_and_bind_whole_period(
    initial, reply, operation, bounds
):
    from app.tests.test_analysis_proposal import no_query

    dialog, result, _, env = _completed_analysis(reply, operation, initial=initial)
    h = result.multi_goal_handoff
    assert h and h.route.disposition == "proceed", result.reason_codes
    goal = h.route.goals[0]
    assert goal.analysis_binding.primary_period.bounds == bounds
    assert goal.analysis_binding.metric_id == "sales_amount_total"
    assert goal.analysis_binding.comparison_period is None
    assert dialog.guard.call_args.args == (env, ("sales_amount_total",))
    for opts in ({"enabled": False}, {"previous": False}, {"denied": True}):
        no_query(_completed_analysis(reply, operation, initial=initial, **opts)[1])


def project(monkeypatch, provider, query, answer, rows, *, review_operation="single_period"):
    task = proposal(query, "business.descriptive_analysis", output="summary")
    task["requirements"][0]["analysis_answer"] = answer
    service, h = route(query, task=task, clarification=True, review_operation=review_operation)
    capture = Mock(wraps=goal_business_evidence.build_goal_business_evidence)
    monkeypatch.setattr(goal_business_evidence, "build_goal_business_evidence", capture)
    business = deliver(SimpleNamespace(service=service), h, rows, provider)
    _, compilation, batch, _ = capture.call_args.args
    now = h.grant.issued_at + timedelta(seconds=5)
    status = build_goal_evidence_status_batch(h.route, compilation, batch, h.grant, assessed_at=now)
    return GoalCompositeDeliveryProjectionV1.build(
        route_plan=h.route,
        grant=h.grant,
        status=status,
        business=business,
        projected_at=now,
    )


ROWS = [("2024-12", Decimal("0")), ("2025-01", Decimal("9.50"))]
SCOPE = "2024年12月至2025年1月实际应付金额"


def test_complete_average_and_partial_month(monkeypatch, provider):
    query = SCOPE + "每个月平均下来多少"
    answer = dict(operation="monthly_mean", presentation="brief")
    good = project(monkeypatch, provider, query, answer, ROWS)
    assert "4.75" in good.text and "月均" in good.text and "【" in good.text
    assert "|" not in good.text and "汇总" not in good.text
    limited = project(monkeypatch, provider, query, answer, ROWS[1:])
    assert "2024-12" in limited.text and "缺" in limited.text and limited.outcome != "ready"
    assert "4.75" not in limited.text


@pytest.mark.parametrize(
    ("operator", "label", "expected"), [("ge", "达到", "已达到"), ("gt", "超过", "未超过")]
)
def test_exact_threshold(monkeypatch, provider, operator, label, expected):
    answer = dict(
        operation="threshold", presentation="brief", operator=operator, threshold="9.50元"
    )
    out = project(monkeypatch, provider, SCOPE + "是否" + label + "9.50元", answer, ROWS)
    assert expected in out.text and "【" in out.text and "|" not in out.text


@pytest.mark.parametrize("threshold", ["十万一千元", "101000元"])
def test_compound_threshold_matches_decimal_boundary(monkeypatch, provider, threshold):
    rows = [("2024-12", Decimal("30952.69")), ("2025-01", Decimal("70047.31"))]
    answer = dict(operation="threshold", presentation="brief", operator="ge", threshold=threshold)
    out = project(monkeypatch, provider, SCOPE + "是否不少于" + threshold, answer, rows)
    assert out.outcome == "ready" and "已达到" in out.text and "【" in out.text


def test_only_months(monkeypatch, provider):
    out = project(
        monkeypatch,
        provider,
        SCOPE + "分月列账",
        dict(operation="total", presentation="monthly_only"),
        ROWS,
    )
    assert "汇总" not in out.text and "|" in out.text and "9.5" in out.text


def test_baseline_reply_uses_original_month():
    query = "比较2024年4月实际应付金额"
    task = proposal(query, "business.comparison", output="comparison")
    _, h = route(query, "与上年同期比", task=task, clarification=True)
    binding = h.route.goals[0].analysis_binding
    assert binding.primary_period.start == date(2024, 4, 1)
    assert binding.comparison_period.start == date(2023, 4, 1)


@pytest.mark.parametrize(
    "query",
    [
        "2024年5月同比环比",
        "2024年5月和2024年7月同比",
        "2024年5月不要同比",
        "2024年5月比2024年6月再比2024年7月",
        "2024年6月和9月",
    ],
)
def test_ambiguous_period_never_has_two_operands(query):
    assert calendar(query).comparison_time_range is None


def test_year_is_clarified_and_answer_preserved(provider):
    query = "七月销售额简单说下"
    task = proposal(query, "business.descriptive_analysis", output="summary")
    task["requirements"][0]["analysis_answer"] = dict(operation="total", presentation="brief")
    service, h = route(query, "2025年", task=task, clarification=True)
    assert h.route.goals[0].analysis_binding.primary_period.start == date(2025, 7, 1)
    result = deliver(SimpleNamespace(service=service), h, [("2025-07", Decimal("603"))], provider)
    assert "603" in result.text and "【" in result.text and "|" not in result.text


@pytest.mark.parametrize(
    ("value", "query"),
    [
        ("900元", "核对9000元"),
        ("45笔", "高于45笔"),
        ("28元", "高于28元或35元"),
        ("350元", "高于-350元"),
        ("22元", "高于22元/笔"),
    ],
)
def test_threshold_requires_an_exact_unambiguous_original_unit(value, query):
    from app.domain.query_routing.analysis_binding import AnalysisAnswerV1

    answer = AnalysisAnswerV1(
        operation="threshold", presentation="brief", operator="gt", threshold=value
    )
    with pytest.raises(ValueError):
        answer.limit(query, "sales_amount_total")


def test_disabled_prompt_has_no_answer_contract():
    from app.domain.query_routing.semantic_task_context import reply_prompt, task_prompt

    args = ("业务数据", "[]", ("business.descriptive_analysis",))
    assert "analysis_scope" not in task_prompt(*args)
    assert "analysis_scope" in task_prompt(*args, analysis_clarification_enabled=True)
    for context in ("attachment_context", "knowledge_context"):
        assert "analysis_scope" not in task_prompt(
            *args, analysis_clarification_enabled=True, **{context: True}
        )
    assert "analysis_scope" not in reply_prompt("补充", args[2], ("time_scope",), 1)
    assert "analysis_scope" in reply_prompt("补充", args[2], ("analysis_clarification",), 1)
    assert "analysis_answer" not in task_prompt(*args)
    assert "analysis_answer" in task_prompt(*args, analysis_clarification_enabled=True)
    assert "analysis_followup" not in task_prompt(*args, analysis_clarification_enabled=True)
    assert "analysis_followup" not in task_prompt(*args, analysis_followup_available=True)
    assert "analysis_followup" in task_prompt(
        *args, analysis_clarification_enabled=True, analysis_followup_available=True
    )


def test_repair_identifies_incompatible_answer_instead_of_silently_dropping_it():
    from app.domain.context.rewriter import LlmSemanticUnderstander
    from app.tests.test_semantic_task_context import Generator

    query = "2025年六月销售额同比变化"
    goal = "business.comparison"
    invalid = proposal(query, goal, output="comparison")
    invalid["requirements"][0]["analysis_answer"] = dict(operation="total", presentation="standard")
    model = Generator([invalid, proposal(query, goal, output="comparison")])
    adapter = LlmSemanticUnderstander(
        model, contract_version="v2", analysis_clarification_enabled=True
    )
    adapter.generate(query, [], semantic_goals=(goal,))
    assert len(model.calls) == 2 and "LF_ANSWER_SCOPE_INVALID" in model.calls[1]
    assert "analysis_followup" not in model.calls[0]


def test_changed_metric_does_not_use_a_hidden_proposal():
    dialog = Talk()
    query = "改成9月到10月的实际应付金额"
    result = dialog.send(
        query,
        "correct",
        slot_type="metric",
        resume=dialog.resume(visible=False),
        metric_id_candidate="sales_actual_payable_total",
        value_span={"start": query.index("实际"), "end": len(query)},
    )
    assert result.clarification
    assert result.multi_goal_handoff.route.goals[0].analysis_binding is None


def test_structured_answer_survives_period_supplement(provider):
    query = "应付这一项，按月取平均"
    task = proposal(query, "business.descriptive_analysis", output="summary")
    req = task["requirements"][0]
    req["analysis_answer"] = dict(operation="monthly_mean", presentation="standard")
    req["constraints"] = [
        dict(
            kind="metric", value_candidate="sales_actual_payable_total", span={"start": 0, "end": 2}
        )
    ]
    svc, h = route(query, "2024年12月至2025年1月", task=task, clarification=True)
    projection = deliver(SimpleNamespace(service=svc), h, ROWS, provider)
    assert "4.75" in projection.text and "月均" in projection.text
    entry = projection.analysis.entries[0]
    altered = entry.model_dump(mode="json")
    altered["monthly_answer"]["mean"] = "0.00"
    with pytest.raises(ValueError, match="LF_ANSWER_MISMATCH"):
        type(entry).model_validate(altered)


def test_invalid_unit_or_truncated_period_prevents_result():
    from app.domain.agent_run.execution_result import AggregateMetric, AggregateMetricsPayload
    from app.domain.agent_run.goal_business_analysis import _monthly_answer
    from app.domain.query_routing.analysis_binding import AnalysisAnswerV1, AnalysisPeriodV1

    period = AnalysisPeriodV1(start=date(2024, 7, 1), end_exclusive=date(2024, 8, 1))
    request = AnalysisAnswerV1(operation="monthly_mean", presentation="brief")
    metric = "sales_amount_total"
    for unit, month, total in (
        ("count", "07", 16),
        ("UNCONFIRMED", "07", 16),
        ("CNY", "08", 16),
        ("CNY", "07", 15),
    ):
        payload = AggregateMetricsPayload(
            row_count=1,
            metrics=(
                AggregateMetric(metric_id=metric, unit=unit, value=total),
                AggregateMetric(metric_id=metric + "@2024-" + month, unit=unit, value=16),
            ),
        )
        with pytest.raises(ValueError):
            _monthly_answer(request, period, metric, "月均销售额", payload)


def test_threshold_cannot_supply_a_year():
    query = "销售额达到2025元没有"
    task = proposal(query, "business.descriptive_analysis", output="summary")
    task["requirements"][0]["analysis_answer"] = dict(
        operation="threshold",
        presentation="brief",
        operator="ge",
        threshold="2025元",
    )
    route(query, task=task, clarification=True, expect_clarify=True)


def test_old_binding_does_not_gain_an_answer_contract():
    _, h = route("2024年3月销售额")
    assert "analysis_answer" not in h.route.model_dump_json()


@pytest.mark.parametrize("text", ["2030年6月环比和同比", "2030年2月到3月与去年同期相比"])
def test_unresolved_comparison_does_not_widen_to_years(text):
    result = calendar(text)
    assert not result.time_range and not result.comparison_time_range


def test_pending_report_year_anchors_a_narrower_month():
    from app.tests.test_semantic_task_context import decision

    query = "2024年的经营指标"
    correction = "具体就六月"
    metric = "实际应付金额"
    _, h = route(
        query,
        correction,
        metric,
        decisions=[
            decision(
                "correct", slot_type="time_scope", value_span={"start": 3, "end": len(correction)}
            ),
            decision(
                metric_id_candidate="sales_actual_payable_total",
                value_span={"start": 0, "end": len(metric)},
            ),
        ],
        clarification=True,
    )
    assert h.route.goals[0].analysis_binding.primary_period.bounds == (
        date(2024, 6, 1),
        date(2024, 7, 1),
    )


def test_source_check_precedes_tool():
    from app.tests.test_semantic_task_context import runtime

    query = "2024年5月销售额是否高于340元"
    task = proposal(query, "business.descriptive_analysis", output="summary")
    task["requirements"][0]["analysis_answer"] = dict(
        operation="threshold", presentation="brief", operator="gt", threshold="34元"
    )
    service, _, _, _, envelope, packet = runtime(query, tasks=[task])
    router = service._goal_routing
    router._analysis_clarification_enabled = True
    router._understanding._understander._analysis_clarification_enabled = True
    guard = Mock()
    router.attach_data_query_rule_guard(
        guard, enable_single_lf_projection=True, goal_analytics_available=True
    )
    service._multi_goal_execution_enabled = True
    result = service.plan(packet=packet, envelope=envelope)
    assert result.multi_goal_handoff is None
    assert "LF_THRESHOLD_INVALID" in result.reason_codes
    guard.assert_not_called()


def test_metric_replacement_outside_visible_period_does_not_execute():
    dialog = Talk()
    query = "改成二月的实际应付金额"
    result = dialog.send(
        query,
        "correct",
        slot_type="metric",
        metric_id_candidate="sales_actual_payable_total",
        value_span={"start": query.index("实际"), "end": len(query)},
    )
    assert result.clarification
    assert result.multi_goal_handoff.route.goals[0].analysis_binding is None


_FULL_SCOPE = {"execution": "requested", "period": "intact", "population": "whole"}


def _blocked_before_sales_execution(query, task, *, enabled=True):
    from app.tests.test_analysis_proposal import no_query
    from app.tests.test_semantic_task_context import runtime

    # A second generation would silently replace the restricted request by a plain total.
    replacement = proposal(query, "business.descriptive_analysis", output="summary")
    service, model, _, _, envelope, packet = runtime(query, tasks=[task, replacement])
    routing = service._goal_routing
    routing._analysis_clarification_enabled = enabled
    routing._understanding._understander._analysis_clarification_enabled = enabled
    routing.attach_data_query_rule_guard(
        Mock(), enable_single_lf_projection=True, goal_analytics_available=True
    )
    service._multi_goal_execution_enabled = True
    no_query(service.plan(packet=packet, envelope=envelope))
    assert len(model.calls) == 1


@pytest.mark.parametrize(
    "query,change",
    [
        ("待交接结束再统计2025年三月的销售订单数", {"execution": "deferred"}),
        ("2025年四月的销售额要不要现在取我还没定", {"execution": "uncertain"}),
        ("从2025年五月一直累计到交接日的实际应付金额", {"period": "incomplete"}),
        ("2025年六月附近那段的销售额", {"period": "uncertain"}),
        ("2025年七月销售额仅按签约地列出最末两位", {"population": "restricted"}),
        ("2025年八月销售额只算双方约好的那批", {"population": "uncertain"}),
    ],
)
def test_non_executable_sales_condition_survives_candidate_validation(query, change):
    task = proposal(query, "business.descriptive_analysis", output="summary")
    task["requirements"][0]["analysis_scope"] = _FULL_SCOPE | change
    _blocked_before_sales_execution(query, task)


@pytest.mark.parametrize(
    "scope",
    [
        None,
        {},
        {"execution": "requested", "period": "intact"},
        _FULL_SCOPE | {"execution": True},
        _FULL_SCOPE | {"period": "estimated"},
        _FULL_SCOPE | {"population": None},
        _FULL_SCOPE | {"override": True},
        _FULL_SCOPE | {"execution": "deferred", "population": "restricted"},
    ],
)
def test_missing_or_invalid_scope_cannot_be_repaired_into_a_query(scope):
    query = "查2025年九月的实际应付金额"
    task = proposal(query, "business.descriptive_analysis", output="summary")
    item = task["requirements"][0]
    if scope is None:
        item.pop("analysis_scope", None)
    else:
        item["analysis_scope"] = scope
    _blocked_before_sales_execution(query, task)


def test_comparison_scope_is_checked_before_repair_of_a_different_requirement():
    first = "核对2025年六月销售额。"
    second = "先搁置2025年三月和二月的销售订单数对比。"
    query = first + second
    task = proposal(first, "business.descriptive_analysis", output="summary")
    task["requirements"][0]["span"]["end"] -= 2  # Repairable gap in the first goal.
    item = proposal(second, "business.comparison", output="comparison")["requirements"][0]
    item.update(
        span={"start": len(first), "end": len(query)},
        analysis_scope=_FULL_SCOPE | {"execution": "deferred"},
    )
    task["requirements"].append(item)
    _blocked_before_sales_execution(query, task)


def test_sales_scope_is_required_only_for_new_enabled_candidates():
    query = "核算2025年三月的实际应付金额"
    task = proposal(query, "business.descriptive_analysis", output="summary")
    task["requirements"][0].pop("analysis_scope", None)
    _, previous = route(query, task=task)
    task["requirements"][0]["analysis_scope"] = _FULL_SCOPE
    _, current = route(query, task=task, clarification=True)
    assert previous.route.goals[0].analysis_binding == current.route.goals[0].analysis_binding
    assert "analysis_scope" not in current.route.model_dump_json()


@pytest.mark.parametrize(
    "action", ["supplement", "correct", "accept_proposal", "select_metric", "drop_comparison"]
)
def test_negative_execution_scope_blocks_a_pending_action(action):
    from app.tests.test_analysis_proposal import no_query

    fields = {}
    if action == "supplement":
        talk = Talk("查一下实际应付金额", review=False)
        reply = "2025年六月"
    elif action == "drop_comparison":
        talk = Talk("2025年四月销售额相比原先差多少", review=False)
        reply = "撤销对比，仅报四月的数"
    elif action == "select_metric":
        talk = Talk(
            "2025年六月的销售额和销售订单数选一个",
            review=False,
            alternatives=("销售额", "销售订单数"),
        )
        reply = "第二项"
        fields["position_span"] = {"start": 0, "end": len(reply)}
    elif action == "correct":
        talk = Talk()
        reply = "只看十月"
        fields.update(slot_type="time_scope", value_span={"start": 2, "end": 4})
    else:
        talk = Talk()
        reply = "按这个方案"
    assert talk.first.clarification
    no_query(
        talk.send(reply, action, analysis_scope=_FULL_SCOPE | {"execution": "deferred"}, **fields)
    )
    assert len(talk.model.calls) == 2


@pytest.mark.parametrize(
    "scope",
    [None, _FULL_SCOPE | {"period": "incomplete"}, _FULL_SCOPE | {"population": "restricted"}],
)
def test_confirmation_must_cover_the_current_reply(scope):
    from app.tests.test_analysis_proposal import no_query

    talk = Talk()
    assert talk.first.clarification.proposal_ref
    result = talk.send("按这个范围统计", "accept_proposal", analysis_scope=scope)
    no_query(result)
    assert result.status == "clarify"
    assert len(talk.model.calls) == 2


def test_explicit_deferral_survives_switch_rollback():
    query = "先不用统计2025年六月的销售额"
    task = proposal(query, "business.descriptive_analysis", output="summary")
    task["requirements"][0]["analysis_scope"] = _FULL_SCOPE | {"execution": "deferred"}
    _blocked_before_sales_execution(query, task, enabled=False)


def test_new_topic_cannot_clear_a_deferral_in_the_same_reply():
    from app.tests.test_analysis_proposal import no_query

    query = "换成2025年五月销售额，先放着"
    talk = Talk(extra=[proposal(query, "business.descriptive_analysis", output="summary")])
    result = talk.send(
        query, "new_question", analysis_scope=_FULL_SCOPE | {"execution": "deferred"}
    )
    no_query(result)
    assert result.status == "clarify"
    assert len(talk.model.calls) == 2


@pytest.mark.parametrize("duplicate", [True, False])
def test_ambiguous_or_oversized_sales_candidate_cannot_replace_a_deferral(duplicate):
    import json

    query = "2025年一月销售订单数暂时不必统计"
    task = proposal(query, "business.descriptive_analysis", output="summary")
    task["requirements"][0]["analysis_scope"] = _FULL_SCOPE | {"execution": "deferred"}
    raw = json.dumps(task)
    if duplicate:
        raw = raw.replace('"deferred"', '"deferred", "execution": "requested"')
    else:
        raw = raw.ljust(65_537)
    _blocked_before_sales_execution(query, raw)


def _sales_recheck(query, verdict, *, deny=False, repair=False, enabled=True, comparison=False):
    from app.tests.test_semantic_task_context import runtime

    task = proposal(
        query,
        "business.comparison" if comparison else "business.descriptive_analysis",
        output="comparison" if comparison else "summary",
    )
    task["requirements"][0]["objective"] = "opaque first-round opinion"
    tasks = [task]
    if repair:
        tasks.insert(0, task | {"confidence": 5.0})
    service, model, _, _, envelope, packet = runtime(query, tasks=tasks)
    model.sales_review = verdict
    routing = service._goal_routing
    routing._compact_date_range_enabled = True
    routing._relative_time_enabled = True
    routing._analysis_clarification_enabled = enabled
    routing._understanding._understander._analysis_clarification_enabled = enabled
    routing.attach_data_query_rule_guard(
        Mock(side_effect=PermissionError if deny else None),
        enable_single_lf_projection=True,
        goal_analytics_available=True,
    )
    service._multi_goal_execution_enabled = True
    result = service.plan(packet=packet, envelope=envelope)
    return result, model.calls


@pytest.mark.parametrize(
    "query,verdict",
    [
        ("2023年七月销售额按网点排出末三名", _FULL_SCOPE | {"population": "restricted"}),
        ("2025年五月的实际应付金额等审批完再取", _FULL_SCOPE | {"execution": "deferred"}),
        ("核算2024年三月的销售订单数", _FULL_SCOPE | {"period": "incomplete"}),
        ("核算2024年12月销售额", _FULL_SCOPE | {"period": "uncertain"}),
        ("核算2024年12月销售额", {"population": "whole"}),
        (
            "核算2024年12月销售额",
            '{"execution":"deferred","execution":"requested","period":"intact","population":"whole"}',
        ),
        ("核算2024年12月销售额", TimeoutError()),
    ],
)
def test_independent_sales_review_can_only_veto(query, verdict):
    from app.tests.test_analysis_proposal import no_query

    if isinstance(verdict, dict):
        verdict = verdict | {"operation": "single_period"}
    result, calls = _sales_recheck(query, verdict)
    no_query(result)
    assert len(calls) == 2
    assert query in calls[1] and "opaque first-round opinion" not in calls[1]
    assert "sales_amount_total" not in calls[1] and "semantic-task-candidate" not in calls[1]


@pytest.mark.parametrize(
    "text,comparison,check",
    [
        ("2022年第三季度的实际应付金额净变动多少", False, _FULL_SCOPE),
        (
            "2022年第三季度的实际应付金额净变动多少",
            False,
            _FULL_SCOPE | {"operation": "period_change"},
        ),
        ("2024年5月销售额同比", True, _FULL_SCOPE | {"operation": "single_period"}),
        ("2024年5月销售额", False, _FULL_SCOPE | {"operation": "uncertain"}),
    ],
)
def test_sales_review_rejects_unproven_or_mismatched_period_operation(text, comparison, check):
    from app.tests.test_analysis_proposal import no_query

    result, calls = _sales_recheck(text, check, comparison=comparison)
    no_query(result)
    assert len(calls) == 2
    assert "opaque first-round opinion" not in calls[1]
    assert result.reason_codes == ("SEMANTIC_UNCERTAIN",)


def test_checked_comparison_keeps_both_verified_periods():
    result, calls = _sales_recheck(
        "2024年5月销售额同比", _FULL_SCOPE | {"operation": "period_change"}, comparison=True
    )
    assert len(calls) == 2
    goal = result.multi_goal_handoff.route.goals[0]
    assert goal.analysis_binding.primary_period.start == date(2024, 5, 1)
    assert goal.analysis_binding.comparison_period.start == date(2023, 5, 1)


def test_unfinished_range_does_not_spend_review():
    from app.tests.test_analysis_proposal import no_query

    result, calls = _sales_recheck("从2024年三月开始算一阵子的销售订单数", TimeoutError())
    no_query(result)
    assert len(calls) == 1


@pytest.mark.parametrize(
    "query",
    ["2024年三月实际应付金额到底有多少元", "2024年三月销售总额到达多少元"],
)
def test_removing_metric_does_not_join_calendar_and_question(query):
    result, calls = _sales_recheck(query, _FULL_SCOPE | {"operation": "single_period"})
    assert len(calls) == 2
    binding = result.multi_goal_handoff.route.goals[0].analysis_binding
    assert binding.primary_period.bounds == (date(2024, 3, 1), date(2024, 4, 1))


def test_independent_sales_review_only_spends_an_unused_attempt():
    from app.tests.test_analysis_proposal import no_query

    query = "核算2023年八月的销售额"
    for opts in ({"deny": True}, {}):
        result, calls = _sales_recheck(query if opts else "查实际应付金额", TimeoutError(), **opts)
        no_query(result)
        assert len(calls) == 1
    for opts, expected in (({}, 2), ({"repair": True}, 2), ({"enabled": False}, 1)):
        result, calls = _sales_recheck(query, _FULL_SCOPE | {"operation": "single_period"}, **opts)
        assert len(calls) == expected
        if opts.get("repair"):
            assert "上次候选未通过校验" in calls[1]
        goal = result.multi_goal_handoff.route.goals[0]
        assert goal.analysis_binding.primary_period.bounds == (date(2023, 8, 1), date(2023, 9, 1))


def test_new_question_after_pending_decision_never_gets_a_third_call():
    query = "改问2024年二月的销售额"
    task = proposal(query, "business.descriptive_analysis", output="summary")
    talk = Talk(extra=[task])
    result = talk.send(query, "new_question")
    assert result.multi_goal_handoff.route.goals[0].analysis_binding
    assert len(talk.model.calls) == 3  # First turn, reply decision, then new question.
