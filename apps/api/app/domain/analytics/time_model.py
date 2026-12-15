"""Single-source time contracts and deterministic Chinese period parsing."""

from __future__ import annotations

import calendar
import re
from datetime import date, timedelta
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.domain.query_routing.lf_metric_intent import calendar_half_comparison_year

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
_TWO_DIGIT_YEAR_RE = re.compile(r"(?<![\d第近前满])(?<!过去)(?<!最近)(\d{2})\s*年(?!\d)")


def _normalize_two_digit_years(text: str) -> str:
    """Expand explicit two-digit Chinese years (e.g. 24年 -> 2024年) deterministically."""

    def _replace(match: re.Match[str]) -> str:
        yy = int(match.group(1))
        year = 2000 + yy if yy < 70 else 1900 + yy
        return f"{year}年"

    return _TWO_DIGIT_YEAR_RE.sub(_replace, text)


_FULL_DATE_RANGE_RE = re.compile(
    r"((?:19|20)\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日?\s*"
    r"(?:到|至|[-~])\s*"
    r"((?:19|20)\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日?"
)
_ISO_DATE_RE = re.compile(r"(?<!\d)((?:19|20)\d{2})[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)")
_ISO_DATE_RANGE_RE = re.compile(
    _ISO_DATE_RE.pattern + r"\s*(?:到|至|[-~])\s*" + _ISO_DATE_RE.pattern
)
_CHINESE_DATE_RE = re.compile(r"((?:19|20)\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*(?:日|号)?")
_MONTH_DAY_RE = re.compile(r"(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*(?:日|号)")
_SAME_MONTH_DATE_RANGE_RE = re.compile(
    r"(?:(?P<year>(?:19|20)\d{2})\s*年\s*)?"
    r"(?P<month>\d{1,2})\s*月\s*"
    r"(?P<start_day>\d{1,2})\s*(?:日|号)?\s*"
    r"(?:到|至|-|~|—|–)\s*"
    r"(?P<end_day>\d{1,2})\s*(?:日|号)?"
)
_SAME_YEAR_DATE_RANGE_RE = re.compile(
    r"((?:19|20)\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*(?:日|号)?\s*"
    r"(?:到|至|[-~])\s*"
    r"(\d{1,2})\s*月\s*(\d{1,2})\s*(?:日|号)?"
)
_EXPLICIT_MONTH_RANGE_RE = re.compile(
    r"(?P<start_year>(?:19|20)\d{2})\s*年\s*"
    r"(?P<start_month>[一二三四五六七八九十]{1,3}|1[0-2]|0?[1-9])\s*(?:月|月份)\s*"
    r"(?:和|与|及|、|到|至|-|~|—|–)\s*"
    r"(?:(?P<end_year>(?:19|20)\d{2})\s*年\s*)?"
    r"(?P<end_month>[一二三四五六七八九十]{1,3}|1[0-2]|0?[1-9])\s*(?:月|月份)"
)
_YEAR_PREFIX_MONTHS_RE = re.compile(
    r"((?:19|20)\d{2})\s*年(?:的)?\s*前\s*([一二两三四五六七八九十\d]{1,3})\s*个?\s*月"
)
_YEAR_RANGE_RE = re.compile(r"((?:19|20)\d{2})\s*年?\s*(?:到|至|[-~])\s*((?:19|20)\d{2})\s*年?")
_QUARTER_RE = re.compile(
    r"((?:19|20)\d{2})?\s*年?\s*(?:第\s*)?([一二三四1-4])\s*(?:季度|季)|"
    r"((?:19|20)\d{2})\s*年?\s*[Qq]\s*([1-4])"
)
_MONTH_RE = re.compile(
    r"(?:((?:19|20)\d{2})\s*年\s*)?([一二三四五六七八九十]{1,3}|1[0-2]|0?[1-9])\s*(?:月份|月)"
)
_HALF_YEAR_RE = re.compile(r"((?:19|20)\d{2})?\s*年?\s*(上|下)\s*半(?:年|年度)")
_RECENT_MONTHS_RE = re.compile(r"(?:最近|近)\s*(\d{1,2})\s*个?月")
_RELATIVE_COUNT_RE = re.compile(
    r"(?:最近|近|过去)\s*([一二三四五六七八九十百\d]{1,4})\s*个?\s*(天|日|周|月|年)"
)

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
_CHINESE_NUMBERS = {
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
_RELATIVE_PERIOD_TOKENS = (
    "今天",
    "昨天",
    "前天",
    "本周",
    "上周",
    "本月",
    "上月",
    "上个月",
    "本季度",
    "上季度",
    "今年",
    "本年",
    "去年",
    "前年",
    "去年同期",
)


def resolve_time_expression(
    text: str,
    *,
    reference_date: date,
    compact_same_year_ranges: bool = False,
    relative_periods: bool = False,
    unscoped_month_year: int | None = None,
) -> TimeResolution:
    """Parse only approved deterministic period forms.

    Query Routing supplies the trusted request timestamp in the declared
    timezone. Offline/legacy callers supply their explicit reference date;
    the parser never reads a wall clock or changes data coverage.
    """

    normalized = _normalize_two_digit_years(text.strip())
    if relative_periods:
        normalized = re.sub(
            r"(今年|本年|去年|前年)(?=\s*(?:第?[一二三四1-4]\s*季|[上下]\s*半年|"
            r"(?:1[0-2]|0?[1-9]|[一二三四五六七八九十]{1,3})\s*月))",
            lambda m: (
                f"{reference_date.year + {'今年': 0, '本年': 0, '去年': -1, '前年': -2}[m[1]]}年"
            ),
            normalized,
        )
    # Expand an elided unit, not a comparison: 第一至第二季度 is one continuous range.
    normalized = re.sub(
        r"(第?[一二三四1-4])\s*(至|到)\s*(第?[一二三四1-4]\s*季度)", r"\1季度\2\3", normalized
    )
    granularity = _requested_granularity(normalized)

    full_range = _FULL_DATE_RANGE_RE.search(normalized) or _ISO_DATE_RANGE_RE.search(normalized)
    if full_range:
        start = _safe_date(*(int(full_range.group(index)) for index in (1, 2, 3)))
        end = _safe_date(*(int(full_range.group(index)) for index in (4, 5, 6)))
        if end < start:
            start, end = end, start
        return TimeResolution(
            time_range=TimeRange(period_type="custom", start=start, end=end),
            granularity=granularity,
        )

    same_year_range = _SAME_YEAR_DATE_RANGE_RE.search(normalized)
    if same_year_range and compact_same_year_ranges:
        year = int(same_year_range.group(1))
        start = _safe_date(year, int(same_year_range.group(2)), int(same_year_range.group(3)))
        end = _safe_date(year, int(same_year_range.group(4)), int(same_year_range.group(5)))
        if end < start:
            start, end = end, start
        return TimeResolution(
            time_range=TimeRange(period_type="custom", start=start, end=end),
            granularity=granularity,
        )
    if same_year_range:
        # Fail closed while the capability is disabled. Falling through to the
        # generic year parser would silently widen 03-05..03-10 to all of 2020.
        return TimeResolution(granularity=granularity, missing_slots=["time_range"])

    same_month_range = _SAME_MONTH_DATE_RANGE_RE.search(normalized)
    if same_month_range and compact_same_year_ranges:
        year = int(same_month_range.group("year") or reference_date.year)
        month = int(same_month_range.group("month"))
        start = _safe_date(year, month, int(same_month_range.group("start_day")))
        end = _safe_date(year, month, int(same_month_range.group("end_day")))
        if end < start:
            start, end = end, start
        return TimeResolution(
            time_range=TimeRange(period_type="custom", start=start, end=end),
            granularity=granularity,
        )
    if same_month_range:
        # Do not degrade the first month/day token to a single-day query while
        # the compact-range capability is disabled.
        return TimeResolution(granularity=granularity, missing_slots=["time_range"])

    explicit_month_range = _EXPLICIT_MONTH_RANGE_RE.search(normalized)
    if explicit_month_range and compact_same_year_ranges:
        start_year = int(explicit_month_range.group("start_year"))
        end_year = int(explicit_month_range.group("end_year") or start_year)
        start_month = _parse_month(explicit_month_range.group("start_month"))
        end_month = _parse_month(explicit_month_range.group("end_month"))
        start = date(start_year, start_month, 1)
        end = date(end_year, end_month, calendar.monthrange(end_year, end_month)[1])
        if end < start:
            start, end = (
                date(end_year, end_month, 1),
                date(start_year, start_month, calendar.monthrange(start_year, start_month)[1]),
            )
        return TimeResolution(
            time_range=TimeRange(period_type="custom", start=start, end=end),
            granularity=granularity or TimeGranularity.month,
        )
    if explicit_month_range:
        # Never widen two explicit calendar months to a year or one month when
        # the existing compact-range capability is disabled.
        return TimeResolution(granularity=granularity, missing_slots=["time_range"])

    explicit_date = _ISO_DATE_RE.search(normalized) or _CHINESE_DATE_RE.search(normalized)
    if explicit_date:
        target = _safe_date(
            int(explicit_date.group(1)),
            int(explicit_date.group(2)),
            int(explicit_date.group(3)),
        )
        return TimeResolution(
            time_range=TimeRange(period_type="day", start=target, end=target),
            granularity=granularity,
        )

    month_day = _MONTH_DAY_RE.search(normalized)
    if month_day:
        target = _safe_date(
            reference_date.year,
            int(month_day.group(1)),
            int(month_day.group(2)),
        )
        return TimeResolution(
            time_range=TimeRange(period_type="day", start=target, end=target),
            granularity=granularity,
        )

    years = [int(value) for value in _YEAR_RE.findall(normalized)]
    half_comparison_year = calendar_half_comparison_year(normalized)
    if half_comparison_year is not None:
        return TimeResolution(
            time_range=_year_range(half_comparison_year), granularity=TimeGranularity.month
        )
    paired = _paired_calendar_periods(normalized, granularity)
    if paired is not None:
        return paired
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
        if not (quarter.group(1) or quarter.group(3)):
            return TimeResolution(granularity=granularity, missing_slots=["year"])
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

    if relative_periods:
        relative = _resolve_relative_period(
            normalized,
            reference_date=reference_date,
            granularity=granularity,
        )
        if relative is not None:
            return relative

    if (
        any(token in normalized for token in ("季度", "q1", "q2", "q3", "q4"))
        and "本季度" not in normalized
        and not years
    ):
        return TimeResolution(granularity=granularity, missing_slots=["year"])

    half_year = _HALF_YEAR_RE.search(normalized)
    if half_year:
        if half_year.group(1) is None:
            return TimeResolution(granularity=granularity, missing_slots=["year"])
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

    prefix_months = _YEAR_PREFIX_MONTHS_RE.search(normalized)
    if prefix_months:
        year = int(prefix_months[1])
        count_text = prefix_months[2]
        count = (
            int(count_text)
            if count_text.isdigit()
            else _CHINESE_NUMBERS.get(count_text.replace("两", "二"), 0)
        )
        if len(years) != 1 or not 1 <= count <= 12:
            return TimeResolution(granularity=granularity, missing_slots=["time_range"])
        return TimeResolution(
            time_range=TimeRange(
                period_type="custom", start=date(year, 1, 1), end=_calendar_month(year, count).end
            ),
            granularity=granularity,
        )

    month = _MONTH_RE.search(normalized)
    if month:
        if month.group(1) is None and (
            unscoped_month_year is None or years or len(list(_MONTH_RE.finditer(normalized))) != 1
        ):
            return TimeResolution(granularity=granularity, missing_slots=["time_range"])
        year = int(month.group(1) or unscoped_month_year)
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


def _paired_calendar_periods(
    text: str, granularity: TimeGranularity | None
) -> TimeResolution | None:
    for pattern in (_QUARTER_RE, _HALF_YEAR_RE):
        matches = list(pattern.finditer(text))
        if len(matches) < 2:
            continue
        if len(matches) != 2:
            return TimeResolution(granularity=granularity, missing_slots=["time_range"])
        first, second = matches
        first_year = first.group(1) or (first.group(3) if pattern is _QUARTER_RE else None)
        second_year = second.group(1) or (second.group(3) if pattern is _QUARTER_RE else None)
        if first_year is None:
            return TimeResolution(granularity=granularity, missing_slots=["year"])
        periods = []
        for match, year in ((first, int(first_year)), (second, int(second_year or first_year))):
            if pattern is _QUARTER_RE:
                value = match.group(2) or match.group(4)
                quarter = int(value) if value.isdigit() else _QUARTERS[value]
                periods.append(_calendar_quarter(year, (quarter - 1) * 3 + 1))
            else:
                periods.append(
                    TimeRange(
                        period_type="half_year",
                        start=date(year, 1 if match[2] == "上" else 7, 1),
                        end=date(year, 6, 30) if match[2] == "上" else date(year, 12, 31),
                    )
                )
        between = text[first.end() : second.start()].strip()
        if re.fullmatch(r"(?:至|到|[-~—–])", between):
            return TimeResolution(
                time_range=TimeRange(
                    period_type="custom",
                    start=min(p.start for p in periods),
                    end=max(p.end for p in periods),
                ),
                granularity=granularity,
            )
        if not any(
            word in text for word in ("比较", "对比", "相比", "同比", "环比", "主期", "基期")
        ):
            return TimeResolution(granularity=granularity, missing_slots=["time_range"])
        # Explicit roles/前置“与…相比” outrank surface order; never sort calendar years.
        baseline_first = bool(
            re.search(r"(?:为|作为)基期", between)
            or re.search(r"基期[为是：:\s]*$", text[: first.start()])
            or re.search(r"(?:与|相比于|相对于)\s*$", text[: first.start()])
        )
        primary, baseline = reversed(periods) if baseline_first else periods
        return TimeResolution(
            time_range=primary, comparison_time_range=baseline, granularity=granularity
        )
    return None


def contains_unscoped_month(text: str) -> bool:
    """Use the time parser's month grammar to protect a partial period on resume."""
    match = _MONTH_RE.search(text)
    return match is not None and match.group(1) is None


def named_calendar_month_start(text: str, reference_date: date) -> date | None:
    """Distinguish a missing month from an explicit month that lacks a year."""
    normalized = _normalize_two_digit_years(text)
    matches = list(_MONTH_RE.finditer(normalized))
    if not matches:
        return None
    if len(matches) != 1:
        raise ValueError("multiple named report months")
    match = matches[0]
    if not match[2].isdigit() and match[2] not in _CHINESE_MONTHS:
        raise ValueError("invalid named month")
    relative_year = re.search(r"(今年|本年|去年|前年)$", normalized[: match.start()])
    expression = (relative_year[1] if relative_year else "") + match[0]
    month = resolve_time_expression(
        expression, reference_date=reference_date, relative_periods=True
    )
    if month.time_range is None or month.time_range.period_type != "month":
        raise ValueError("named report month requires a year")
    return month.time_range.start


_CALENDAR_YEAR_TEXT_RE = re.compile(r"(?<![A-Za-z0-9])(?:19|20)\d{2}\s*年(?:度|全年|整年)?")
_CALENDAR_PERIOD_PATTERNS = (
    _FULL_DATE_RANGE_RE,
    _ISO_DATE_RANGE_RE,
    _SAME_YEAR_DATE_RANGE_RE,
    _SAME_MONTH_DATE_RANGE_RE,
    _EXPLICIT_MONTH_RANGE_RE,
    _YEAR_PREFIX_MONTHS_RE,
    _YEAR_RANGE_RE,
    _CHINESE_DATE_RE,
    _ISO_DATE_RE,
    _QUARTER_RE,
    _HALF_YEAR_RE,
    _MONTH_RE,
    _CALENDAR_YEAR_TEXT_RE,
)


def replace_calendar_period_reply(reply: str, previous: str | None) -> tuple[bool, str | None]:
    """Replace one unambiguous calendar expression in a user-authored task."""
    # A bare year already has a distinct edit meaning (change year, retain month).
    if (
        _YEAR_RE.fullmatch(reply)
        or not re.match(r"(?:19|20)\d{2}", reply)
        or not any(pattern.fullmatch(reply) for pattern in _CALENDAR_PERIOD_PATTERNS)
    ):
        return False, None
    if not previous or contains_relative_period_expression(previous):
        return True, None
    spans = [
        match.span()
        for pattern in _CALENDAR_PERIOD_PATTERNS
        for match in pattern.finditer(previous)
    ]
    # Nested month/year spans belong to the same period. Disjoint spans are ambiguous.
    if not spans:
        return True, None
    start = min(left for left, _ in spans)
    end = max(right for _, right in spans)
    if (start, end) not in spans:
        return True, None
    return True, previous[:start] + reply + previous[end:]


def incomplete_month_expression(text: str) -> str | None:
    """Recognize a whole month reply without inventing its missing year."""
    value = text.strip()
    match = _MONTH_RE.fullmatch(value)
    return value if match is not None and match.group(1) is None else None


def complete_month_expression(partial: str, reply: str) -> str:
    """Combine only an explicit year reply with a previously supplied month."""
    year = _YEAR_RE.fullmatch(reply.strip())
    if year is not None and incomplete_month_expression(partial) is not None:
        return f"{year.group(1)}年{partial}"
    return reply


def complete_time_expression(partial: str, reply: str) -> str:
    """Complete one unscoped period with an explicit year, using the parser's grammar."""
    year = _YEAR_RE.fullmatch(_normalize_two_digit_years(reply.strip()))
    if year is None:
        return reply
    matches = [
        match
        for pattern in (_MONTH_RE, _QUARTER_RE, _HALF_YEAR_RE)
        for match in pattern.finditer(partial)
        if _YEAR_RE.search(match.group()) is None
    ]
    if not matches:
        return reply
    if len(matches) != 1:
        return partial  # Ambiguous periods stay unresolved instead of dropping a condition.
    return f"{year.group(1)}年{matches[0].group().strip()}"


def contains_relative_period_expression(text: str) -> bool:
    normalized = _normalize_two_digit_years(text.strip())
    return any(token in normalized for token in _RELATIVE_PERIOD_TOKENS) or bool(
        _RELATIVE_COUNT_RE.search(normalized)
    )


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


def _parse_month(value: str) -> int:
    return int(value) if value.isdigit() else _CHINESE_MONTHS[value]


def _resolve_relative_period(
    text: str,
    *,
    reference_date: date,
    granularity: TimeGranularity | None,
) -> TimeResolution | None:
    """Resolve approved relative periods against a domain-governed reference."""

    if "去年同期" in text:
        shifted_end = _shift_year(reference_date, -1)
        previous = TimeRange(
            period_type="custom",
            start=date(shifted_end.year, 1, 1),
            end=shifted_end,
        )
        if any(token in text for token in ("今年", "本年", "同比", "对比", "比较")):
            return TimeResolution(
                time_range=TimeRange(
                    period_type="custom",
                    start=date(reference_date.year, 1, 1),
                    end=reference_date,
                ),
                comparison_time_range=previous,
                granularity=granularity,
            )
        return TimeResolution(time_range=previous, granularity=granularity)

    if _is_explicit_comparison(text):
        if "前年" in text and "去年" in text:
            return TimeResolution(
                time_range=_year_range(reference_date.year - 1),
                comparison_time_range=_year_range(reference_date.year - 2),
                granularity=granularity,
            )
        if "去年" in text and any(token in text for token in ("今年", "本年")):
            return TimeResolution(
                time_range=TimeRange(
                    period_type="year",
                    start=date(reference_date.year, 1, 1),
                    end=reference_date,
                ),
                comparison_time_range=_year_range(reference_date.year - 1),
                granularity=granularity,
            )
    if "前年" in text:
        return TimeResolution(
            time_range=_year_range(reference_date.year - 2),
            granularity=granularity,
        )
    if "去年" in text:
        return TimeResolution(
            time_range=_year_range(reference_date.year - 1),
            granularity=granularity,
        )
    if any(token in text for token in ("今年", "本年")):
        return TimeResolution(
            time_range=TimeRange(
                period_type="year",
                start=date(reference_date.year, 1, 1),
                end=reference_date,
            ),
            granularity=granularity,
        )

    if any(token in text for token in ("上个月", "上月")):
        previous_month = _shift_month(reference_date.replace(day=1), -1)
        return TimeResolution(
            time_range=_calendar_month(previous_month.year, previous_month.month),
            granularity=granularity,
        )
    if "本月" in text:
        return TimeResolution(
            time_range=TimeRange(
                period_type="month",
                start=reference_date.replace(day=1),
                end=reference_date,
            ),
            granularity=granularity,
        )

    if "上季度" in text:
        current_start_month = ((reference_date.month - 1) // 3) * 3 + 1
        previous_anchor = _shift_month(date(reference_date.year, current_start_month, 1), -1)
        return TimeResolution(
            time_range=_calendar_quarter(previous_anchor.year, previous_anchor.month),
            granularity=granularity,
        )
    if "本季度" in text:
        start_month = ((reference_date.month - 1) // 3) * 3 + 1
        return TimeResolution(
            time_range=TimeRange(
                period_type="quarter",
                start=date(reference_date.year, start_month, 1),
                end=reference_date,
            ),
            granularity=granularity,
        )

    if "上周" in text:
        current_week_start = reference_date - timedelta(days=reference_date.weekday())
        start = current_week_start - timedelta(days=7)
        return TimeResolution(
            time_range=TimeRange(period_type="week", start=start, end=start + timedelta(days=6)),
            granularity=granularity,
        )
    if "本周" in text:
        return TimeResolution(
            time_range=TimeRange(
                period_type="week",
                start=reference_date - timedelta(days=reference_date.weekday()),
                end=reference_date,
            ),
            granularity=granularity,
        )
    if "前天" in text:
        target = reference_date - timedelta(days=2)
        return TimeResolution(
            time_range=TimeRange(period_type="day", start=target, end=target),
            granularity=granularity,
        )
    if "昨天" in text:
        target = reference_date - timedelta(days=1)
        return TimeResolution(
            time_range=TimeRange(period_type="day", start=target, end=target),
            granularity=granularity,
        )
    if "今天" in text:
        return TimeResolution(
            time_range=TimeRange(period_type="day", start=reference_date, end=reference_date),
            granularity=granularity,
        )

    count_match = _RELATIVE_COUNT_RE.search(text)
    if count_match:
        count = max(1, min(_parse_positive_count(count_match.group(1)), 3660))
        unit = count_match.group(2)
        if unit in {"天", "日"}:
            start = reference_date - timedelta(days=count - 1)
            range_granularity = granularity or TimeGranularity.day
        elif unit == "周":
            start = reference_date - timedelta(days=count * 7 - 1)
            range_granularity = granularity or TimeGranularity.week
        elif unit == "月":
            count = min(count, 120)
            start = _shift_month(reference_date.replace(day=1), -(count - 1))
            range_granularity = granularity or TimeGranularity.month
        else:
            count = min(count, 20)
            start = date(reference_date.year - count + 1, 1, 1)
            range_granularity = granularity or TimeGranularity.year
        return TimeResolution(
            time_range=TimeRange(period_type="custom", start=start, end=reference_date),
            granularity=range_granularity,
        )
    return None


def _calendar_month(year: int, month: int) -> TimeRange:
    return TimeRange(
        period_type="month",
        start=date(year, month, 1),
        end=date(year, month, calendar.monthrange(year, month)[1]),
    )


def _calendar_quarter(year: int, month: int) -> TimeRange:
    start_month = ((month - 1) // 3) * 3 + 1
    end_month = start_month + 2
    return TimeRange(
        period_type="quarter",
        start=date(year, start_month, 1),
        end=date(year, end_month, calendar.monthrange(year, end_month)[1]),
    )


def _shift_year(value: date, years: int) -> date:
    target_year = value.year + years
    day = min(value.day, calendar.monthrange(target_year, value.month)[1])
    return date(target_year, value.month, day)


def _parse_positive_count(value: str) -> int:
    if value.isdigit():
        return int(value)
    if value in _CHINESE_NUMBERS:
        return _CHINESE_NUMBERS[value]
    if value.startswith("十") and len(value) == 2:
        return 10 + _CHINESE_NUMBERS[value[1]]
    if value.endswith("十") and len(value) == 2:
        return _CHINESE_NUMBERS[value[0]] * 10
    if "十" in value and len(value) == 3:
        tens, ones = value.split("十", 1)
        return _CHINESE_NUMBERS[tens] * 10 + _CHINESE_NUMBERS[ones]
    raise ValueError("unsupported relative period count")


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
