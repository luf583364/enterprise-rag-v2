from datetime import date
from typing import get_args

import pytest

from app.domain.analytics.time_model import ComparisonType
from app.domain.reporting.period_resolver import ReportPeriod, resolve_period


@pytest.mark.parametrize(
    ("period_type", "anchor", "expected_start", "expected_end"),
    [
        ("day", date(2024, 2, 29), date(2024, 2, 29), date(2024, 2, 29)),
        ("week", date(2026, 1, 5), date(2026, 1, 5), date(2026, 1, 11)),
        ("week", date(2026, 1, 11), date(2026, 1, 5), date(2026, 1, 11)),
        ("month", date(2024, 2, 29), date(2024, 2, 1), date(2024, 2, 29)),
        ("quarter", date(2025, 12, 31), date(2025, 10, 1), date(2025, 12, 31)),
        ("half_year", date(2025, 7, 31), date(2025, 7, 1), date(2025, 12, 31)),
        ("year", date(2025, 12, 31), date(2025, 1, 1), date(2025, 12, 31)),
    ],
)
def test_resolve_all_period_boundaries(period_type, anchor, expected_start, expected_end):
    resolved = resolve_period(period_type, anchor)

    assert resolved.current.start == expected_start
    assert resolved.current.end == expected_end
    assert resolved.current.timezone == "Asia/Shanghai"


def test_previous_period_preserves_inclusive_duration():
    resolved = resolve_period("month", date(2024, 2, 29))

    assert resolved.comparison is not None
    assert resolved.comparison.start == date(2024, 1, 3)
    assert resolved.comparison.end == date(2024, 1, 31)


def test_cross_year_yoy_uses_same_calendar_period():
    resolved = resolve_period("month", date(2026, 1, 31), ComparisonType.yoy)

    assert resolved.current.start == date(2026, 1, 1)
    assert resolved.comparison is not None
    assert resolved.comparison.start == date(2025, 1, 1)
    assert resolved.comparison.end == date(2025, 1, 31)


def test_leap_day_yoy_clamps_to_february_end():
    resolved = resolve_period("day", date(2024, 2, 29), ComparisonType.yoy)

    assert resolved.comparison is not None
    assert resolved.comparison.start == date(2023, 2, 28)
    assert resolved.comparison.end == date(2023, 2, 28)


def test_mom_resolves_previous_natural_month():
    resolved = resolve_period("month", date(2026, 1, 15), ComparisonType.mom)

    assert resolved.comparison is not None
    assert resolved.comparison.start == date(2025, 12, 1)
    assert resolved.comparison.end == date(2025, 12, 31)


def test_legacy_six_period_api_remains_inclusive_and_unchanged():
    assert set(get_args(ReportPeriod)) == {
        "day",
        "week",
        "month",
        "quarter",
        "half_year",
        "year",
    }
    resolved = resolve_period("month", date(2024, 2, 29))
    assert resolved.model_dump(mode="json") == {
        "current": {
            "period_type": "month",
            "start": "2024-02-01",
            "end": "2024-02-29",
            "timezone": "Asia/Shanghai",
        },
        "comparison": {
            "period_type": "month",
            "start": "2024-01-03",
            "end": "2024-01-31",
            "timezone": "Asia/Shanghai",
        },
        "comparison_type": "previous_period",
    }
