from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path

import pytest
import yaml

from app.application.business_service import BusinessAnalyticsRequest, BusinessService
from app.application.report_service import ReportService
from app.core.config import FeatureFlags
from app.domain.agent_run.resolver import DeterministicResolver
from app.domain.agent_run.understanding import UnderstandingCandidate
from app.domain.analytics.planner import AnalyticsPlanner
from app.domain.analytics.time_model import resolve_time_expression
from app.domain.workspace.intent_router import WorkspaceIntentRouter
from app.tests._configuration_surface_fixtures import (
    local_application_config,
    local_environment_text,
)
from app.tests.test_understanding_resolver import _packet


REFERENCE_DATE = date(2020, 4, 2)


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
    if env_text is not None:
        assert "FF_V2_RELATIVE_TIME_V1=true" in env_text
    if local is not None:
        assert local["feature_flags"]["relative_time_v1"] is True


class _Store:
    def __init__(self) -> None:
        self.saved = []

    def save_snapshot(self, snapshot):
        self.saved.append(snapshot)
        return snapshot
