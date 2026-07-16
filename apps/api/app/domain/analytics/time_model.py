"""Single-source time contracts and deterministic Chinese period parsing."""

from __future__ import annotations

import calendar
import re
from datetime import date
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, model_validator

ANALYTICS_TIMEZONE = "Asia/Shanghai"


class TimeRange(BaseModel):
    period_type: Literal["day", "week", "month", "quarter", "half_year", "year", "custom"]
    start: date
    end: date
    timezone: Literal["Asia/Shanghai"] = ANALYTICS_TIMEZONE

    @model_validator(mode="after")
    def _validate_range(self) -> "TimeRange":
        if self.end < self.start:
            raise ValueError("time range end must not precede start")
        return self


class ComparisonType(str, Enum):
    none = "none"
    previous_period = "previous_period"
    yoy = "yoy"
    mom = "mom"
    explicit_period = "explicit_period"


class TimeGranularity(str, Enum):
    day = "day"
    week = "week"
    month = "month"
    quarter = "quarter"
    year = "year"


class TimeResolution(BaseModel):
    """Resolved time intent; missing fields force clarification upstream."""

    time_range: TimeRange | None = None
    comparison_time_range: TimeRange | None = None
    granularity: TimeGranularity | None = None
    missing_slots: list[Literal["year", "time_range"]] = Field(default_factory=list)


_YEAR_RE = re.compile(r"((?:19|20)\d{2})\s*年?")
_FULL_DATE_RANGE_RE = re.compile(
    r"((?:19|20)\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日?\s*"
    r"(?:到|至|[-~])\s*"
    r"((?:19|20)\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日?"
)
_YEAR_RANGE_RE = re.compile(r"((?:19|20)\d{2})\s*年?\s*(?:到|至|[-~])\s*((?:19|20)\d{2})\s*年?")
_QUARTER_RE = re.compile(
    r"((?:19|20)\d{2})\s*年?\s*(?:第\s*)?([一二三四1-4])\s*(?:季度|季)|"
    r"((?:19|20)\d{2})\s*年?\s*[Qq]\s*([1-4])"
)
_MONTH_RE = re.compile(
    r"((?:19|20)\d{2})\s*年\s*([一二三四五六七八九十]{1,3}|1[0-2]|0?[1-9])\s*(?:月|月份)"
)
_HALF_YEAR_RE = re.compile(r"((?:19|20)\d{2})\s*年?\s*(上|下)\s*半(?:年|年度)")
_RECENT_MONTHS_RE = re.compile(r"(?:最近|近)\s*(\d{1,2})\s*个?月")

_CHINESE_MONTHS = {
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "十": 10,
    "十一": 11,
    "十二": 12,
}
_QUARTERS = {"一": 1, "二": 2, "三": 3, "四": 4}


def resolve_time_expression(text: str, *, reference_date: date) -> TimeResolution:
    """Parse only approved deterministic period forms.

    The reference date is the governed source cutoff, never wall-clock today.
    """

    normalized = text.strip()
    granularity = _requested_granularity(normalized)

    full_range = _FULL_DATE_RANGE_RE.search(normalized)
    if full_range:
        start = _safe_date(*(int(full_range.group(index)) for index in (1, 2, 3)))
        end = _safe_date(*(int(full_range.group(index)) for index in (4, 5, 6)))
        if end < start:
            start, end = end, start
        return TimeResolution(
            time_range=TimeRange(period_type="custom", start=start, end=end),
            granularity=granularity,
        )

    years = [int(value) for value in _YEAR_RE.findall(normalized)]
    if _is_explicit_comparison(normalized) and len(years) >= 2:
        previous_year, current_year = years[0], years[1]
        return TimeResolution(
            time_range=_year_range(current_year),
            comparison_time_range=_year_range(previous_year),
            granularity=granularity,
        )

    year_range = _YEAR_RANGE_RE.search(normalized)
    if year_range:
        start_year, end_year = (int(year_range.group(1)), int(year_range.group(2)))
        if end_year < start_year:
            start_year, end_year = end_year, start_year
        return TimeResolution(
            time_range=TimeRange(
                period_type="custom",
                start=date(start_year, 1, 1),
                end=date(end_year, 12, 31),
            ),
            granularity=granularity,
        )

    quarter = _QUARTER_RE.search(normalized)
    if quarter:
        year = int(quarter.group(1) or quarter.group(3))
        raw_quarter = quarter.group(2) or quarter.group(4)
        quarter_number = int(raw_quarter) if raw_quarter.isdigit() else _QUARTERS[raw_quarter]
        start_month = (quarter_number - 1) * 3 + 1
        return TimeResolution(
            time_range=TimeRange(
                period_type="quarter",
                start=date(year, start_month, 1),
                end=date(year, start_month + 2, calendar.monthrange(year, start_month + 2)[1]),
            ),
            granularity=granularity,
        )
    if (
        any(token in normalized for token in ("季度", "q1", "q2", "q3", "q4"))
        and "本季度" not in normalized
        and not years
    ):
        return TimeResolution(granularity=granularity, missing_slots=["year"])

    half_year = _HALF_YEAR_RE.search(normalized)
    if half_year:
        year = int(half_year.group(1))
        is_first = half_year.group(2) == "上"
        return TimeResolution(
            time_range=TimeRange(
                period_type="half_year",
                start=date(year, 1 if is_first else 7, 1),
                end=date(year, 6, 30) if is_first else date(year, 12, 31),
            ),
            granularity=granularity,
        )

    month = _MONTH_RE.search(normalized)
    if month:
        year = int(month.group(1))
        raw_month = month.group(2)
        month_number = int(raw_month) if raw_month.isdigit() else _CHINESE_MONTHS[raw_month]
        return TimeResolution(
            time_range=TimeRange(
                period_type="month",
                start=date(year, month_number, 1),
                end=date(year, month_number, calendar.monthrange(year, month_number)[1]),
            ),
            granularity=granularity,
        )

    recent_months = _RECENT_MONTHS_RE.search(normalized)
    if recent_months:
        count = max(1, min(int(recent_months.group(1)), 120))
        start = _shift_month(reference_date.replace(day=1), -(count - 1))
        return TimeResolution(
            time_range=TimeRange(period_type="custom", start=start, end=reference_date),
            granularity=granularity or TimeGranularity.month,
        )

    if "本月" in normalized:
        return TimeResolution(
            time_range=TimeRange(
                period_type="month",
                start=reference_date.replace(day=1),
                end=reference_date,
            ),
            granularity=granularity,
        )
    if "本季度" in normalized:
        start_month = ((reference_date.month - 1) // 3) * 3 + 1
        return TimeResolution(
            time_range=TimeRange(
                period_type="quarter",
                start=date(reference_date.year, start_month, 1),
                end=reference_date,
            ),
            granularity=granularity,
        )
    if any(token in normalized for token in ("今年", "本年")):
        return TimeResolution(
            time_range=TimeRange(
                period_type="year",
                start=date(reference_date.year, 1, 1),
                end=reference_date,
            ),
            granularity=granularity,
        )

    if years:
        return TimeResolution(time_range=_year_range(years[0]), granularity=granularity)

    return TimeResolution(granularity=granularity, missing_slots=["time_range"])


def _requested_granularity(text: str) -> TimeGranularity | None:
    if any(token in text for token in ("按月", "逐月", "每月", "各月", "月度")):
        return TimeGranularity.month
    if any(
        token in text
        for token in ("按季度", "按季", "逐季", "每季度", "各季度", "季度趋势", "季度走势")
    ):
        return TimeGranularity.quarter
    if any(token in text for token in ("按年", "逐年", "每年", "年度趋势", "年度走势")):
        return TimeGranularity.year
    return None


def _is_explicit_comparison(text: str) -> bool:
    return any(token in text for token in ("对比", "比较", "相比", "两年")) and not any(
        token in text for token in ("同比", "环比")
    )


def _year_range(year: int) -> TimeRange:
    return TimeRange(period_type="year", start=date(year, 1, 1), end=date(year, 12, 31))


def _safe_date(year: int, month: int, day: int) -> date:
    if not 1 <= month <= 12:
        raise ValueError("month must be between 1 and 12")
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def _shift_month(value: date, months: int) -> date:
    absolute_month = value.year * 12 + value.month - 1 + months
    target_year, month_index = divmod(absolute_month, 12)
    target_month = month_index + 1
    target_day = min(value.day, calendar.monthrange(target_year, target_month)[1])
    return date(target_year, target_month, target_day)
