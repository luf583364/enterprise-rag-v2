"""Single-source time contracts and deterministic Chinese period parsing."""

from __future__ import annotations

import calendar
import re
from datetime import date, timedelta
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.domain.query_routing.analysis_binding import strip_monthly_granularity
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


_AMOUNT_UNIT = r"(?:[万亿千百]?[元吨笔单]|[万亿]|%)"
_YEAR_RE = re.compile(rf"(?<!\d)((?:19|20)\d{{2}})(?!\d|\.\d|\s*{_AMOUNT_UNIT})\s*年?")
_TWO_DIGIT_YEAR_RE = re.compile(
    r"(?<![\d第近前满])(?<!过去)(?<!最近)(\d{2})\s*年(?=\d{1,2}\s*月|[1-4]\s*季|\D|$)"
)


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
_NUMERIC_PERIOD = re.compile(
    r"(?<!\d)((?:19|20)\d{2})\s*([./-])\s*(\d*)(?:([./-])(\d{1,2})(?!\d))?"
)


def _numeric_calendar_text(text: str) -> str | None:
    """Keep complete dates and year ranges intact. Never parse a broken month as a year."""
    parts = []
    offset = 0
    for match in _NUMERIC_PERIOD.finditer(text):
        year, separator, month, day_sep, day = match.groups()
        tail = text[match.end() :]
        if separator == "." and re.match(rf"\s*{_AMOUNT_UNIT}", tail):
            continue
        if separator == "-" and re.fullmatch(r"(?:19|20)\d{2}", month):
            continue
        if not re.fullmatch(r"0?[1-9]|1[0-2]", month) or tail.startswith(("/", ".")):
            return None
        if day:
            if (
                day_sep != separator
                or not 1 <= int(day) <= calendar.monthrange(int(year), int(month))[1]
            ):
                return None
            continue
        parts.extend((text[offset : match.start()], f"{year}年{month}月"))
        offset = match.end() + int(tail.startswith("月"))
    if not parts:
        return text
    result = "".join((*parts, text[offset:]))
    if _ISO_DATE_RE.search(result):
        return None
    return result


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
    r"(?P<start_month>[一二三四五六七八九十]{1,3}|1[0-2]|0?[1-9])\s*(?:月份?|(?=到|至|-|~|—|–))\s*"
    r"(?P<connector>和|与|及|、|到|至|-|~|—|–)\s*"
    r"(?:(?P<end_year>(?:19|20)\d{2})\s*年\s*)?"
    r"(?P<end_month>[一二三四五六七八九十]{1,3}|1[0-2]|0?[1-9])\s*月份?"
)
_MONTH_COUNT = r"(?:\d{1,3}|[一二两三四五六七八九]|[二三四五六七八九]?十[一二三四五六七八九]?)"
_YEAR_PREFIX_MONTHS_RE = re.compile(
    rf"((?:19|20)\d{{2}})\s*年(?:的)?\s*前\s*({_MONTH_COUNT})\s*个?\s*月"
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
_CLOSED_MONTH_COUNT = re.compile(
    rf"(?:最近|近|过去|往前数?)\s*({_MONTH_COUNT})\s*个?\s*"
    r"(?:完整|(?:已经?)?(?:结束|过完))的?\s*(?:自然)?月份?"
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


def _date_range(text: str) -> re.Match[str] | None:
    return (
        _FULL_DATE_RANGE_RE.search(text)
        or _ISO_DATE_RANGE_RE.search(text)
        or _SAME_YEAR_DATE_RANGE_RE.search(text)
        or _SAME_MONTH_DATE_RANGE_RE.search(text)
    )


def resolve_time_expression(
    text: str,
    *,
    reference_date: date,
    before_metric_mask: str | None = None,
    compact_same_year_ranges: bool = False,
    relative_periods: bool = False,
    unscoped_month_year: int | None = None,
    require_contiguous_months: bool = False,
    share_comparison_year: bool = False,
    comparison_requested: bool = False,
) -> TimeResolution:
    """Parse only approved deterministic period forms.

    Query Routing supplies the trusted request timestamp in the declared
    timezone. Offline/legacy callers supply their explicit reference date;
    the parser never reads a wall clock or changes data coverage.
    """

    normalized = _numeric_calendar_text(_normalize_two_digit_years(text.strip()))
    if normalized is None:
        return TimeResolution(missing_slots=["time_range"])
    if require_contiguous_months:
        # Validate adjacency before removing the metric. Otherwise the intervening
        # noun disappears and the next verb can look like a calendar operator.
        operands = (
            _numeric_calendar_text(_normalize_two_digit_years(before_metric_mask.strip()))
            if before_metric_mask is not None
            else normalized
        )
        if operands is None:
            return TimeResolution(missing_slots=["time_range"])
        if compact_same_year_ranges:
            reference = reference_date if relative_periods else None
            operands = _analysis_calendar_text(operands, reference)
            normalized = (
                _analysis_calendar_text(normalized, reference)
                if before_metric_mask is not None
                else operands
            )
        if _incomplete_calendar_operand(operands, compact=compact_same_year_ranges):
            return TimeResolution(missing_slots=["time_range"])
        if compact_same_year_ranges:
            window = _complete_month_window(operands, reference)
            if window is not None:
                return window
    if require_contiguous_months and compact_same_year_ranges:
        if not _BASELINE_ROLE.search(normalized):
            enumeration = _enumerated_months(normalized)
            if enumeration is not None:
                return enumeration
        if any(not 1 <= int(n) <= 12 for n in re.findall(r"年\s*(\d+)月", normalized)):
            return TimeResolution(missing_slots=["time_range"])
    elif relative_periods:
        normalized = re.sub(
            r"(今年|本年|去年|前年)(?=\s*(?:第?[一二三四1-4]\s*季|[上下]\s*半年|"
            r"(?:1[0-2]|0?[1-9]|[一二三四五六七八九十]{1,3})\s*月))",
            lambda m: f"{reference_date.year + _YEAR_OFFSETS[m[1]]}年",
            normalized,
        )
    # Expand an elided unit, not a comparison: 第一至第二季度 is one continuous range.
    normalized = re.sub(
        r"(第?[一二三四1-4])\s*(至|到)\s*(第?[一二三四1-4]\s*季度)", r"\1季度\2\3", normalized
    )
    granularity = _requested_granularity(normalized)

    dates = _date_range(normalized)
    if dates:
        if require_contiguous_months:
            # Do not clip an overlong day or discard a second scope outside this pair.
            tail = normalized[dates.end() :]
            outside = normalized[: dates.start()] + " " + tail
            if (
                not dates[1]
                or tail[:1].isdigit()
                or changes_calendar(outside)
                or re.search(_DAY_QUALIFIER, outside)
            ):
                return TimeResolution(granularity=granularity, missing_slots=["time_range"])
        if dates.re in (_SAME_YEAR_DATE_RANGE_RE, _SAME_MONTH_DATE_RANGE_RE):
            # A disabled compact range must not fall back to a year or a single day.
            if not compact_same_year_ranges:
                return TimeResolution(granularity=granularity, missing_slots=["time_range"])
            year = dates[1] or reference_date.year
            first = (year, dates[2], dates[3])
            if dates.re is _SAME_YEAR_DATE_RANGE_RE:
                last = (year, dates[4], dates[5])
            else:
                last = (year, dates[2], dates[4])
        else:
            first, last = dates.groups()[:3], dates.groups()[3:]
        # Legacy day queries clamp month ends. A monthly grant requires exact endpoints.
        parse = date if require_contiguous_months else _safe_date
        try:
            start, end = parse(*map(int, first)), parse(*map(int, last))
        except ValueError:
            return TimeResolution(granularity=granularity, missing_slots=["time_range"])
        return TimeResolution(
            time_range=TimeRange(period_type="custom", start=min(start, end), end=max(start, end)),
            granularity=granularity,
        )

    if require_contiguous_months and compact_same_year_ranges:
        quarter_result = _analysis_quarter(
            normalized, reference_date, granularity, relative_periods
        )
        if quarter_result is not None:
            return quarter_result
        comparison = _month_comparison_with_baseline(normalized, granularity)
        if comparison is not None:
            return comparison
        comparison = _calendar_month_operands(
            normalized,
            reference_date,
            granularity,
            relative_periods,
            share_comparison_year,
            comparison_requested,
            text,
        )
        if comparison is not None:
            return comparison

    explicit_month_range = _EXPLICIT_MONTH_RANGE_RE.search(normalized)
    if explicit_month_range and compact_same_year_ranges:
        start_year = int(explicit_month_range.group("start_year"))
        end_year = int(explicit_month_range.group("end_year") or start_year)
        start_month = _parse_month(explicit_month_range.group("start_month"))
        end_month = _parse_month(explicit_month_range.group("end_month"))
        if (
            require_contiguous_months
            and explicit_month_range.group("connector") in {"和", "与", "及", "、"}
            and abs((end_year - start_year) * 12 + end_month - start_month) > 1
        ):
            return TimeResolution(granularity=granularity, missing_slots=["time_range"])
        start = date(start_year, start_month, 1)
        end = date(end_year, end_month, calendar.monthrange(end_year, end_month)[1])
        if end < start:
            if require_contiguous_months and explicit_month_range["connector"] in {"至", "到"}:
                # A descending range with an omitted year could cross New Year.
                return TimeResolution(granularity=granularity, missing_slots=["time_range"])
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
        if _has_subperiod_hint(normalized):
            return TimeResolution(granularity=granularity, missing_slots=["time_range"])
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
        return TimeResolution(
            time_range=_named_quarter(quarter, year),
            granularity=granularity,
        )

    if relative_periods:
        relative = _resolve_relative_period(
            normalized,
            reference_date=reference_date,
            granularity=granularity,
        )
        if relative is not None:
            if (
                require_contiguous_months
                and relative.time_range
                and relative.time_range.period_type == "year"
                and _has_subperiod_hint(normalized)
            ):
                return TimeResolution(granularity=granularity, missing_slots=["time_range"])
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
        if require_contiguous_months and _has_subperiod_hint(normalized):
            return TimeResolution(granularity=granularity, missing_slots=["time_range"])
        return TimeResolution(time_range=_year_range(years[0]), granularity=granularity)

    return TimeResolution(granularity=granularity, missing_slots=["time_range"])


_BASELINE_ROLE = re.compile(r"基准(?:月|期)?|基期|对照期|参照期")


_PREVIOUS_MONTH = re.compile(r"上(?:一?个)?(?:自然)?月")
_ADJACENT_MONTH = re.compile(r"(?P<direction>[上下前后])(?:一?个)?(?:自然)?月")
_ADJACENT_QUARTER = re.compile(r"(?P<direction>[上下])一?个?(?:完整的?)?(?:自然)?季度")
_DAY_NUMBER = r"[一二三四五六七八九十廿\d]{1,4}\s*"
_DAY_QUALIFIER = rf"{_DAY_NUMBER}[日号天]"
_DAY_LIMIT = re.compile(rf"截[至止][至到]?\s*(?:今天|今日|目前|现在|{_DAY_QUALIFIER})")
_SINGLE_PERIOD_TAIL = re.compile(
    rf"\s*(?:起|开始|[到至~—–-]|[之以][前后]|{_DAY_QUALIFIER}|\d{{1,2}}(?!\d|\.\d|\s*{_AMOUNT_UNIT}))"
)
_CALENDAR_SUBPERIOD = re.compile(
    rf"\s*(?:的\s*{_DAY_QUALIFIER}|除外|[及和][之以][前后]|"
    r"(?:的\s*)?(?:[月季]?[初末底]|[上中下]旬|[前后上下]半(?:个?月|段)|[首末][日周月]|"
    r"(?:最?[前后初]|[第头])\s*[一二三四五六七八九十百廿两几\d]+\s*个?\s*"
    r"(?:自然|工作|交易)?(?:[日号天周月]|星期)))"
)
_NEGATED_PERIOD = re.compile(r"不|(?<!分)别(?=\s*[^\s，。！？,.!?])|勿|非|取消|排除")
_MONTH_OFFSET = re.compile(
    r"(?P<annual>同比|(?:上年|去年)(?:同月|同期))|环比|"
    r"(?P<prior>(?<=比)(?:于)?\s*再?前一(?:个)?(?:自然)?月)"
)


def month_comparison_base(
    primary: TimeRange,
    relation: str,
    *,
    explicit: TimeRange | None = None,
    reference_date: date | None = None,
) -> TimeRange | None:
    """Bind a named offset to the selected month, or verify a supplied absolute month."""
    if primary != _calendar_month(primary.start.year, primary.start.month):
        return None
    if reference_date:
        normalized = _analysis_calendar_text(_normalize_two_digit_years(relation), None)
        match = _SAME_MONTH_YEAR.search(normalized)
        if match and not _MONTH_OFFSET.fullmatch(match[0]):
            rest = normalized[: match.start()] + " " + normalized[match.end() :]
            if (
                _unresolved_calendar_remainder(rest)
                or _partial_calendar_operand(match)
                or re.search(r"\d", rest)
            ):
                return None
            token = match["year"]
            if token in _YEAR_OFFSETS and primary.start.year != reference_date.year:
                # Do not pick between a year relative to the primary and the
                # calendar year of this request when those anchors differ.
                return None
            year = (
                reference_date.year + _YEAR_OFFSETS[token]
                if token in _YEAR_OFFSETS
                else int(token[:-1])
            )
            baseline = _calendar_month(year, primary.start.month)
            if explicit and explicit not in (baseline, _year_range(year)):
                return None
            return baseline if baseline != primary else None
    if explicit is not None:
        # Reuse the calendar-only correction checks. A year must be present in
        # this reply, never inherited from the primary month or the clock.
        operand = followup_months(
            relation, "replace_year_month", primary.start, primary.end + timedelta(days=1)
        )
        return explicit if explicit != primary and operand.time_range == explicit else None
    offsets = list(_MONTH_OFFSET.finditer(relation))
    remainder = _MONTH_OFFSET.sub(" ", relation)
    if any(_partial_calendar_operand(m) for m in offsets):
        return None
    # A named prior-year period and a YoY operation describe the same baseline.
    if (
        len(offsets) == 2
        and all(m["annual"] for m in offsets)
        and sum(m[0] == "同比" for m in offsets) == 1
    ):
        offsets = offsets[:1]
    if len(offsets) != 1 or contains_calendar_condition(remainder) or _YEAR_RE.search(remainder):
        return None
    if _NEGATED_PERIOD.search(relation):
        return None
    shifted = _shift_month(primary.start, -12 if offsets[0]["annual"] else -1)
    return _calendar_month(shifted.year, shifted.month)


def rebase_month_comparison(
    text: str, original: TimeRange, baseline: TimeRange, replacement: TimeRange
) -> TimeRange | None:
    """Keep only a proven absolute operand or a verified relative dependency."""
    if any(period.period_type != "month" for period in (original, baseline, replacement)):
        return None
    normalized = _analysis_calendar_text(_normalize_two_digit_years(text), None)
    if _MONTH_OFFSET.search(normalized):
        relation = _MONTH_RE.sub(" ", normalized)
        if month_comparison_base(original, relation) != baseline:
            return None
        return month_comparison_base(replacement, relation)
    if replacement != baseline and any(
        month[1]
        and int(month[1]) == baseline.start.year
        and _parse_month(month[2]) == baseline.start.month
        for month in _MONTH_RE.finditer(normalized)
    ):
        return baseline
    return None


_YEAR_DIGITS = str.maketrans("〇零一二三四五六七八九", "00123456789")
_HAN_YEAR = re.compile(
    r"(?<![近前共满第〇零一二三四五六七八九])(?:[一二][〇零一二三四五六七八九]{3}|[〇零一二三四五六七八九]{2})\s*年"
)
_YEAR_OFFSETS = {"今年": 0, "本年": 0, "去年": -1, "前年": -2}
_SAME_MONTH_YEAR = re.compile(
    rf"(?P<year>(?<!\d)(?:19|20)\d{{2}}年|{'|'.join(_YEAR_OFFSETS)})\s*的?同(?:一?个?)?(?:自然)?月份?"
)
_PENDING_YEAR = re.compile(
    "|".join(
        (*_YEAR_OFFSETS, _HAN_YEAR.pattern, r"(?<!\d)(?:19|20)\d{2}年", _TWO_DIGIT_YEAR_RE.pattern)
    )
)
_MONTH_NUMBER = r"(?:\d{1,2}|[一二三四五六七八九十]{1,3})"
_ANALYSIS_YEAR = rf"(?P<year>(?<!\d)(?:19|20)\d{{2}}\s*年|{'|'.join(_YEAR_OFFSETS)})"
_ANALYSIS_YEAR_PREFIX = re.compile(
    rf"{_ANALYSIS_YEAR}\s*(?:的\s*)?"
    rf"(?:(?P<january>元)(?=\s*月)|(?=(?:第\s*)?{_MONTH_NUMBER}\s*(?:月|季|[、,，及和与至到~—–-])|[上下]\s*半年|[Qq]\s*[1-4]))"
)
_MONTH_LIST = re.compile(
    rf"(?<!\d)(?P<year>(?:19|20)\d{{2}})年\s*"
    rf"(?P<items>(?:{_MONTH_NUMBER}\s*月?\s*[、,，及和与]\s*)+{_MONTH_NUMBER})"
    rf"\s*(?:月份?|(?={_MONTH_NUMBER}个月))(?P<count>{_MONTH_NUMBER}个月)?"
)
_QUALIFIED_MONTH_YEAR = re.compile(
    rf"{_ANALYSIS_YEAR}\s*(?:(?P<kind>[闰平])年(?:[那这][次年])?)?"
    rf"[\s，,的]*(?:整个|完整的?)\s*(?={_MONTH_NUMBER}\s*月)"
)
_FIRST_MONTHS = re.compile(
    rf"{_ANALYSIS_YEAR}\s*(?:开年|年初)?的?\s*[前头]\s*"
    rf"(?P<size>{_MONTH_COUNT})\s*个?\s*(?:自然)?月"
)


def _has_subperiod_hint(text: str) -> bool:
    """Veto only an annual fallback after narrower calendar operands were tried."""
    residual = re.sub(r"[按每逐各]月|月均|月度", "", text)
    return bool(re.search(r"月|季|周|日|号|年\s*\d{1,2}(?!\d)", residual))


def _analysis_calendar_text(text: str, reference: date | None) -> str:
    """Normalize calendar tokens only, retaining every operand and its order."""

    def year_prefix(match: re.Match[str]) -> str:
        year = match["year"]
        if reference is not None and year in _YEAR_OFFSETS:
            year = f"{reference.year + _YEAR_OFFSETS[year]}年"
        return "".join(year.split()) + ("1" if match.groupdict().get("january") else "")

    text = _HAN_YEAR.sub(
        lambda m: _normalize_two_digit_years(m[0].translate(_YEAR_DIGITS)),
        text,
    )
    text = re.sub(r"(?:第([一二三四1-4])|头[一1])个季度", lambda m: f"第{m[1] or '一'}季度", text)

    def qualified_year(match: re.Match[str]) -> str:
        year = year_prefix(match)
        if match["kind"] and (
            not year[:-1].isdigit() or calendar.isleap(int(year[:-1])) != (match["kind"] == "闰")
        ):
            return match[0]
        return year

    text = _QUALIFIED_MONTH_YEAR.sub(qualified_year, text)
    text = _FIRST_MONTHS.sub(lambda m: f"{year_prefix(m)}前{m['size']}个月", text)
    text = _ANALYSIS_YEAR_PREFIX.sub(year_prefix, text)
    # Month-end denotes a complete endpoint only in a forward closed range.
    text = re.sub(r"(?<=月)\s*(?:起|开始)?\s*(?:一直|直)?(?=[至到])", "", text)
    interval = _EXPLICIT_MONTH_RANGE_RE.search(text)
    if (
        interval
        and interval["connector"] in {"至", "到"}
        and text[interval.end() :].startswith(("底", "末"))
        and all(
            interval[k].isdigit() or interval[k] in _CHINESE_MONTHS
            for k in ("start_month", "end_month")
        )
    ):
        first = (interval["start_year"], _parse_month(interval["start_month"]))
        last = (interval["end_year"] or first[0], _parse_month(interval["end_month"]))
        if first < last:
            text = text[: interval.end()] + text[interval.end() + 1 :]
    return text


# A governed report may end at the request instant. Complete-month analytics
# and explicit selections of days within a month still require their own guards.
CURRENT_MONTH_TERMS = ("本月", "这个月")
_REPORT_CURRENT_CUTOFF = re.compile(
    r"截[至止][至到]?(?:今天|今日|本日|目前|当前|现在)|至今(?!年)|到现在|currenttodate"
)


def requests_report_cutoff(text: str) -> bool:
    return bool(_REPORT_CURRENT_CUTOFF.search(text))


def limits_monthly_report_period(text: str, *, fixed_monthly_only: bool = False) -> bool:
    """A fixed monthly aggregate cannot represent a request-time cutoff."""
    if requests_report_cutoff(text) or any(term in text for term in CURRENT_MONTH_TERMS):
        if fixed_monthly_only or _ADJACENT_MONTH.search(text):
            return True
        # A second cutoff or a specified clock time cannot be replaced by “now”.
        text = _REPORT_CURRENT_CUTOFF.sub(" ", text)
        if re.search(
            r"截[至止]|昨天|昨日|前天|明天|凌晨|早上|上午|中午|下午|傍晚|晚上"
            r"|[零〇一二两三四五六七八九十\d]+[点时]|\d{1,2}[:：]\d{2}",
            text,
        ):
            return True
    return bool(
        _DAY_LIMIT.search(text)
        or re.search(rf"{_DAY_NUMBER}[日号]", text)
        or any(
            match[0].strip() not in {"初", "末", "底"}
            for match in _CALENDAR_SUBPERIOD.finditer(text)
        )
    )


def _partial_calendar_operand(operand: re.Match[str], *, single: bool = True) -> bool:
    """Do not turn a repeated offset or a subperiod into a whole month or quarter."""
    direction = operand.groupdict().get("direction")
    text = operand.string
    if direction and text[: operand.start()].rstrip().endswith(direction):
        return True
    # A connector or day can belong to a complete range with a second endpoint.
    return bool(
        _CALENDAR_SUBPERIOD.match(text, operand.end())
        or single
        and _SINGLE_PERIOD_TAIL.match(text, operand.end())
    )


def _has_calendar_operand(text: str) -> bool:
    """A second unparsed date or a narrower unit invalidates a whole-month grant."""
    return bool(
        changes_calendar(text)
        or _has_subperiod_hint(strip_monthly_granularity(text))
        or re.search(r"[年天]|[本上下前后]期", text)
    )


def _unresolved_calendar_remainder(text: str) -> bool:
    return _has_calendar_operand(text) or bool(_NEGATED_PERIOD.search(text))


def _complete_month_window(text: str, reference: date | None) -> TimeResolution | None:
    """Only a closed count ending before the request month or a single year prefix."""
    recent = _CLOSED_MONTH_COUNT.search(text)
    match = recent or _YEAR_PREFIX_MONTHS_RE.search(text)
    if not match:
        return None
    remainder = text[: match.start()] + " " + text[match.end() :]
    unresolved = TimeResolution(missing_slots=["time_range"])
    if _partial_calendar_operand(match) or _unresolved_calendar_remainder(remainder):
        return unresolved
    if not recent:
        # The existing year-prefix parser below still checks the year and count.
        return None
    count = _parse_positive_count(recent[1].replace("两", "二"))
    if not reference or not 1 <= count <= 120:
        return unresolved
    return TimeResolution(
        time_range=recent_complete_months(reference, count),
        granularity=_requested_granularity(text) or TimeGranularity.month,
    )


def _incomplete_calendar_operand(text: str, *, compact: bool = True) -> bool:
    """A normalized period must not swallow an open end or a conflicting year."""
    months = list(_MONTH_RE.finditer(text))
    if any(not m[2].isdigit() and m[2] not in _CHINESE_MONTHS for m in months):
        return True
    periods = [*months, *_QUARTER_RE.finditer(text), *_HALF_YEAR_RE.finditer(text)]
    # An explicit month interval must consume the whole endpoint. A bare day
    # cutoff or another relative month cannot be silently dropped either.
    interval = _EXPLICIT_MONTH_RANGE_RE.search(text)
    if _DAY_LIMIT.search(text) or interval and _partial_calendar_operand(interval):
        return True
    # A day-of-month must be bound to a complete date pair. Durations such as
    # "每一天" are checked separately by the requested-operation guard.
    if re.search(rf"{_DAY_NUMBER}[日号]", text) and not _date_range(text):
        return True
    if months:
        other = _MONTH_OFFSET.sub(" ", text)
        if (
            _ADJACENT_MONTH.search(other)
            or contains_relative_period_expression(other)
            or re.search(r"这个?月|[前后]\s*[\d一二两三四五六七八九十]+\s*个月", other)
        ):
            return True
    if any(
        _partial_calendar_operand(match, single=compact and len(periods) <= 1)
        for match in (*periods, *_ADJACENT_MONTH.finditer(text), *_ADJACENT_QUARTER.finditer(text))
    ):
        return True
    if not compact or len(periods) != 1:
        return False
    operand = periods[0]
    before, after = text[: operand.start()], text[operand.end() :]
    if not operand[1]:
        return False
    remainder = _MONTH_OFFSET.sub(" ", before + " " + after)
    clause = re.split(r"[,，。;；!?！？]", before)[-1]
    return bool(_PENDING_YEAR.search(remainder) or _NEGATED_PERIOD.search(clause))


def _named_quarter(match: re.Match[str], year: int) -> TimeRange:
    number = match[2] or match[4]
    return _calendar_quarter(year, 3 * (int(number) if number.isdigit() else _QUARTERS[number]))


def _analysis_quarter(
    text: str,
    reference: date,
    granularity: TimeGranularity | None,
    relative: bool,
) -> TimeResolution | None:
    """Resolve a single whole quarter before a fallback can discard its comparison."""
    previous = _ADJACENT_QUARTER.search(text)
    match = previous or _QUARTER_RE.search(text)
    if not match:
        return None
    unresolved = TimeResolution(granularity=granularity, missing_slots=["time_range"])
    remainder = text[: match.start()] + " " + text[match.end() :]
    offsets = list(_MONTH_OFFSET.finditer(remainder))
    if not previous and _QUARTER_RE.search(remainder):
        # Two explicit operands have their own direction and interval rules.
        return unresolved if offsets else None
    other = _MONTH_OFFSET.sub(" ", remainder)
    if contains_calendar_condition(other) or _ADJACENT_QUARTER.search(other):
        return unresolved
    if not previous and not offsets:
        return None
    if _NEGATED_PERIOD.search(text) or len(offsets) > 1:
        return unresolved
    if previous:
        if not relative or previous["direction"] != "上" or _has_subperiod_hint(other):
            return unresolved
        anchor = _shift_month(reference.replace(day=1), -3)
        primary = _calendar_quarter(anchor.year, anchor.month)
    else:
        year = match[1] or match[3]
        if not year:
            return TimeResolution(granularity=granularity, missing_slots=["year"])
        primary = _named_quarter(match, int(year))
    baseline = None
    if offsets:
        relation = offsets[0]
        if relation["prior"] or relation[0].endswith("同月"):
            return unresolved
        if not relative and relation[0] not in {"同比", "环比"}:
            return unresolved
        anchor = _shift_month(primary.start, -12 if relation["annual"] else -3)
        baseline = _calendar_quarter(anchor.year, anchor.month)
    return TimeResolution(
        time_range=primary, comparison_time_range=baseline, granularity=granularity
    )


def _enumerated_months(text: str) -> TimeResolution | None:
    # A single interval may represent a list only if its exact membership is proved.
    match = _MONTH_LIST.search(text)
    unresolved = TimeResolution(missing_slots=["time_range"])
    if not match:
        if re.search(rf"年\s*{_MONTH_NUMBER}\s*、", text):
            return unresolved
        return None
    if re.match(r"\s*年", text[match.end() :]):
        return None
    outside = text[: match.start()] + text[match.end() :]
    if (
        contains_calendar_condition(outside)
        or _MONTH_OFFSET.search(text)
        or _is_explicit_comparison(text)
        or re.search(r"排除|除外|不含|剔除|不计入", text)
        or re.match(r"\s*(?:[至到~—–-]|\d+\s*[日号]|[、及和与]\s*\d)", text[match.end() :])
    ):
        return unresolved
    values = re.findall(_MONTH_NUMBER, match["items"])
    months = sorted(int(v) if v.isdigit() else _CHINESE_MONTHS.get(v, 0) for v in values)
    if not (1 <= months[0] <= months[-1] <= 12) or months != list(range(months[0], months[-1] + 1)):
        return unresolved
    count_match = re.match(rf"\s*(?:共计?|合计)?({_MONTH_NUMBER})个月", text[match.end() :])
    if match["count"] or count_match:
        count = match["count"][:-2] if match["count"] else count_match[1]
        if (int(count) if count.isdigit() else _CHINESE_MONTHS.get(count, 0)) != len(months):
            return unresolved
    year = int(match["year"])
    return TimeResolution(
        time_range=TimeRange(
            period_type="custom",
            start=date(year, months[0], 1),
            end=_calendar_month(year, months[-1]).end,
        ),
        granularity=TimeGranularity.month,
    )


def _calendar_month_operands(
    text: str,
    reference_date: date,
    granularity: TimeGranularity | None,
    relative: bool,
    share_comparison_year: bool,
    comparison_requested: bool,
    original: str,
) -> TimeResolution | None:
    """Bind calendar operands before the general year and continuous-range parsers."""
    months = list(_MONTH_RE.finditer(text))
    previous = list(_PREVIOUS_MONTH.finditer(text)) if relative else []
    if not months and not previous:
        return None
    if _BASELINE_ROLE.search(text) or _MONTH_DAY_RE.search(text):
        return None
    unresolved = TimeResolution(granularity=granularity, missing_slots=["time_range"])
    relation = _MONTH_OFFSET.search(text)
    if not relation and len(months) + len(previous) == 1:
        return None
    if relation and not relative and relation[0] not in {"同比", "环比"}:
        return unresolved
    interval = _EXPLICIT_MONTH_RANGE_RE.search(text)
    if interval and not relation and not (_is_explicit_comparison(text) or comparison_requested):
        outside = text[: interval.start()] + text[interval.end() :]
        if len(months) > 2 or previous or contains_calendar_condition(outside):
            return unresolved
        return None
    if (previous and months) or len(previous) > 1 or len(months) > 2:
        return unresolved
    if any(
        m.start()
        and text[m.start() - 1].isdigit()
        or not m[2].isdigit()
        and m[2] not in _CHINESE_MONTHS
        for m in months
    ):
        return unresolved
    common_year = None
    if len(months) == 2 and not relation and not all(m[1] for m in months):
        first, second = months
        years = list(_YEAR_RE.finditer(text))
        between = text[first.end() : second.start()].strip()
        # Only a written subtraction or directed comparison can share a year.
        # A later unnamed month could refer to the preceding calendar year.
        subtraction = re.fullmatch(r"减去?", between)
        explicit_pair = (
            share_comparison_year
            and first[1]
            and _parse_month(second[2]) < _parse_month(first[2])
            and not any(_partial_calendar_operand(m) for m in months)
        )
        if (
            len(years) == 1
            and years[0][0].endswith("年")
            and years[0].start() <= first.start()
            and (subtraction or explicit_pair)
        ):
            common_year = years[0][1]
    if not common_year and any(not m[1] for m in months):
        return unresolved
    if previous:
        start = _shift_month(reference_date.replace(day=1), -1)
        primary = _calendar_month(start.year, start.month)
    else:
        primary = _calendar_month(int(months[0][1] or common_year), _parse_month(months[0][2]))
    if relation:
        anchor = (previous or months)[0]
        if len(months) > 1 or relation["prior"] and relation.start() < anchor.end():
            return unresolved
        remainder = _PREVIOUS_MONTH.sub(" ", _MONTH_RE.sub(" ", text))
        baseline = month_comparison_base(primary, remainder)
        if not baseline:
            return unresolved
    else:
        first, second = months
        between = text[first.end() : second.start()].strip()
        rest = _MONTH_RE.sub(" ", text)
        if common_year:
            rest = _YEAR_RE.sub("", rest)
        if (
            changes_calendar(rest) if common_year else contains_calendar_condition(rest)
        ) or _NEGATED_PERIOD.search(text):
            return unresolved
        baseline = _calendar_month(int(second[1] or common_year), _parse_month(second[2]))
        if re.search(r"(?:与|跟|和)\s*$", text[: first.start()]) and re.fullmatch(
            r"相?比[，,]?", between
        ):
            primary, baseline = baseline, primary
        elif re.fullmatch(r"接(?:着|续)?|连(?:着|续)?", between) and not _is_explicit_comparison(
            text
        ):
            if primary.end + timedelta(days=1) != baseline.start:
                return unresolved
            return TimeResolution(
                time_range=TimeRange(period_type="custom", start=primary.start, end=baseline.end),
                granularity=granularity or TimeGranularity.month,
            )
        elif not (
            re.fullmatch(r"相?比(?:于)?|减(?:去)?", between)
            or between in {"与", "跟", "和"}
            and (
                text[second.end() :].lstrip().startswith("相比")
                or comparison_requested
                and re.match(r"\s*比(?![率例重])", text[second.end() :])
            )
        ):
            # Separate clauses can omit a repeated YoY operator only when
            # relative year labels already establish the two roles. Absolute
            # years, sentence order or sorting alone do not establish direction.
            roles = _relative_year_roles(original, reference_date.year)
            if not (
                comparison_requested
                and relative
                and roles
                and primary.start.month == baseline.start.month
                and {primary.start.year, baseline.start.year} == set(roles)
                and re.search(r"[,，。;；!?！？]", between)
                and not re.search(r"至|到|[~—–-]|比|减|前者|后者|[之以][前后]", rest)
            ):
                return unresolved
            if primary.start.year != roles[0]:
                primary, baseline = baseline, primary
        if primary == baseline:
            return unresolved
    return TimeResolution(
        time_range=primary,
        comparison_time_range=baseline,
        granularity=granularity or TimeGranularity.month,
    )


def _month_comparison_with_baseline(
    text: str,
    granularity: TimeGranularity | None,
) -> TimeResolution | None:
    """Resolve one explicit baseline before month ranges are merged or sorted."""
    roles = list(_BASELINE_ROLE.finditer(text))
    if not roles:
        return None
    mentions = list(_MONTH_RE.finditer(text))
    if not mentions:
        return None
    uncertain = TimeResolution(granularity=granularity, missing_slots=["time_range"])
    if (
        len(roles) != 1
        or not 2 <= len(mentions) <= 4
        or _MONTH_DAY_RE.search(text)
        or _CHINESE_DATE_RE.search(text)
        # A continuous interval must never collapse to just its endpoints.
        or any(
            re.fullmatch(r"\s*(?:至|到|[-~—–])\s*", text[a.end() : b.start()])
            for a, b in zip(mentions, mentions[1:])
        )
        or contains_calendar_condition(_MONTH_RE.sub(" ", text))
        or re.search(r"同比|环比", text)
        or re.search(r"(?:不|别|非|取消)[^，。；,;]*$", text[: roles[0].start()])
    ):
        return uncertain
    role = roles[0]
    periods: list[tuple[int, int]] = []
    labelled = []
    for match in mentions:
        year, token = match.groups()
        month = int(token) if token.isdigit() else _CHINESE_MONTHS.get(token)
        if not month or (match.start() and text[match.start() - 1].isdigit()):
            return uncertain
        if not year:
            # Resolve shorthand against the pair, never against today's year.
            years = {y for y, m in periods if m == month} or {y for y, _ in periods}
            if len(years) != 1:
                return uncertain
            year = years.pop()
        period = (int(year), month)
        periods.append(period)
        if match.end() <= role.start():
            labelled_here = re.fullmatch(
                r"\s*(?:作为|为|是|作)\s*", text[match.end() : role.start()]
            )
        else:
            labelled_here = re.fullmatch(r"[为是：:\s]*", text[role.end() : match.start()])
        if labelled_here:
            labelled.append(period)

    # A restatement may repeat the pair, never introduce a third period
    # or name the same month as both operands.
    pair = set(periods[:2])
    if (
        len(labelled) != 1
        or len(pair) != 2
        or set(periods) != pair
        or len(periods) == 4
        and set(periods[2:]) != pair
    ):
        return uncertain
    baseline = labelled[0]
    (primary,) = pair - {baseline}
    return TimeResolution(
        time_range=_calendar_month(*primary),
        comparison_time_range=_calendar_month(*baseline),
        granularity=granularity or TimeGranularity.month,
    )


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
                periods.append(_named_quarter(match, year))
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


def analysis_year_label(text: str) -> str | None:
    """A year for a clarification only. Do not select one among competing years."""
    normalized = _analysis_calendar_text(_normalize_two_digit_years(text), None)
    labels = set(re.findall(r"(?<!\d)(?:19|20)\d{2}年|今年|本年|去年|前年", normalized))
    return next(iter(labels)) if len(labels) == 1 and not _NEGATED_PERIOD.search(text) else None


def split_complete_report_month(
    text: str, reference_date: date, *, relative_periods: bool
) -> tuple[TimeRange, str] | None:
    """Consume exactly one closed calendar month. The caller must account for all other text."""
    normalized = _numeric_calendar_text(_normalize_two_digit_years(text))
    if normalized is None:
        return None
    normalized = _analysis_calendar_text(normalized, reference_date if relative_periods else None)
    months = list(_MONTH_RE.finditer(normalized))
    if relative_periods:
        months.extend(_PREVIOUS_MONTH.finditer(normalized))
    if len(months) != 1:
        return None
    month = months[0]
    if month.re is _MONTH_RE and (
        not month[1] or not (month[2].isdigit() or month[2] in _CHINESE_MONTHS)
    ):
        return None
    period = resolve_time_expression(
        month[0], reference_date=reference_date, relative_periods=relative_periods
    ).time_range
    if not period or period.period_type != "month" or period.end >= reference_date:
        return None
    return period, normalized[: month.start()] + " " + normalized[month.end() :]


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


def explicit_calendar_block(text: str) -> TimeRange | None:
    """Resolve only a complete, year-qualified quarter or half-year quote."""
    year = _YEAR_RE.match(text)
    if not year or not (_QUARTER_RE.fullmatch(text) or _HALF_YEAR_RE.fullmatch(text)):
        return None
    return resolve_time_expression(text, reference_date=date(int(year[1]), 1, 1)).time_range


def restated_month_range(
    text: str, reference_date: date, *, previous: tuple[date, date] | None = None
) -> TimeRange | None:
    """Require both endpoints in the current turn, even when correcting a prior range."""
    normalized = _normalize_two_digit_years(text)
    if previous:
        normalized = _numeric_calendar_text(normalized)
        if not normalized:
            return None
    normalized = _analysis_calendar_text(normalized, reference_date if previous else None)
    pair = _EXPLICIT_MONTH_RANGE_RE.search(normalized)
    if not pair or _partial_calendar_operand(pair) or _NEGATED_PERIOD.search(normalized):
        return None
    rest = normalized[: pair.start()] + " " + normalized[pair.end() :]
    # A redundant directional count can veto the explicit dates, never supply them.
    shift = None
    if previous:
        offset = re.search(rf"({_MONTH_COUNT})\s*个(?:自然)?月", rest)
        if offset:
            clause = re.split("[，,。；;]", rest[: offset.start()])[-1]
            directions = re.findall("[前后]", clause)
            if len(directions) != 1:
                return None
            count = _parse_positive_count(offset[1].replace("两", "二"))
            shift = -count if directions[0] == "前" else count
            rest = rest[: offset.start()] + " " + rest[offset.end() :]
    if (
        _unresolved_calendar_remainder(rest)
        or _is_explicit_comparison(rest)
        or re.search(r"\d", rest)
    ):
        return None
    months = (pair["start_month"], pair["end_month"])
    if any(not token.isdigit() and token not in _CHINESE_MONTHS for token in months):
        return None
    first = (int(pair["start_year"]), _parse_month(months[0]))
    last = (int(pair["end_year"] or pair["start_year"]), _parse_month(months[1]))
    if first >= last:
        return None
    result = resolve_time_expression(
        normalized,
        reference_date=reference_date,
        compact_same_year_ranges=True,
        require_contiguous_months=True,
    )
    period = result.time_range
    if (
        not period
        or result.comparison_time_range
        or result.missing_slots
        or period.start != _calendar_month(*first).start
        or period.end != _calendar_month(*last).end
    ):
        return None
    if (
        previous
        and shift is not None
        and (
            not shift
            or period.start != _shift_month(previous[0], shift)
            or period.end + timedelta(days=1) != _shift_month(previous[1], shift)
        )
    ):
        return None
    return period


def replace_calendar_period_reply(reply: str, previous: str | None) -> tuple[bool, str | None]:
    """Replace one unambiguous calendar expression in a user-authored task."""
    # A bare year already has a distinct edit meaning (change year, retain month).
    if _YEAR_RE.fullmatch(reply):
        return False, None
    month_edit = not (
        re.match(r"(?:19|20)\d{2}", reply)
        and any(pattern.fullmatch(reply) for pattern in _CALENDAR_PERIOD_PATTERNS)
    )
    if month_edit:
        # Context has no request clock. Normalize only the calendar spelling and
        # leave a relative year unresolved until the time guard receives the request.
        reply = _analysis_calendar_text(_normalize_two_digit_years(reply), None)
        year = _ANALYSIS_YEAR_PREFIX.match(reply)
        month = year and _MONTH_RE.fullmatch(reply, year.end())
        if not month or month[1] or not (month[2].isdigit() or month[2] in _CHINESE_MONTHS):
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
    if month_edit:
        original = _MONTH_RE.fullmatch(previous, start, end)
        if not original or not original[1] or _incomplete_calendar_operand(previous):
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


def _pending_year(reply: str, span: str, reference: date) -> tuple[str, str] | None:
    """Anchor a noisy selection to a unique year, checking the entire reply."""
    if reply.count(span) != 1:
        return None
    start = reply.index(span)
    end = start + len(span)
    years = set()
    selected = None
    remainder = list(reply)
    for match in _PENDING_YEAR.finditer(reply):
        token = match[0]
        if token in _YEAR_OFFSETS:
            year = reference.year + _YEAR_OFFSETS[token]
        else:
            normalized = _normalize_two_digit_years(token.translate(_YEAR_DIGITS))
            parsed = _YEAR_RE.fullmatch(normalized)
            if not parsed:
                return None
            year = int(parsed[1])
        years.add(year)
        # At least two digits (or the complete relative year) must be sourced.
        token_end = match.end() - int(token not in _YEAR_OFFSETS)
        if min(end, token_end) - max(start, match.start()) >= 2:
            selected = match
        remainder[match.start() : match.end()] = " " * len(token)
    rest = "".join(remainder)
    if (
        not selected
        or len(years) != 1
        or contains_calendar_condition(rest)
        or _NEGATED_PERIOD.search(rest)
        or re.search(r"\d|年(?!份)|月|季|日", rest)
    ):
        return None
    value = f"{years.pop()}年"
    return rest[: selected.start()] + value + rest[selected.end() :], value


def pending_month_subset(
    partial: str,
    reply: str,
    *,
    year_span: str,
    position: str,
    count: int,
    reference_date: date,
) -> TimeRange | None:
    """Bind an explicit count within one previously unqualified continuous range."""
    months = list(_MONTH_RE.finditer(partial))
    if len(months) != 2 or any(m[1] for m in months):
        return None
    left, right = months
    if not re.fullmatch(
        r"\s*(?:至|到|[-~—–])\s*", partial[left.end() : right.start()]
    ) or contains_calendar_condition(partial[: left.start()] + partial[right.end() :]):
        return None
    start, end = (_CHINESE_MONTHS.get(m[2], 0) if not m[2].isdigit() else int(m[2]) for m in months)
    size = end - start + 1
    if not (1 <= start < end <= 12 and 0 < count < size):
        return None
    sizes = re.compile(rf"(?<!\d)({_MONTH_NUMBER}|两)\s*个(?:自然)?月")
    matches = list(sizes.finditer(reply))
    counts = [m[1].replace("两", "二") for m in matches]
    if not counts or not all(c.isdigit() or c in _CHINESE_MONTHS for c in counts):
        return None
    values = [_parse_month(c) for c in counts]
    if values != [count] and sorted(values) != sorted([size - count, count]):
        return None
    # A single explicit ordinal cannot be inverted by the proposed position.
    if len(values) == 1:
        direction = re.search(r"(前|后|中间)\s*(?:的|那)?\s*$", reply[: matches[0].start()])
        if direction and {"前": "first", "后": "last", "中间": "middle"}[direction[1]] != position:
            return None
    grounded = _pending_year(sizes.sub(" ", reply), year_span, reference_date)
    if not grounded or _ADJACENT_MONTH.search(reply) or _MONTH_OFFSET.search(reply):
        return None
    year = int(grounded[1][:-1])
    if position == "middle" and (size - count) % 2 == 0:
        start += (size - count) // 2
    elif position == "last":
        start = end - count + 1
    elif position != "first":
        return None
    first = date(year, start, 1)
    return TimeRange(
        period_type="month" if count == 1 else "custom",
        start=first,
        end=_shift_month(first, count) - timedelta(days=1),
    )


def complete_time_expression(
    partial: str,
    reply: str,
    *,
    year_text: str | None = None,
    reference_date: date | None = None,
) -> str:
    """Complete one unscoped period with an explicit year, using the parser's grammar."""
    original_reply = reply
    value = reply.strip()
    if reference_date and year_text:
        grounded = _pending_year(reply, year_text, reference_date)
        if grounded:
            reply, value = grounded
        elif year_text != value:
            return reply
    elif year_text and year_text != value:
        # A span is a proposal, not permission to discard another condition.
        if reply.count(year_text) != 1 or not year_text.endswith("年"):
            return reply
        remainder = reply.replace(year_text, " ")
        if (
            contains_calendar_condition(remainder)
            or _NEGATED_PERIOD.search(remainder)
            or re.search(r"\d|月|季|日", remainder)
        ):
            return reply
        value = year_text
    if reference_date and value in _YEAR_OFFSETS:
        absolute_year = reference_date.year + _YEAR_OFFSETS[value]
    elif year := _YEAR_RE.fullmatch(_normalize_two_digit_years(value)):
        absolute_year = int(year[1])
    else:
        return reply
    matches = [
        match
        for pattern in (_MONTH_RE, _QUARTER_RE, _HALF_YEAR_RE)
        for match in pattern.finditer(partial)
        if _YEAR_RE.search(match.group()) is None
    ]
    if not matches:
        return original_reply
    if len(matches) != 1:
        return partial  # Ambiguous periods stay unresolved instead of dropping a condition.
    completed = f"{absolute_year}年{matches[0].group().strip()}"
    return reply.replace(value, completed) if value != reply.strip() else completed


def contains_relative_period_expression(text: str) -> bool:
    normalized = _normalize_two_digit_years(text.strip())
    return (
        bool(_PREVIOUS_MONTH.search(normalized))
        or any(token in normalized for token in _RELATIVE_PERIOD_TOKENS)
        or bool(_RELATIVE_COUNT_RE.search(normalized))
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


def _relative_year_roles(text: str, year: int) -> tuple[int, int] | None:
    if "去年" in text:
        if "前年" in text:
            return year - 1, year - 2
        if "今年" in text or "本年" in text:
            return year, year - 1
    return None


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

    roles = _relative_year_roles(text, reference_date.year)
    if _is_explicit_comparison(text) and roles:
        primary, baseline = roles
        return TimeResolution(
            time_range=TimeRange(period_type="year", start=date(primary, 1, 1), end=reference_date)
            if primary == reference_date.year
            else _year_range(primary),
            comparison_time_range=_year_range(baseline),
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

    if _PREVIOUS_MONTH.search(text):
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


def retains_primary_month(text: str, primary: TimeRange) -> bool:
    if _ADJACENT_MONTH.search(text) or _MONTH_OFFSET.search(text):
        return False
    if contains_calendar_condition(text) or _PENDING_YEAR.search(text):
        return proposal_month_edit(text, primary) == primary
    return True


def changes_calendar(text: str) -> bool:
    return bool(
        contains_calendar_condition(text)
        or _ADJACENT_MONTH.search(text)
        or _ADJACENT_QUARTER.search(text)
        or _MONTH_OFFSET.search(text)
        or _PENDING_YEAR.search(text)
        or _CLOSED_MONTH_COUNT.search(text)
    )


def _without_retracted_month(text: str, anchor: date) -> str:
    """A correction may repeat the exact old month in a separate withdrawal clause."""
    months = list(_MONTH_RE.finditer(text))
    if len(months) != 2 or any(
        m[1] or not (m[2].isdigit() or m[2] in _CHINESE_MONTHS) for m in months
    ):
        return text
    if len({_parse_month(m[2]) for m in months}) == 1:
        return text
    for m in months:
        if _parse_month(m[2]) != anchor.month:
            continue
        left = re.split("[，,。；;]", text[: m.start()])[-1]
        right = re.split("[，,。；;]", text[m.end() :])[0]
        if (
            re.fullmatch(r"(?:原来|之前)?的?", left.strip())
            and re.fullmatch(r"的?\s*(?:不用|不要|取消|不再查)了?", right.strip())
            or re.fullmatch(r"(?:别|不)(?:用|查|要)|取消", left.strip())
            and re.fullmatch(r"了?", right.strip())
        ):
            remaining = text[: m.start() - len(left)] + " " + text[m.end() + len(right) :]
            return (
                text if _unresolved_calendar_remainder(_MONTH_RE.sub(" ", remaining)) else remaining
            )
    return text


def is_month_edit_operand(text: str, reference_date: date | None, bound_year: int) -> bool:
    """Check the entire operand after a calendar edit has already been resolved."""
    numeric = _numeric_calendar_text(_normalize_two_digit_years(text))
    if not numeric:
        return False
    normalized = _analysis_calendar_text(numeric, reference_date)
    # A displayed proposal may already have supplied the year for both endpoints.
    if _EXPLICIT_MONTH_RANGE_RE.fullmatch(f"{bound_year}年{normalized}"):
        return True
    return any(
        pattern.fullmatch(normalized)
        for pattern in (_MONTH_RE, _EXPLICIT_MONTH_RANGE_RE, _ADJACENT_MONTH, _ADJACENT_QUARTER)
    )


def followup_months(
    text: str,
    operation: str,
    start: date,
    end_exclusive: date,
    *,
    reference_date: date | None = None,
) -> TimeResolution:
    """Resolve a single calendar change relative to a previously verified interval."""
    missing = TimeResolution(missing_slots=["time_range"])
    if start.day != 1 or end_exclusive.day != 1 or end_exclusive <= start:
        return missing
    count = (end_exclusive.year - start.year) * 12 + end_exclusive.month - start.month
    if operation == "replace_period":
        if not reference_date:
            return missing
        period = restated_month_range(text, reference_date, previous=(start, end_exclusive))
        return (
            TimeResolution(time_range=period, granularity=TimeGranularity.month)
            if period
            else missing
        )
    if operation in {"replace_threshold", "replace_metric"}:
        if operation == "replace_metric":
            if _has_calendar_operand(text) or re.search(r"\d", text):
                return missing
        elif changes_calendar(text):
            return missing
        return TimeResolution(
            time_range=TimeRange(
                period_type="month" if count == 1 else "custom",
                start=start,
                end=end_exclusive - timedelta(days=1),
            ),
            granularity=TimeGranularity.month,
        )
    if operation == "prior_year_comparison":
        offsets = list(_MONTH_OFFSET.finditer(text))
        if len(offsets) != 1 or not offsets[0]["annual"]:
            return missing
        operand = offsets[0]
        sizes = re.findall(rf"({_MONTH_NUMBER})个(?:自然)?月", text)
        if sizes and (
            len(sizes) != 1
            or not (sizes[0].isdigit() or sizes[0] in _CHINESE_MONTHS)
            or _parse_month(sizes[0]) != count
        ):
            return missing
        kind = "month" if count == 1 else "custom"
        primary = TimeRange(period_type=kind, start=start, end=end_exclusive - timedelta(days=1))
        baseline = TimeRange(
            period_type=kind,
            start=_shift_month(start, -12),
            end=_shift_month(end_exclusive, -12) - timedelta(days=1),
        )
    elif operation in {"previous_quarter", "next_quarter"}:
        if count != 3 or (start.month - 1) % 3:
            return missing
        operand = _ADJACENT_QUARTER.search(text)
        if not operand or (operand["direction"] == "上") != (operation == "previous_quarter"):
            return missing
        shifted = _shift_month(start, -3 if operand["direction"] == "上" else 3)
        primary = _calendar_quarter(shifted.year, shifted.month)
        baseline = None
    elif count == 1:
        baseline = None
        if operation in {"replace_month", "replace_year_month"}:
            explicit_year = operation == "replace_year_month"
            if explicit_year:
                numeric = _numeric_calendar_text(_normalize_two_digit_years(text))
                if numeric is None:
                    return missing
                text = _analysis_calendar_text(numeric, reference_date)
                if _incomplete_calendar_operand(text):
                    return missing
            else:
                text = _without_retracted_month(text, start)
            months = list(_MONTH_RE.finditer(text))
            if len(months) != 1 or bool(months[0][1]) != explicit_year:
                return missing
            operand = months[0]
            if not operand[2].isdigit() and operand[2] not in _CHINESE_MONTHS:
                return missing
            primary = _calendar_month(int(operand[1] or start.year), _parse_month(operand[2]))
        else:
            adjacent = list(_ADJACENT_MONTH.finditer(text))
            if len(adjacent) != 1:
                return missing
            operand = adjacent[0]
            shift = -1 if operand["direction"] in "上前" else 1
            if operation != ("previous_month" if shift < 0 else "next_month"):
                return missing
            shifted = _shift_month(start, shift)
            primary = _calendar_month(shifted.year, shifted.month)
    else:
        return missing
    if _partial_calendar_operand(operand):
        return missing
    rest = text[: operand.start()] + " " + text[operand.end() :]
    if operation in {"previous_quarter", "next_quarter", "replace_year_month"}:
        # A same-year qualifier must also hold after a quarter crosses Dec/Jan.
        if primary.start.year == start.year:
            rest = re.sub(r"同一?年", "", rest)
        if "年" in rest or _has_subperiod_hint(rest) or _NEGATED_PERIOD.search(rest):
            return missing
    if (
        operation != "prior_year_comparison"
        and re.search(r"\d", rest)
        or changes_calendar(rest)
        or _MONTH_DAY_RE.search(text)
        or _NEGATED_PERIOD.search(text[: operand.start()])
    ):
        return missing
    return TimeResolution(
        time_range=primary, comparison_time_range=baseline, granularity=TimeGranularity.month
    )


def recent_complete_months(reference_date: date, count: int) -> TimeRange:
    boundary = reference_date.replace(day=1)
    return TimeRange(
        period_type="custom", start=_shift_month(boundary, -count), end=boundary - timedelta(days=1)
    )


def contains_calendar_condition(text: str) -> bool:
    normalized = _normalize_two_digit_years(text)
    return contains_relative_period_expression(normalized) or any(
        pattern.search(normalized) for pattern in _CALENDAR_PERIOD_PATTERNS
    )


def proposal_month_edit(
    text: str,
    offered: TimeRange,
    *,
    reference_date: date | None = None,
) -> TimeRange | None:
    """Only infer an omitted year for a contiguous subset of the displayed months."""
    if reference_date:
        text = _analysis_calendar_text(text, reference_date)
    matches = list(_MONTH_RE.finditer(text))
    if (
        not matches
        or len(matches) > 2
        or any(not m[2].isdigit() and m[2] not in _CHINESE_MONTHS for m in matches)
    ):
        return None
    if not any(m.group(1) for m in matches):
        # A partial year, relative date or other numbers cannot be dropped from an edit.
        if re.search(r"[0-9年]", _MONTH_RE.sub("", text)) or contains_relative_period_expression(
            text
        ):
            return None
        month = _parse_month(matches[0].group(2))
        starts = [
            date(y, month, 1)
            for y in range(offered.start.year, offered.end.year + 1)
            if offered.start <= date(y, month, 1) <= offered.end
        ]
        if len(starts) != 1:
            return None
        text = text[: matches[0].start()] + str(starts[0].year) + "年" + text[matches[0].start() :]
        if len(matches) == 2 and _parse_month(matches[1].group(2)) < month:
            return None
        bounded = True
    else:
        bounded = False
    resolution = resolve_time_expression(
        text,
        reference_date=offered.end,
        compact_same_year_ranges=True,
        require_contiguous_months=True,
    )
    period = resolution.time_range
    if (
        not period
        or resolution.comparison_time_range
        or resolution.missing_slots
        or period.period_type not in {"month", "custom"}
        or len(matches) == 2
        and period.period_type != "custom"
        or bounded
        and not (offered.start <= period.start <= period.end <= offered.end)
    ):
        return None
    return period
