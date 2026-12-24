"""Additive report-period selection; V1 payloads and hashes stay unchanged."""

from __future__ import annotations

from calendar import monthrange
from datetime import date, datetime, time, timedelta
import re
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import field_validator, model_validator

from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.agent_run.understanding import DeliverableSpec
from app.domain.analytics.time_model import (
    CURRENT_MONTH_TERMS,
    named_calendar_month_start,
    requests_report_cutoff,
)
from app.domain.query_routing.query_envelope import ContractModel
from app.domain.reporting.report_period_policy import ReportPeriodPolicyResult, ReportPeriodWindow
from app.domain.reporting.request_plan_v1 import ReportRequestPlanV1, StandardReportRequestV1


class ReportingPeriodRequestV2(ContractModel):
    schema_version: Literal["reporting-period-request.v2"] = "reporting-period-request.v2"
    period_type: Literal["day", "week", "month", "quarter", "half_year", "year", "custom"]
    period_mode: Literal["completed", "current_to_date", "rolling", "exact"]
    period_start: date
    period_end_exclusive: date
    granularity: Literal["day", "month"]
    comparison: Literal["previous_equivalent", "year_over_year", "none"] = "previous_equivalent"
    cutoff_at: datetime | None = None

    @field_validator("period_start", "period_end_exclusive", mode="before")
    @classmethod
    def _dates_only(cls, value):
        if isinstance(value, datetime):
            raise ValueError("report period requires calendar dates")
        return value

    @model_validator(mode="after")
    def _bounded_window(self):
        days = (self.period_end_exclusive - self.period_start).days
        if not 0 < days <= (367 if self.cutoff_at is not None else 366):
            raise ValueError("report period requires 1 to 366 days")
        if self.cutoff_at is not None and (
            self.cutoff_at.tzinfo is None or self.cutoff_at.utcoffset() is None
        ):
            raise ValueError("report cutoff must be timezone-aware")
        if self.period_type in {"quarter", "half_year", "year"} and self.granularity != "month":
            raise ValueError("long report periods require real monthly observations")
        return self

    @property
    def period_end(self) -> date:
        return self.period_end_exclusive - timedelta(days=1)


class StandardReportRequestV2(StandardReportRequestV1):
    schema_version: Literal["standard-report-request.v2"] = "standard-report-request.v2"
    main_period: ReportingPeriodRequestV2
    period_mode: Literal["completed", "current_to_date", "rolling", "exact"]
    deliverable_spec: DeliverableSpec

    @model_validator(mode="after")
    def _standard_selection_is_closed(self):
        if self.report_family_id != "sales_standard_v1":
            raise ValueError("V2 period selection is enabled for sales only")
        if self.period_mode != self.main_period.period_mode:
            raise ValueError("report period mode mismatch")
        if self.main_period.cutoff_at is not None:
            cutoff = self.main_period.cutoff_at.astimezone(ZoneInfo(self.timezone))
            if (cutoff - timedelta(microseconds=1)).date() + timedelta(
                days=1
            ) != self.main_period.period_end_exclusive or cutoff <= datetime.combine(
                self.main_period.period_start, time.min, ZoneInfo(self.timezone)
            ):
                raise ValueError("report cutoff does not match its calendar window")
        if self.deliverable_spec.response_mode not in {"report_only", "analysis_and_report"}:
            raise ValueError("standard report requires an explicit report delivery mode")
        if (
            self.report_profile_ref.artifact_schema_version != "report-profile.v1"
            or self.report_profile_ref.revision != 2
        ):
            raise ValueError("V2 request requires report profile revision 2")
        return self


class ReportRequestPlanV2(ReportRequestPlanV1):
    schema_version: Literal["report-request-plan.v2"] = "report-request-plan.v2"
    request: StandardReportRequestV2

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.report_request_plan_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.plan_hash,
        )


class ReportPeriodPolicyResultV2(ReportPeriodPolicyResult):
    schema_version: Literal["report-period-policy.v2"] = "report-period-policy.v2"
    comparison_window: ReportPeriodWindow | None
    comparison_unavailable_reason: (
        Literal["REPORT_COMPARISON_PROGRESS_UNAVAILABLE", "REPORT_COMPARISON_NOT_REQUESTED"] | None
    ) = None

    @model_validator(mode="after")
    def _windows_match_policy(self):
        if self.comparison_window is not None:
            if self.comparison_unavailable_reason is not None:
                raise ValueError("available comparison cannot carry a missing reason")
            return super()._windows_match_policy()
        if self.comparison_unavailable_reason is None:
            raise ValueError("missing comparison requires an explicit reason")
        zone = ZoneInfo(self.timezone)
        for boundary in (self.primary_window.start_at, self.primary_window.end_at_exclusive):
            if not isinstance(boundary.tzinfo, ZoneInfo) or boundary.tzinfo.key != zone.key:
                raise ValueError("report period boundary timezone mismatch")
        return self


def shift_calendar_months(value: date, offset: int) -> date:
    year, month = divmod(value.year * 12 + value.month - 1 + offset, 12)
    return value.replace(
        year=year, month=month + 1, day=min(value.day, monthrange(year, month + 1)[1])
    )


_RELATIVE = re.compile(
    r"(?:最近|近|过去)(?P<n>\d+|一|两|二|三|四|五|六|七|八|九|十|十二|半)?(?:个)?(?P<unit>天|日|周|星期|个月|月|季度|季|半年|年)"
)
_CN_NUMBERS = {
    "一": 1,
    "两": 2,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "十": 10,
    "十二": 12,
}
_DATE = re.compile(r"(?<!\d)(\d{4})[年/-](\d{1,2})[月/-](\d{1,2})日?(?!\d)")


def resolve_period_selection_v2(
    query: str, *, as_of: datetime, timezone: str
) -> ReportingPeriodRequestV2 | None:
    """Only unambiguous date phrases resolve; missing dates remain clarification."""
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("request time must be timezone-aware")
    today = as_of.astimezone(ZoneInfo(timezone)).date()
    text = "".join(query.split()).lower()
    cutoff = (
        as_of.astimezone(ZoneInfo(timezone))
        if requests_report_cutoff(text) or any(term in text for term in ("今天", "今日", "本日"))
        else None
    )
    cutoff_end = (
        (cutoff - timedelta(microseconds=1)).date() + timedelta(days=1)
        if cutoff is not None
        else today
    )
    comparison = (
        "year_over_year"
        if "同比" in text
        else "none"
        if any(t in text for t in ("不比较", "不用比较", "无需比较"))
        else "previous_equivalent"
    )
    dates = _DATE.findall(text)
    if dates and cutoff is not None:
        raise ValueError("as-of cutoff conflicts with explicit dates")
    if len(dates) == 2:
        start, end = (date(*(int(n) for n in parts)) for parts in dates)
        return ReportingPeriodRequestV2(
            period_type="custom",
            period_mode="exact",
            period_start=start,
            period_end_exclusive=end + timedelta(days=1),
            granularity="day" if (end - start).days <= 31 else "month",
            comparison=comparison,
        )
    matches = tuple(_RELATIVE.finditer(text))
    if len(matches) > 1 or len(dates) > 2:
        raise ValueError("ambiguous report periods")
    if matches:
        match = matches[0]
        raw_n = match["n"] or "一"
        if raw_n == "半" and match["unit"] == "年":
            n, unit = 1, "半年"
        else:
            n, unit = int(raw_n) if raw_n.isdigit() else _CN_NUMBERS.get(raw_n, 0), match["unit"]
        if n <= 0:
            raise ValueError("unresolved rolling duration")
        months = {"月": 1, "个月": 1, "季": 3, "季度": 3, "半年": 6, "年": 12}.get(unit)
        start = (
            shift_calendar_months(today, -n * months)
            if months
            else today - timedelta(days=n * (7 if unit in {"周", "星期"} else 1))
        )
        period_type = {
            "月": "month",
            "个月": "month",
            "季": "quarter",
            "季度": "quarter",
            "半年": "half_year",
            "年": "year",
            "周": "week",
            "星期": "week",
        }.get(unit, "day")
        return ReportingPeriodRequestV2(
            period_type=period_type,
            period_mode="rolling",
            period_start=start,
            period_end_exclusive=cutoff_end,
            granularity="month" if (today - start).days > 31 else "day",
            comparison=comparison,
            cutoff_at=cutoff,
        )
    explicit_month = re.search(r"(?<!\d)(\d{4})[年/-](\d{1,2})月?(?![\d/-])", text)
    named_month = (
        named_calendar_month_start(text, today) if not dates and not explicit_month else None
    )
    natural = []
    for names, kind, months in (
        (("上个月", "上月", *CURRENT_MONTH_TERMS, "月报", "月度报告", "月份报告"), "month", 1),
        (("上季度", "上个季度", "本季度", "这个季度", "季报"), "quarter", 3),
        (("上半年", "下半年", "半年度报告", "半年报"), "half_year", 6),
        (("去年", "今年", "年报", "年度报告"), "year", 12),
    ):
        if any(name in text for name in names):
            natural.append((kind, months))
    if named_month and ("year", 12) in natural and not any(t in text for t in ("年报", "年度报告")):
        natural.remove(("year", 12))
    if len(natural) > 1:
        raise ValueError("ambiguous natural report period")
    explicit_quarter = re.search(r"(?<!\d)(\d{4})(?:年第?([一二三四1-4])季度|[qQ]([1-4]))", text)
    explicit_half = re.search(r"(?<!\d)(\d{4})年(上|下)半年", text)
    explicit_year = re.search(r"(?<!\d)(\d{4})(?:年度|年)(?!\d|[一二三四上下])", text)
    if named_month is not None:
        if explicit_quarter or explicit_half:
            raise ValueError("ambiguous report periods")
        start, end = named_month, shift_calendar_months(named_month, 1)
        kind, mode = "month", "exact"
    elif explicit_quarter:
        token = explicit_quarter[2] or explicit_quarter[3]
        quarter = int(token) if token.isdigit() else _CN_NUMBERS[token]
        start = date(int(explicit_quarter[1]), (quarter - 1) * 3 + 1, 1)
        end, kind, mode = shift_calendar_months(start, 3), "quarter", "exact"
    elif explicit_half:
        start = date(int(explicit_half[1]), 1 if explicit_half[2] == "上" else 7, 1)
        end, kind, mode = shift_calendar_months(start, 6), "half_year", "exact"
    elif explicit_month and not dates:
        start = date(int(explicit_month[1]), int(explicit_month[2]), 1)
        end = shift_calendar_months(start, 1)
        kind, mode = "month", "exact"
    elif explicit_year and not dates:
        start = date(int(explicit_year[1]), 1, 1)
        end, kind, mode = start.replace(year=start.year + 1), "year", "exact"
    elif natural:
        kind, months = natural[0]
        current = today.replace(month=((today.month - 1) // months) * months + 1, day=1)
        is_current = (
            any(term in text for term in (*CURRENT_MONTH_TERMS, "本季度", "这个季度", "今年"))
            or cutoff is not None
            and not any(
                term in text
                for term in ("上月", "上个月", "上季度", "上个季度", "去年", "上半年", "下半年")
            )
        )
        if kind == "half_year" and "上半年" in text:
            start, end = today.replace(month=1, day=1), today.replace(month=7, day=1)
            if end > today:
                end = today
                is_current = True
        elif kind == "half_year" and "下半年" in text:
            start, end = today.replace(month=7, day=1), today
            is_current = True
        elif is_current:
            start, end = current, today
        else:
            start, end = shift_calendar_months(current, -months), current
        mode = "current_to_date" if is_current else "completed"
    elif any(term in text for term in ("上周", "上星期", "周报", "本周", "这周")):
        current = today - timedelta(days=today.weekday())
        is_current = (
            "本周" in text
            or "这周" in text
            or (cutoff is not None and "上周" not in text and "上星期" not in text)
        )
        start, end = (current, today) if is_current else (current - timedelta(days=7), current)
        kind, mode = "week", "current_to_date" if is_current else "completed"
    elif (
        cutoff is not None
        and any(term in text for term in ("今天", "今日", "本日", "日报"))
        and not dates
    ):
        start, end, kind, mode = today, today, "day", "current_to_date"
    elif dates or any(term in text for term in ("昨天", "昨日", "日报")):
        start = date(*(int(n) for n in dates[0])) if dates else today - timedelta(days=1)
        end, kind, mode = start + timedelta(days=1), "day", "exact" if dates else "completed"
    else:
        return None
    if end > today:
        raise ValueError("report includes an incomplete future period")
    if cutoff is not None:
        if mode != "current_to_date":
            raise ValueError("as-of cutoff conflicts with a completed period")
        end = cutoff_end
    return ReportingPeriodRequestV2(
        period_type=kind,
        period_mode=mode,
        period_start=start,
        period_end_exclusive=end,
        granularity="month" if kind in {"quarter", "half_year", "year"} else "day",
        comparison=comparison,
        cutoff_at=cutoff,
    )


def period_policy_v2(request: StandardReportRequestV2) -> ReportPeriodPolicyResultV2:
    period = request.main_period
    zone = ZoneInfo(request.timezone)
    start, end = period.period_start, period.period_end_exclusive
    if period.comparison == "year_over_year":
        previous_start, previous_end = (
            shift_calendar_months(start, -12),
            shift_calendar_months(end, -12),
        )
    elif period.period_mode == "rolling" or period.period_type == "custom":
        previous_start, previous_end = start - (end - start), start
    else:
        months = {"month": 1, "quarter": 3, "half_year": 6, "year": 12}.get(period.period_type)
        previous_start = (
            shift_calendar_months(start, -months)
            if months
            else start - timedelta(days=7 if period.period_type == "week" else 1)
        )
        previous_end = (
            previous_start + (end - start) if period.period_mode == "current_to_date" else start
        )

    def window(a, b):
        return ReportPeriodWindow(
            start_at=datetime.combine(a, time.min, zone),
            end_at_exclusive=datetime.combine(b, time.min, zone),
        )

    # Existing immutable report snapshots already support exact arbitrary windows.
    primary = window(start, end)
    if period.cutoff_at is not None:
        primary = ReportPeriodWindow(
            start_at=primary.start_at, end_at_exclusive=period.cutoff_at.astimezone(zone)
        )
        if period.comparison == "year_over_year":
            previous_cutoff = shift_calendar_months(primary.end_at_exclusive.date(), -12)
            comparison = ReportPeriodWindow(
                start_at=datetime.combine(previous_start, time.min, zone),
                end_at_exclusive=primary.end_at_exclusive.replace(
                    year=previous_cutoff.year, month=previous_cutoff.month, day=previous_cutoff.day
                ),
            )
        elif period.period_mode == "rolling":
            comparison = ReportPeriodWindow(
                start_at=primary.start_at - (primary.end_at_exclusive - primary.start_at),
                end_at_exclusive=primary.start_at,
            )
        else:
            comparison_start = datetime.combine(previous_start, time.min, zone)
            comparison = ReportPeriodWindow(
                start_at=comparison_start,
                end_at_exclusive=comparison_start + (primary.end_at_exclusive - primary.start_at),
            )
    else:
        comparison = window(previous_start, previous_end)
    unavailable = comparison.end_at_exclusive > primary.start_at
    return ReportPeriodPolicyResultV2(
        granularity=period.granularity,
        period_mode="exact",
        timezone=request.timezone,
        primary_window=primary,
        comparison_window=None if unavailable or period.comparison == "none" else comparison,
        comparison_unavailable_reason=(
            "REPORT_COMPARISON_NOT_REQUESTED"
            if period.comparison == "none"
            else "REPORT_COMPARISON_PROGRESS_UNAVAILABLE"
            if unavailable
            else None
        ),
    )
