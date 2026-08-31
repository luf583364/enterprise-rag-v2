from datetime import date
from pathlib import Path

import pytest
import yaml

from app.core.config import FeatureFlags
from app.domain.analytics.planner import AnalyticsPlanner
from app.domain.analytics.time_model import TimeGranularity, resolve_time_expression
from app.tests._configuration_surface_fixtures import (
    local_application_config,
    local_environment_text,
)


def test_resolves_same_year_compact_date_range_from_owner_query() -> None:
    resolved = resolve_time_expression(
        "查询2020年3月5号-3月10号的销售数据",
        reference_date=date(2020, 4, 2),
        compact_same_year_ranges=True,
    )

    assert resolved.time_range is not None
    assert resolved.time_range.period_type == "custom"
    assert resolved.time_range.start == date(2020, 3, 5)
    assert resolved.time_range.end == date(2020, 3, 10)
    assert resolved.missing_slots == []


def test_resolves_same_year_compact_range_with_ri_and_zhi() -> None:
    resolved = resolve_time_expression(
        "2020年3月5日至3月10日销售额",
        reference_date=date(2020, 4, 2),
        compact_same_year_ranges=True,
    )

    assert resolved.time_range is not None
    assert resolved.time_range.start == date(2020, 3, 5)
    assert resolved.time_range.end == date(2020, 3, 10)


def test_resolves_same_month_compact_range_without_repeating_month() -> None:
    resolved = resolve_time_expression(
        "总结当前知识库7月20号-22号三天的内容",
        reference_date=date(2026, 7, 24),
        compact_same_year_ranges=True,
    )

    assert resolved.time_range is not None
    assert resolved.time_range.period_type == "custom"
    assert resolved.time_range.start == date(2026, 7, 20)
    assert resolved.time_range.end == date(2026, 7, 22)
    assert resolved.missing_slots == []


def test_resolves_explicit_year_same_month_compact_range() -> None:
    resolved = resolve_time_expression(
        "总结2026年7月20日至22日的内容",
        reference_date=date(2020, 4, 2),
        compact_same_year_ranges=True,
    )

    assert resolved.time_range is not None
    assert resolved.time_range.start == date(2026, 7, 20)
    assert resolved.time_range.end == date(2026, 7, 22)


def test_disabled_same_month_compact_range_fails_closed() -> None:
    resolved = resolve_time_expression(
        "总结当前知识库7月20号-22号三天的内容",
        reference_date=date(2026, 7, 24),
        compact_same_year_ranges=False,
    )

    assert resolved.time_range is None
    assert resolved.missing_slots == ["time_range"]


def test_disabled_compact_range_fails_closed_instead_of_widening_to_year() -> None:
    resolved = resolve_time_expression(
        "2020年3月5号-3月10号销售额",
        reference_date=date(2020, 4, 2),
        compact_same_year_ranges=False,
    )
    decision = AnalyticsPlanner(
        reference_date=date(2020, 4, 2),
        environment="validation_snapshot",
        compact_date_range_enabled=False,
    ).decide("查询2020年3月5号-3月10号的销售数据", role="admin")

    assert resolved.time_range is None
    assert resolved.missing_slots == ["time_range"]
    assert decision.plan is None
    assert decision.reason == "no_analytics_signal"


@pytest.mark.parametrize(
    ("query", "expected_start", "expected_end"),
    [
        ("对比2025年1月和2025年2月销售总额", date(2025, 1, 1), date(2025, 2, 28)),
        ("2025年1月至二月份销售额比较", date(2025, 1, 1), date(2025, 2, 28)),
        ("对比2024年12月与2025年1月销售额", date(2024, 12, 1), date(2025, 1, 31)),
    ],
)
def test_resolves_two_explicit_complete_months(
    query: str,
    expected_start: date,
    expected_end: date,
) -> None:
    resolved = resolve_time_expression(
        query,
        reference_date=date(2026, 8, 25),
        compact_same_year_ranges=True,
    )

    assert resolved.time_range is not None
    assert resolved.time_range.start == expected_start
    assert resolved.time_range.end == expected_end
    assert resolved.granularity is TimeGranularity.month
    assert resolved.comparison_time_range is None


def test_two_explicit_months_fail_closed_when_compact_ranges_are_disabled() -> None:
    resolved = resolve_time_expression(
        "对比2025年1月和2025年2月销售总额",
        reference_date=date(2026, 8, 25),
        compact_same_year_ranges=False,
    )

    assert resolved.time_range is None
    assert resolved.missing_slots == ["time_range"]


def test_compact_range_feature_flag_default_off_local_on_and_mirrored() -> None:
    assert FeatureFlags(_env_file=None).compact_date_range_v1 is False
    root = Path(__file__).resolve().parents[4]
    env_text = local_environment_text(root)
    example_env = (root / ".env.example").read_text(encoding="utf-8")
    config_dir = root / "apps" / "api" / "config"
    local = local_application_config(root)
    example = yaml.safe_load((config_dir / "application.example.yaml").read_text(encoding="utf-8"))

    assert "FF_V2_COMPACT_DATE_RANGE_V1=false" in example_env
    assert example["feature_flags"]["compact_date_range_v1"] is False
    if env_text is not None:
        assert "FF_V2_COMPACT_DATE_RANGE_V1=true" in env_text
    if local is not None:
        assert local["feature_flags"]["compact_date_range_v1"] is True
