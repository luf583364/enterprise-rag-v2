from datetime import UTC, date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from app.domain.reporting.report_period_policy import (
    REPORT_CURRENT_TO_DATE_COMPARISON_UNAVAILABLE,
    ReportPeriodPolicy,
    ReportPeriodPolicyResult,
    ReportPeriodUnavailableError,
    resolve_report_period,
)

SHANGHAI = ZoneInfo("Asia/Shanghai")


@pytest.mark.parametrize(
    ("granularity", "primary_start", "primary_end", "comparison_start"),
    (
        (
            "day",
            datetime(2026, 9, 7, tzinfo=SHANGHAI),
            datetime(2026, 9, 8, tzinfo=SHANGHAI),
            datetime(2026, 9, 6, tzinfo=SHANGHAI),
        ),
        (
            "week",
            datetime(2026, 8, 31, tzinfo=SHANGHAI),
            datetime(2026, 9, 7, tzinfo=SHANGHAI),
            datetime(2026, 8, 24, tzinfo=SHANGHAI),
        ),
        (
            "month",
            datetime(2026, 8, 1, tzinfo=SHANGHAI),
            datetime(2026, 9, 1, tzinfo=SHANGHAI),
            datetime(2026, 7, 1, tzinfo=SHANGHAI),
        ),
    ),
)
def test_previous_completed_periods_are_half_open_in_shanghai(
    granularity: str,
    primary_start: datetime,
    primary_end: datetime,
    comparison_start: datetime,
) -> None:
    result = resolve_report_period(
        granularity=granularity,
        period_mode="completed",
        as_of=datetime(2026, 9, 8, 12, tzinfo=SHANGHAI),
        timezone="Asia/Shanghai",
    )

    assert result.primary_window.start_at == primary_start
    assert result.primary_window.end_at_exclusive == primary_end
    assert result.comparison_window.start_at == comparison_start
    assert result.comparison_window.end_at_exclusive == primary_start


def test_weeks_are_monday_based_across_year_boundaries() -> None:
    result = ReportPeriodPolicy().resolve(
        granularity="week",
        period_mode="completed",
        as_of=datetime(2026, 1, 1, 9, tzinfo=SHANGHAI),
        timezone="Asia/Shanghai",
    )

    assert result.primary_window.start_at == datetime(2025, 12, 22, tzinfo=SHANGHAI)
    assert result.primary_window.end_at_exclusive == datetime(2025, 12, 29, tzinfo=SHANGHAI)
    assert result.primary_window.start_at.weekday() == 0


@pytest.mark.parametrize(
    ("granularity", "comparison_start", "comparison_end"),
    (
        (
            "day",
            datetime(2026, 9, 7, tzinfo=SHANGHAI),
            datetime(2026, 9, 7, 12, 30, tzinfo=SHANGHAI),
        ),
        (
            "week",
            datetime(2026, 8, 31, tzinfo=SHANGHAI),
            datetime(2026, 9, 1, 12, 30, tzinfo=SHANGHAI),
        ),
        (
            "month",
            datetime(2026, 8, 1, tzinfo=SHANGHAI),
            datetime(2026, 8, 8, 12, 30, tzinfo=SHANGHAI),
        ),
    ),
)
def test_current_to_date_maps_local_progress_from_prior_natural_period_start(
    granularity: str,
    comparison_start: datetime,
    comparison_end: datetime,
) -> None:
    result = resolve_report_period(
        granularity=granularity,
        period_mode="current_to_date",
        as_of=datetime(2026, 9, 8, 12, 30, tzinfo=SHANGHAI),
        timezone="Asia/Shanghai",
    )

    assert result.comparison_window.start_at == comparison_start
    assert result.comparison_window.end_at_exclusive == comparison_end
    assert result.comparison_window.local_elapsed == result.primary_window.local_elapsed
    assert result.primary_window.end_at_exclusive == datetime(2026, 9, 8, 12, 30, tzinfo=SHANGHAI)


def test_month_end_current_to_date_is_typed_unavailable_when_prior_month_is_shorter() -> None:
    with pytest.raises(ReportPeriodUnavailableError) as captured:
        resolve_report_period(
            granularity="month",
            period_mode="current_to_date",
            as_of=datetime(2025, 3, 31, 23, 59, tzinfo=SHANGHAI),
            timezone="Asia/Shanghai",
        )

    assert captured.value.code == REPORT_CURRENT_TO_DATE_COMPARISON_UNAVAILABLE


@pytest.mark.parametrize(
    ("granularity", "anchor", "expected_start", "expected_end"),
    (
        ("day", date(2024, 2, 29), date(2024, 2, 29), date(2024, 3, 1)),
        ("week", date(2026, 1, 1), date(2025, 12, 29), date(2026, 1, 5)),
        ("month", date(2024, 2, 29), date(2024, 2, 1), date(2024, 3, 1)),
    ),
)
def test_explicit_exact_day_week_and_month_use_natural_boundaries(
    granularity: str,
    anchor: date,
    expected_start: date,
    expected_end: date,
) -> None:
    result = resolve_report_period(
        granularity=granularity,
        period_mode="exact",
        as_of=datetime(2026, 9, 8, tzinfo=UTC),
        timezone="Asia/Shanghai",
        exact_date=anchor,
    )

    assert result.primary_window.start_at.date() == expected_start
    assert result.primary_window.end_at_exclusive.date() == expected_end


def test_completed_month_defaults_across_year_end() -> None:
    result = resolve_report_period(
        granularity="month",
        period_mode="completed",
        as_of=datetime(2026, 1, 15, tzinfo=SHANGHAI),
        timezone="Asia/Shanghai",
    )

    assert result.primary_window.start_at == datetime(2025, 12, 1, tzinfo=SHANGHAI)
    assert result.primary_window.end_at_exclusive == datetime(2026, 1, 1, tzinfo=SHANGHAI)
    assert result.comparison_window.start_at == datetime(2025, 11, 1, tzinfo=SHANGHAI)


def test_daylight_saving_current_to_date_preserves_local_progress() -> None:
    new_york = ZoneInfo("America/New_York")
    completed = resolve_report_period(
        granularity="day",
        period_mode="completed",
        as_of=datetime(2026, 3, 9, 12, tzinfo=new_york),
        timezone="America/New_York",
    )
    current = resolve_report_period(
        granularity="day",
        period_mode="current_to_date",
        as_of=datetime(2026, 3, 8, 12, tzinfo=new_york),
        timezone="America/New_York",
    )

    assert completed.primary_window.elapsed == timedelta(hours=23)
    assert completed.primary_window.start_at.utcoffset() == timedelta(hours=-5)
    assert completed.primary_window.end_at_exclusive.utcoffset() == timedelta(hours=-4)
    assert current.primary_window.elapsed == timedelta(hours=11)
    assert current.primary_window.local_elapsed == timedelta(hours=12)
    assert current.comparison_window.start_at == datetime(2026, 3, 7, tzinfo=new_york)
    assert current.comparison_window.end_at_exclusive == datetime(2026, 3, 7, 12, tzinfo=new_york)
    assert current.comparison_window.local_elapsed == timedelta(hours=12)
    assert current.comparison_window.elapsed == timedelta(hours=12)


@pytest.mark.parametrize(
    "as_of",
    (
        datetime(2026, 3, 9, 2, 30, tzinfo=ZoneInfo("America/New_York")),
        datetime(2026, 11, 2, 1, 30, tzinfo=ZoneInfo("America/New_York")),
    ),
)
def test_current_to_date_is_typed_unavailable_for_invalid_prior_local_boundary(
    as_of: datetime,
) -> None:
    with pytest.raises(ReportPeriodUnavailableError) as captured:
        resolve_report_period(
            granularity="day",
            period_mode="current_to_date",
            as_of=as_of,
            timezone="America/New_York",
        )

    assert captured.value.code == REPORT_CURRENT_TO_DATE_COMPARISON_UNAVAILABLE


def test_organization_timezone_controls_date_when_server_timezone_differs() -> None:
    result = resolve_report_period(
        granularity="day",
        period_mode="completed",
        as_of=datetime(2026, 9, 7, 16, 30, tzinfo=UTC),
        timezone="Asia/Shanghai",
    )

    assert result.primary_window.start_at == datetime(2026, 9, 7, tzinfo=SHANGHAI)
    assert result.primary_window.end_at_exclusive == datetime(2026, 9, 8, tzinfo=SHANGHAI)


def test_policy_requires_explicit_aware_and_unambiguous_inputs() -> None:
    policy = ReportPeriodPolicy()
    with pytest.raises(ValueError, match="timezone-aware"):
        policy.resolve(
            granularity="day",
            period_mode="completed",
            as_of=datetime(2026, 9, 8),
            timezone="Asia/Shanghai",
        )
    with pytest.raises(ValueError, match="requires exact_date"):
        policy.resolve(
            granularity="day",
            period_mode="exact",
            as_of=datetime(2026, 9, 8, tzinfo=UTC),
            timezone="Asia/Shanghai",
        )
    with pytest.raises(ValueError, match="accepted only"):
        policy.resolve(
            granularity="day",
            period_mode="completed",
            as_of=datetime(2026, 9, 8, tzinfo=UTC),
            timezone="Asia/Shanghai",
            exact_date=date(2026, 9, 1),
        )
    with pytest.raises(ValueError, match="positive elapsed"):
        policy.resolve(
            granularity="day",
            period_mode="current_to_date",
            as_of=datetime(2026, 9, 8, tzinfo=SHANGHAI),
            timezone="Asia/Shanghai",
        )


def test_result_contract_is_frozen_and_rejects_naive_or_overlapping_windows() -> None:
    result = resolve_report_period(
        granularity="day",
        period_mode="current_to_date",
        as_of=datetime(2026, 9, 8, 12, tzinfo=SHANGHAI),
        timezone="Asia/Shanghai",
    )
    with pytest.raises(ValidationError):
        result.primary_window.start_at = datetime(2026, 9, 8, 1, tzinfo=SHANGHAI)

    payload = result.model_dump()
    payload["comparison_window"] = payload["primary_window"]
    with pytest.raises(ValidationError, match="cannot overlap"):
        ReportPeriodPolicyResult.model_validate(payload)

    payload = result.model_dump()
    payload["primary_window"]["start_at"] = result.primary_window.start_at.astimezone(
        timezone(timedelta(hours=8))
    )
    with pytest.raises(ValidationError, match="timezone mismatch"):
        ReportPeriodPolicyResult.model_validate(payload)

    payload = result.model_dump()
    payload["comparison_window"] = {
        "start_at": datetime(2026, 9, 7, 12, tzinfo=SHANGHAI),
        "end_at_exclusive": datetime(2026, 9, 8, tzinfo=SHANGHAI),
    }
    with pytest.raises(ValidationError, match="prior natural period"):
        ReportPeriodPolicyResult.model_validate(payload)
