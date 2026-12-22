from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path

import pytest
import yaml

from app.application.data_services.business_service import BusinessAnalyticsRequest, BusinessService
from app.application.reporting.report_service import ReportService
from app.core.config import FeatureFlags
from app.domain.agent_run.resolver import DeterministicResolver
from app.domain.agent_run.understanding import UnderstandingCandidate
from app.domain.analytics.planner import AnalyticsPlanner
from app.domain.analytics.time_model import followup_months, resolve_time_expression
from app.domain.workspace.intent_router import WorkspaceIntentRouter
from app.tests._configuration_surface_fixtures import (
    local_application_config,
    local_environment_text,
)
from app.tests.test_understanding_resolver import _packet


REFERENCE_DATE = date(2020, 4, 2)


def _analytics_period(text, *, reference=REFERENCE_DATE, relative=True):
    return resolve_time_expression(
        text,
        reference_date=reference,
        compact_same_year_ranges=True,
        require_contiguous_months=True,
        relative_periods=relative,
    )


@pytest.mark.parametrize(
    "wording,canonical",
    [
        ("二〇一六 年 的 二月份", "2016年2月"),
        ("二零一七年的元月份", "2017年1月"),
        ("前年 的 元月", "2018年1月"),
        ("去年的第一个季度", "2019年1季度"),
        ("2017 年的 Q3", "2017年第三季度"),
        ("二〇一九年的下半年", "2019年下半年"),
        ("今年的元月至二月", "2020年1至2月"),
        ("2018 年的 十、十一、十二月", "2018年10月到12月"),
        ("去年的十一月到今年的二月", "2019年11月至2020年2月"),
    ],
)
def test_analytics_date_connectors_preserve_the_complete_calendar_period(wording, canonical):
    expected = _analytics_period(canonical)
    assert expected.time_range and not expected.missing_slots
    actual = _analytics_period(f"核对{wording}的销售额")
    assert actual.time_range == expected.time_range
    assert not actual.missing_slots and not actual.comparison_time_range


@pytest.mark.parametrize("wording", ["上个季度", "上一季度", "上一完整季度", "上一个自然季度"])
def test_previous_whole_quarter_obeys_local_year_rollover(wording):
    reference = date(2024, 1, 1)
    result = _analytics_period(wording, reference=reference)
    assert result.time_range == _analytics_period("2023年第四季度").time_range
    assert _analytics_period(wording, reference=reference, relative=False).time_range is None


@pytest.mark.parametrize(
    "expression,primary,base",
    [
        ("二〇一九年的第四季度同比", "2019年第四季度", "2018年第四季度"),
        ("去年第二季度与上年同期相比", "2019年第二季度", "2018年第二季度"),
        ("上一个季度同比", "2020年第一季度", "2019年第一季度"),
        ("2017 年的第一季度环比", "2017年第一季度", "2016年第四季度"),
    ],
)
def test_quarter_comparison_uses_full_calendar_blocks(expression, primary, base):
    result = _analytics_period(expression)
    assert result.time_range == _analytics_period(primary).time_range
    assert result.comparison_time_range == _analytics_period(base).time_range


@pytest.mark.parametrize(
    "text",
    [
        "2019年的三月和五月",
        "二〇一九年的十三月",
        "2019年的元月到",
        "2019年的十月起",
        "2019年的二月或者2018年",
        "2018年或2019年的四月",
        "2018年的九月到待定日期",
        "2018年的十一月下旬",
        "2018年的元月十五号",
        "2019年的二月不含二月份",
        "不取2019年的元月",
        "不是2019年的第三季度",
        "排除2019年的下半年",
        "二〇一九年的农历元月",
        "第三季度同比",
        "上个季度和本季度同比",
        "上一个季度一月一行",
        "2018年第三季度同比环比",
        "2018年第三季度不要同比",
        "2018年第二季度同月同比与2016年12月",
        "2018年第一季度到第三季度同比",
        "2018年的第三季度和十月",
    ],
)
def test_analytics_date_normalization_preserves_unresolved_conditions(text):
    result = _analytics_period(text)
    assert result.missing_slots and not result.time_range and not result.comparison_time_range


def test_analysis_period_connector_survives_a_pending_reply():
    from app.tests.test_multi_goal_route_plan_v6 import route

    _, handoff = route("想看实际应付金额", "核算二〇一八年的九月份吧", clarification=True)
    binding = handoff.route.goals[0].analysis_binding
    assert binding.primary_period.bounds == (date(2018, 9, 1), date(2018, 10, 1))


def test_analysis_period_keeps_incomplete_current_quarter_out_of_full_months():
    from app.domain.query_routing.analysis_binding import AnalysisPeriodV1

    result = _analytics_period("本季度的销售订单")
    assert result.time_range and result.time_range.end == REFERENCE_DATE
    with pytest.raises(ValueError):
        AnalysisPeriodV1.from_range(result.time_range)


def test_complete_month_endpoints_do_not_count_as_an_open_start():
    period = _analytics_period("从2017年的三月起到五月").time_range
    assert period and (period.start, period.end) == (date(2017, 3, 1), date(2017, 5, 31))


@pytest.mark.parametrize("compact", [False, True])
@pytest.mark.parametrize(
    "text",
    [
        "2024年二月的前十天",
        "2025年第一季度的前十天",
        "2019年三季度后两周",
        "2018年上半年的最后七天",
        "2019年四月的第二个星期",
        "2018年6月的下旬",
        "2016年二月的十五号",
        "2017年七月的月初",
        "2018年五月的前三个交易日",
        "上上个季度",
        "上上个月的实际应付金额",
    ],
)
def test_whole_month_request_cannot_drop_part_of_a_calendar_operand(text, compact):
    result = resolve_time_expression(
        text,
        reference_date=REFERENCE_DATE,
        require_contiguous_months=True,
        relative_periods=True,
        compact_same_year_ranges=compact,
    )
    assert result.missing_slots and not result.time_range and not result.comparison_time_range


@pytest.mark.parametrize(
    "text,operation,months",
    [
        ("上上个季度", "previous_quarter", 3),
        ("请换到下下一个自然季度", "next_quarter", 3),
        ("下一季度的前十天", "next_quarter", 3),
        ("上季度最后五个工作日", "previous_quarter", 3),
        ("改成2024年二月的前十天", "replace_year_month", 1),
        ("改看今年的三月后半月", "replace_year_month", 1),
        ("四月的头一周", "replace_month", 1),
        ("前前一个月", "previous_month", 1),
        ("下个月的第十天", "next_month", 1),
    ],
)
def test_followup_requires_the_entire_calendar_operand(text, operation, months):
    result = followup_months(
        text, operation, date(2024, 1, 1), date(2024, 1 + months, 1), reference_date=REFERENCE_DATE
    )
    assert result.missing_slots and not result.time_range and not result.comparison_time_range


@pytest.mark.parametrize(
    "wording,operation,months,expected",
    [
        ("看一下上个季度的销售额，按月列示", "previous_quarter", 3, "2020年第一季度"),
        ("核对上个月的实际应付金额", "previous_month", 1, "2020年三月"),
        ("改成去年二月份的销售额", "replace_year_month", 1, "2019年二月"),
    ],
)
def test_whole_month_checks_still_allow_complete_periods(wording, operation, months, expected):
    expected_range = _analytics_period(expected).time_range
    assert expected_range and _analytics_period(wording).time_range == expected_range
    result = followup_months(
        wording,
        operation,
        date(2020, 4, 1),
        date(2020, 4 + months, 1),
        reference_date=REFERENCE_DATE,
    )
    assert result.time_range == expected_range


@pytest.mark.parametrize(
    "text,expected",
    [
        ("改成今年的二月", "2020年2月"),
        ("改成2021年的二月", "2021年2月"),
        ("换成去年的元月份", "2019年1月"),
        ("换成二〇一七年的九月份", "2017年9月"),
    ],
)
def test_context_month_correction_keeps_relative_year_for_request_clock(text, expected):
    from app.domain.context.agent import ConversationQueryAgent
    from app.schemas.chat import ChatTurn

    plan = ConversationQueryAgent.explicit_context_plan(
        text, [ChatTurn(role="user", content="2023年7月销售额")]
    )
    assert plan and plan.action == "rewrite" and plan.effective_query.endswith("销售额")
    assert (
        _analytics_period(plan.effective_query).time_range == _analytics_period(expected).time_range
    )


@pytest.mark.parametrize(
    "previous,edit",
    [
        ("2017年一月销售额", "改成今年的二月的前三天"),
        ("2017年一月销售额", "换成今年的二月和三月"),
        ("2017年一月销售额", "换成2019年的十三月"),
        ("2017年一月和2018年四月销售额", "换成2019年的五月"),
        ("2017年第二季度销售额", "改成今年的二月"),
        ("2017年一月至三月销售额", "改成今年的二月"),
    ],
)
def test_month_edit_does_not_relax_non_month_or_ambiguous_replacements(previous, edit):
    from app.domain.context.agent import ConversationQueryAgent
    from app.schemas.chat import ChatTurn

    plan = ConversationQueryAgent.explicit_context_plan(
        edit, [ChatTurn(role="user", content=previous)]
    )
    assert plan and plan.action == "clarify" and not plan.effective_query


@pytest.mark.parametrize(
    "text,start,expected",
    [
        ("换到今年的二月", date(2018, 12, 1), date(2020, 2, 1)),
        ("去年的元月份", date(2017, 4, 1), date(2019, 1, 1)),
        ("请改用二〇一五年九月", date(2016, 2, 1), date(2015, 9, 1)),
    ],
)
def test_month_correction_requires_an_explicit_year_and_month(text, start, expected):
    after = (
        date(start.year + 1, 1, 1) if start.month == 12 else date(start.year, start.month + 1, 1)
    )
    result = followup_months(
        text, "replace_year_month", start, after, reference_date=REFERENCE_DATE
    )
    assert result.time_range and result.time_range.start == expected
    assert result.time_range == _analytics_period(text).time_range


@pytest.mark.parametrize(
    "text,operation,start,end,target",
    [
        ("请看下一季度", "next_quarter", date(2016, 10, 1), date(2017, 1, 1), "2017年第一季度"),
        ("同一年的下个季度", "next_quarter", date(2018, 4, 1), date(2018, 7, 1), "2018年第三季度"),
        (
            "回到上一个自然季度",
            "previous_quarter",
            date(2019, 1, 1),
            date(2019, 4, 1),
            "2018年第四季度",
        ),
    ],
)
def test_adjacent_quarter_uses_the_verified_anchor(text, operation, start, end, target):
    result = followup_months(text, operation, start, end, reference_date=REFERENCE_DATE)
    assert result.time_range == _analytics_period(target).time_range
    assert result.comparison_time_range is None


@pytest.mark.parametrize(
    "text,operation,start,end",
    [
        ("下季度", "previous_quarter", "2016-10-01", "2017-01-01"),
        ("同年下季度", "next_quarter", "2016-10-01", "2017-01-01"),
        ("下一季度或者上一季度", "next_quarter", "2016-10-01", "2017-01-01"),
        ("上一个季度", "previous_quarter", "2017-02-01", "2017-05-01"),
        ("上一季度", "previous_quarter", "2017-01-03", "2017-04-02"),
        ("上一个季度", "previous_quarter", "2017-01-01", "2017-02-01"),
        ("上个月", "previous_quarter", "2017-01-01", "2017-04-01"),
        ("下一季度", "next_month", "2017-01-01", "2017-04-01"),
        ("上季度的2月", "previous_quarter", "2017-01-01", "2017-04-01"),
        ("上季度同比", "previous_quarter", "2017-01-01", "2017-04-01"),
        ("下个季度的第二个月", "next_quarter", "2017-01-01", "2017-04-01"),
        ("下季度起", "next_quarter", "2017-01-01", "2017-04-01"),
        ("下季度之前", "next_quarter", "2017-01-01", "2017-04-01"),
        ("明年下季度", "next_quarter", "2017-01-01", "2017-04-01"),
        ("不要看下一季度", "next_quarter", "2017-01-01", "2017-04-01"),
        ("今年四月", "replace_year_month", "2017-01-01", "2017-04-01"),
        ("去年", "replace_year_month", "2017-01-01", "2017-02-01"),
        ("六月", "replace_year_month", "2017-01-01", "2017-02-01"),
        ("今年2至3月", "replace_year_month", "2017-01-01", "2017-02-01"),
        ("2018年6月或2019年7月", "replace_year_month", "2017-01-01", "2017-02-01"),
        ("今年元月上旬", "replace_year_month", "2017-01-01", "2017-02-01"),
        ("去年11月12号", "replace_year_month", "2017-01-01", "2017-02-01"),
        ("去年元月底", "replace_year_month", "2017-01-01", "2017-02-01"),
        ("去年11月不再查", "replace_year_month", "2017-01-01", "2017-02-01"),
        ("2018年3月第七天", "replace_year_month", "2017-01-01", "2017-02-01"),
        ("今年四月", "replace_year_month", "2017-01-02", "2017-02-02"),
    ],
)
def test_unconfirmed_calendar_correction_keeps_period_missing(text, operation, start, end):
    result = followup_months(
        text,
        operation,
        date.fromisoformat(start),
        date.fromisoformat(end),
        reference_date=REFERENCE_DATE,
    )
    assert result.missing_slots and not result.time_range and not result.comparison_time_range


def test_relative_year_cannot_be_filled_from_the_old_result_or_the_system_clock():
    result = followup_months(
        "换成去年的十一月", "replace_year_month", date(2018, 3, 1), date(2018, 4, 1)
    )
    assert result.missing_slots and not result.time_range


@pytest.mark.parametrize(
    ("query", "start", "end"),
    [
        ("今天的知识总结", date(2020, 4, 2), date(2020, 4, 2)),
        ("昨天的知识总结", date(2020, 4, 1), date(2020, 4, 1)),
        ("前天的知识总结", date(2020, 3, 31), date(2020, 3, 31)),
        ("本周的知识总结", date(2020, 3, 30), date(2020, 4, 2)),
        ("上周的知识总结", date(2020, 3, 23), date(2020, 3, 29)),
        ("最近3天的知识总结", date(2020, 3, 31), date(2020, 4, 2)),
        ("2026-07-22的知识总结", date(2026, 7, 22), date(2026, 7, 22)),
        ("2026年7月22日的知识总结", date(2026, 7, 22), date(2026, 7, 22)),
        ("7月22日的知识总结", date(2020, 7, 22), date(2020, 7, 22)),
    ],
)
def test_common_knowledge_time_expressions_resolve_to_one_contract(
    query: str,
    start: date,
    end: date,
) -> None:
    resolution = resolve_time_expression(
        query,
        reference_date=REFERENCE_DATE,
        relative_periods=True,
    )

    assert resolution.time_range is not None
    assert resolution.time_range.start == start
    assert resolution.time_range.end == end


@pytest.mark.parametrize(
    ("query", "period_type", "start", "end"),
    [
        ("生成上个月销售报表", "month", date(2020, 3, 1), date(2020, 3, 31)),
        ("查询去年销售额", "year", date(2019, 1, 1), date(2019, 12, 31)),
        ("查询前年销售额", "year", date(2018, 1, 1), date(2018, 12, 31)),
        ("上季度销售情况", "quarter", date(2020, 1, 1), date(2020, 3, 31)),
        ("上周订单数", "week", date(2020, 3, 23), date(2020, 3, 29)),
        ("过去30天销售额", "custom", date(2020, 3, 4), date(2020, 4, 2)),
        ("近三个月销售趋势", "custom", date(2020, 2, 1), date(2020, 4, 2)),
    ],
)
def test_relative_periods_use_governed_source_cutoff(
    query: str,
    period_type: str,
    start: date,
    end: date,
) -> None:
    resolution = resolve_time_expression(
        query,
        reference_date=REFERENCE_DATE,
        relative_periods=True,
    )

    assert resolution.time_range is not None
    assert resolution.time_range.period_type == period_type
    assert resolution.time_range.start == start
    assert resolution.time_range.end == end


def test_last_year_same_period_can_be_primary_or_comparison() -> None:
    primary = resolve_time_expression(
        "去年同期销售额",
        reference_date=REFERENCE_DATE,
        relative_periods=True,
    )
    comparison = resolve_time_expression(
        "今年同比去年同期销售额",
        reference_date=REFERENCE_DATE,
        relative_periods=True,
    )

    assert primary.time_range is not None
    assert primary.time_range.start == date(2019, 1, 1)
    assert primary.time_range.end == date(2019, 4, 2)
    assert comparison.time_range is not None
    assert comparison.time_range.start == date(2020, 1, 1)
    assert comparison.time_range.end == REFERENCE_DATE
    assert comparison.comparison_time_range == primary.time_range


def test_report_request_and_analysis_share_the_same_resolved_range() -> None:
    planner = AnalyticsPlanner(
        reference_date=REFERENCE_DATE,
        environment="validation_snapshot",
        relative_time_enabled=True,
    )

    decision = planner.decide("生成上个月销售报表", role="admin")

    assert decision.plan is not None
    assert decision.plan.time_range.start == date(2020, 3, 1)
    assert decision.plan.time_range.end == date(2020, 3, 31)


def test_relative_period_disabled_fails_closed() -> None:
    planner = AnalyticsPlanner(
        reference_date=REFERENCE_DATE,
        environment="smoke",
        relative_time_enabled=False,
    )

    decision = planner.decide("查询上个月销售额", role="admin")

    assert decision.plan is None
    assert decision.reason == "missing_time_range"


def test_top_level_deterministic_resolver_uses_the_same_relative_contract() -> None:
    resolved = DeterministicResolver(
        reference_date=REFERENCE_DATE,
        relative_time_enabled=True,
    ).resolve(UnderstandingCandidate.empty(), _packet("生成上个月销售报表"))

    assert resolved.time_range is not None
    assert resolved.time_range.start == date(2020, 3, 1)
    assert resolved.time_range.end == date(2020, 3, 31)
    assert "TIME_EXPRESSION_DETERMINISTIC" in resolved.deterministic_rule_hits


def test_workspace_router_recognizes_relative_report_period() -> None:
    decision = WorkspaceIntentRouter().resolve("生成上个月报表")

    assert decision.route == "analytics"
    assert "ANALYTICS_REPORT_PERIOD_SIGNAL" in decision.reason_codes


def test_validation_snapshot_executes_last_month_and_report_freezes_that_plan(
    lf_ceshi_database_path: Path,
) -> None:
    business = BusinessService(
        database_path=lf_ceshi_database_path,
        source_profile="validation_snapshot",
        source_name="LF_CESHI validation snapshot",
        relative_time_enabled=True,
    )
    response = asyncio.run(
        business.analyze(
            BusinessAnalyticsRequest(message="生成上个月销售报表"),
            role="admin",
        )
    )

    assert response.result is not None
    assert response.detail is not None
    assert response.decision.plan is not None
    assert response.decision.plan.time_range.start == date(2020, 3, 1)
    assert response.decision.plan.time_range.end == date(2020, 3, 31)

    frozen = business.get_frozen_analysis(response.detail.detail_id, role="admin")
    report = ReportService(_Store()).freeze_analysis(frozen, created_by="owner")

    assert report.period_start == response.decision.plan.time_range.start
    assert report.period_end == response.decision.plan.time_range.end
    assert report.plans_snapshot[0]["time_range"] == {
        "period_type": "month",
        "start": "2020-03-01",
        "end": "2020-03-31",
        "timezone": "Asia/Shanghai",
    }


def test_relative_time_flag_default_off_local_on_and_mirrored() -> None:
    assert FeatureFlags(_env_file=None).relative_time_v1 is False
    root = Path(__file__).resolve().parents[4]
    env_text = local_environment_text(root)
    example_env = (root / ".env.example").read_text(encoding="utf-8")
    config_dir = root / "apps" / "api" / "config"
    local = local_application_config(root)
    example = yaml.safe_load((config_dir / "application.example.yaml").read_text(encoding="utf-8"))

    assert "FF_V2_RELATIVE_TIME_V1=false" in example_env
    assert example["feature_flags"]["relative_time_v1"] is False
    assert "FF_V2_RELATIVE_TIME_V1=true" in env_text
    assert local["feature_flags"]["relative_time_v1"] is True


class _Store:
    def __init__(self) -> None:
        self.saved = []

    def save_snapshot(self, snapshot):
        self.saved.append(snapshot)
        return snapshot
