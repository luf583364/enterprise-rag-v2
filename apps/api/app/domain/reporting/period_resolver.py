"""Legacy inclusive-date resolution for the original six reporting periods.

New governed day/week/month reports use ``report_period_policy``. This module's
public API and inclusive-date behavior remain frozen for compatibility callers.
"""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel

from app.domain.analytics.time_model import ComparisonType, TimeRange

ReportPeriod = Literal["day", "week", "month", "quarter", "half_year", "year"]


class PeriodResolution(BaseModel):
    current: TimeRange
    comparison: TimeRange | None
    comparison_type: ComparisonType


def resolve_period(
    period_type: ReportPeriod,
    anchor_date: date,
    comparison_type: ComparisonType = ComparisonType.previous_period,
) -> PeriodResolution:
    """Resolve one report period; no clock, I/O or mutable state is consulted."""

    current = _current_range(period_type, anchor_date)
    comparison = _comparison_range(current, comparison_type)
    return PeriodResolution(
        current=current,
        comparison=comparison,
        comparison_type=comparison_type,
    )


def _current_range(period_type: ReportPeriod, anchor: date) -> TimeRange:
    if period_type == "day":
        start = end = anchor
    elif period_type == "week":
        start = anchor - timedelta(days=anchor.weekday())
        end = start + timedelta(days=6)
    elif period_type == "month":
        start = anchor.replace(day=1)
        end = anchor.replace(day=calendar.monthrange(anchor.year, anchor.month)[1])
    elif period_type == "quarter":
        first_month = ((anchor.month - 1) // 3) * 3 + 1
        start = date(anchor.year, first_month, 1)
        end_month = first_month + 2
        end = date(anchor.year, end_month, calendar.monthrange(anchor.year, end_month)[1])
    elif period_type == "half_year":
        first_month = 1 if anchor.month <= 6 else 7
        start = date(anchor.year, first_month, 1)
        end_month = first_month + 5
        end = date(anchor.year, end_month, calendar.monthrange(anchor.year, end_month)[1])
    else:
        start = date(anchor.year, 1, 1)
        end = date(anchor.year, 12, 31)
    return TimeRange(period_type=period_type, start=start, end=end)


def _comparison_range(current: TimeRange, comparison_type: ComparisonType) -> TimeRange | None:
    if comparison_type == ComparisonType.none:
        return None
    if comparison_type == ComparisonType.yoy:
        return TimeRange(
            period_type=current.period_type,
            start=_shift_year(current.start, -1),
            end=_shift_year(current.end, -1),
        )
    if comparison_type == ComparisonType.mom:
        return _current_range("month", _shift_month(current.start, -1))
    duration = (current.end - current.start).days + 1
    end = current.start - timedelta(days=1)
    start = end - timedelta(days=duration - 1)
    return TimeRange(period_type=current.period_type, start=start, end=end)


def _shift_year(value: date, years: int) -> date:
    target_year = value.year + years
    day = min(value.day, calendar.monthrange(target_year, value.month)[1])
    return date(target_year, value.month, day)


def _shift_month(value: date, months: int) -> date:
    absolute = value.year * 12 + value.month - 1 + months
    year, month_index = divmod(absolute, 12)
    month = month_index + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)
