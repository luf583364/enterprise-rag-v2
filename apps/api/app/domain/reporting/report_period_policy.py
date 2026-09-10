"""Deterministic day/week/month window policy for governed reports."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Literal, TypeAlias
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

ReportGranularity: TypeAlias = Literal["day", "week", "month"]
ReportPeriodMode: TypeAlias = Literal["completed", "current_to_date", "exact"]
REPORT_CURRENT_TO_DATE_COMPARISON_UNAVAILABLE = "REPORT_CURRENT_TO_DATE_COMPARISON_UNAVAILABLE"


class ReportPeriodUnavailableError(ValueError):
    """A natural-period comparison cannot be represented without widening it."""

    code = REPORT_CURRENT_TO_DATE_COMPARISON_UNAVAILABLE


class _PolicyModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ReportPeriodWindow(_PolicyModel):
    """One timezone-aware half-open reporting window."""

    start_at: datetime
    end_at_exclusive: datetime

    @field_validator("start_at", "end_at_exclusive")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("report period boundaries must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _window_is_ordered(self) -> "ReportPeriodWindow":
        if self.end_at_exclusive <= self.start_at:
            raise ValueError("report period window must have positive duration")
        return self

    @property
    def elapsed(self) -> timedelta:
        """Return real elapsed time, including timezone offset transitions."""

        return self.end_at_exclusive.astimezone(UTC) - self.start_at.astimezone(UTC)

    @property
    def local_elapsed(self) -> timedelta:
        """Return elapsed wall-clock time in the report timezone."""

        return self.end_at_exclusive.replace(tzinfo=None) - self.start_at.replace(tzinfo=None)


class ReportPeriodPolicyResult(_PolicyModel):
    granularity: ReportGranularity
    period_mode: ReportPeriodMode
    timezone: str
    primary_window: ReportPeriodWindow
    comparison_window: ReportPeriodWindow

    @model_validator(mode="after")
    def _windows_match_policy(self) -> "ReportPeriodPolicyResult":
        try:
            zone = ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("report period timezone is invalid") from exc
        for boundary in (
            self.primary_window.start_at,
            self.primary_window.end_at_exclusive,
            self.comparison_window.start_at,
            self.comparison_window.end_at_exclusive,
        ):
            if not isinstance(boundary.tzinfo, ZoneInfo) or boundary.tzinfo.key != zone.key:
                raise ValueError("report period boundary timezone mismatch")
        if self.comparison_window.end_at_exclusive > self.primary_window.start_at:
            raise ValueError("comparison window cannot overlap primary window")
        if self.period_mode == "current_to_date":
            expected_comparison_start = _midnight(
                previous_natural_period_start(
                    self.granularity,
                    self.primary_window.start_at.date(),
                ),
                zone,
            )
            if self.comparison_window.start_at != expected_comparison_start:
                raise ValueError(
                    "current-to-date comparison must start at the prior natural period"
                )
            if self.comparison_window.local_elapsed != self.primary_window.local_elapsed:
                raise ValueError("current-to-date comparison must have equal local elapsed time")
        return self


class ReportPeriodPolicy:
    """Resolve report windows without consulting a clock, source, or database."""

    def resolve(
        self,
        *,
        granularity: ReportGranularity,
        period_mode: ReportPeriodMode,
        as_of: datetime,
        timezone: str,
        exact_date: date | None = None,
    ) -> ReportPeriodPolicyResult:
        if granularity not in {"day", "week", "month"}:
            raise ValueError("unsupported report granularity")
        if period_mode not in {"completed", "current_to_date", "exact"}:
            raise ValueError("unsupported report period mode")
        if as_of.tzinfo is None or as_of.utcoffset() is None:
            raise ValueError("as_of must be timezone-aware")
        try:
            zone = ZoneInfo(timezone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("report period timezone is invalid") from exc
        if exact_date is not None and (
            not isinstance(exact_date, date) or isinstance(exact_date, datetime)
        ):
            raise ValueError("exact_date must be a calendar date")
        if period_mode == "exact" and exact_date is None:
            raise ValueError("exact report period requires exact_date")
        if period_mode != "exact" and exact_date is not None:
            raise ValueError("exact_date is accepted only for exact report periods")

        local_as_of = as_of.astimezone(zone)
        if period_mode == "completed":
            current_start_date = _natural_period_start(granularity, local_as_of.date())
            primary_start_date = previous_natural_period_start(granularity, current_start_date)
            comparison_start_date = previous_natural_period_start(granularity, primary_start_date)
            primary = _calendar_window(primary_start_date, current_start_date, zone)
            comparison = _calendar_window(
                comparison_start_date,
                primary_start_date,
                zone,
            )
        elif period_mode == "exact":
            primary_start_date = _natural_period_start(granularity, exact_date)
            primary_end_date = _next_period_start(granularity, primary_start_date)
            comparison_start_date = previous_natural_period_start(granularity, primary_start_date)
            primary = _calendar_window(primary_start_date, primary_end_date, zone)
            comparison = _calendar_window(
                comparison_start_date,
                primary_start_date,
                zone,
            )
        else:
            primary_start_date = _natural_period_start(granularity, local_as_of.date())
            primary_start = _midnight(primary_start_date, zone)
            if local_as_of <= primary_start:
                raise ValueError("current-to-date report requires positive elapsed time")
            primary = ReportPeriodWindow(
                start_at=primary_start,
                end_at_exclusive=local_as_of,
            )
            comparison = _current_to_date_comparison_window(
                granularity=granularity,
                primary_start=primary_start,
                primary_end=local_as_of,
                zone=zone,
            )

        return ReportPeriodPolicyResult(
            granularity=granularity,
            period_mode=period_mode,
            timezone=timezone,
            primary_window=primary,
            comparison_window=comparison,
        )


def resolve_report_period(
    *,
    granularity: ReportGranularity,
    period_mode: ReportPeriodMode,
    as_of: datetime,
    timezone: str,
    exact_date: date | None = None,
) -> ReportPeriodPolicyResult:
    """Functional entry point for callers that do not retain a policy object."""

    return ReportPeriodPolicy().resolve(
        granularity=granularity,
        period_mode=period_mode,
        as_of=as_of,
        timezone=timezone,
        exact_date=exact_date,
    )


def _natural_period_start(granularity: ReportGranularity, anchor: date) -> date:
    if granularity == "day":
        return anchor
    if granularity == "week":
        return anchor - timedelta(days=anchor.weekday())
    return anchor.replace(day=1)


def previous_natural_period_start(
    granularity: ReportGranularity,
    start: date,
) -> date:
    if granularity == "day":
        return start - timedelta(days=1)
    if granularity == "week":
        return start - timedelta(days=7)
    if start.month == 1:
        return date(start.year - 1, 12, 1)
    return date(start.year, start.month - 1, 1)


def _next_period_start(granularity: ReportGranularity, start: date) -> date:
    if granularity == "day":
        return start + timedelta(days=1)
    if granularity == "week":
        return start + timedelta(days=7)
    if start.month == 12:
        return date(start.year + 1, 1, 1)
    return date(start.year, start.month + 1, 1)


def _calendar_window(
    start: date,
    end_exclusive: date,
    zone: ZoneInfo,
) -> ReportPeriodWindow:
    return ReportPeriodWindow(
        start_at=_midnight(start, zone),
        end_at_exclusive=_midnight(end_exclusive, zone),
    )


def _current_to_date_comparison_window(
    *,
    granularity: ReportGranularity,
    primary_start: datetime,
    primary_end: datetime,
    zone: ZoneInfo,
) -> ReportPeriodWindow:
    comparison_start_date = previous_natural_period_start(granularity, primary_start.date())
    comparison_start = _midnight(comparison_start_date, zone)
    comparison_period_end = _midnight(primary_start.date(), zone)
    local_elapsed = primary_end.replace(tzinfo=None) - primary_start.replace(tzinfo=None)
    comparison_end_local = comparison_start.replace(tzinfo=None) + local_elapsed
    if comparison_end_local > comparison_period_end.replace(tzinfo=None):
        raise ReportPeriodUnavailableError(
            "prior natural period is shorter than the current local elapsed time"
        )
    comparison_end = _unambiguous_local_datetime(comparison_end_local, zone)
    return ReportPeriodWindow(
        start_at=comparison_start,
        end_at_exclusive=comparison_end,
    )


def _unambiguous_local_datetime(value: datetime, zone: ZoneInfo) -> datetime:
    candidates = []
    for fold in (0, 1):
        candidate = value.replace(tzinfo=zone, fold=fold)
        round_trip = candidate.astimezone(UTC).astimezone(zone)
        if round_trip.replace(tzinfo=None) == value and round_trip.fold == fold:
            candidates.append(candidate)
    instants = {candidate.astimezone(UTC) for candidate in candidates}
    if len(instants) != 1:
        raise ReportPeriodUnavailableError(
            "prior natural period local boundary is missing or ambiguous"
        )
    return candidates[0]


def _midnight(value: date, zone: ZoneInfo) -> datetime:
    return datetime.combine(value, time.min, tzinfo=zone)
