"""Deterministic Query Routing resolver for governed report requests."""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, model_validator

from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.analytics.time_model import (
    CURRENT_MONTH_TERMS,
    named_calendar_month_start,
    requests_report_cutoff,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.lf_metric_intent import classify_lf_report_intent
from app.domain.query_routing.lf_metric_intent import report_response_mode
from app.domain.agent_run.understanding import DeliverableSpec
from app.domain.query_routing.query_envelope import (
    QueryEnvelope,
    QueryEnvelopeV2,
    has_historical_analysis_ref,
)
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV2
from app.domain.reporting.report_period_policy import (
    ReportPeriodUnavailableError,
    resolve_report_period,
)
from app.domain.reporting.request_plan_v1 import (
    REPORT_PROFILE_V1_SCHEMA_VERSION,
    AdHocReportRequestV1,
    ReportRequestPlanV1,
    ReportingPeriodRequestV1,
    StandardReportRequestV1,
)
from app.domain.reporting.request_plan_v2 import (
    ReportRequestPlanV2,
    StandardReportRequestV2,
    resolve_period_selection_v2,
)

REPORT_ANALYSIS_AUTHORIZATION_UNAVAILABLE = "REPORT_ANALYSIS_AUTHORIZATION_UNAVAILABLE"
AD_HOC_REPORT_VERSION_UNSUPPORTED = "AD_HOC_REPORT_VERSION_UNSUPPORTED"


def report_request_version_error(envelope: QueryEnvelope) -> str | None:
    if has_historical_analysis_ref(envelope) and type(envelope) is not QueryEnvelopeV2:
        return AD_HOC_REPORT_VERSION_UNSUPPORTED
    return None


_CN_DATE_RE = re.compile(r"(?P<year>\d{4})年(?P<month>\d{1,2})月(?P<day>\d{1,2})日")
_ISO_DATE_RE = re.compile(r"(?<!\d)(?P<year>\d{4})-(?P<month>\d{1,2})-(?P<day>\d{1,2})(?!\d)")
_ISO_MONTH_RE = re.compile(r"(?<!\d)(?P<year>\d{4})-(?P<month>\d{1,2})(?!-?\d)")


class ReportRequestResolution(BaseModel):
    """Typed outcome before RoutePlan composition and execution selection."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["not_report", "resolved", "clarify", "unsupported", "deferred"]
    request: StandardReportRequestV2 | StandardReportRequestV1 | AdHocReportRequestV1 | None = None
    report_scope_ref: str | None = None
    reason_code: str | None = None
    missing_requirement: str | None = None

    @model_validator(mode="after")
    def _outcome_is_closed(self) -> "ReportRequestResolution":
        if self.status == "resolved":
            if self.request is None or self.report_scope_ref is None:
                raise ValueError("resolved report request requires request and report scope")
        elif self.request is not None or self.report_scope_ref is not None:
            raise ValueError("unresolved report request cannot carry governed scope")
        if self.status == "clarify" and self.missing_requirement is None:
            raise ValueError("clarification requires one missing requirement")
        if self.status in {"unsupported", "deferred"} and self.reason_code is None:
            raise ValueError("terminal report outcome requires a reason code")
        return self

    def build_plan(
        self,
        *,
        query_envelope_ref: VersionedArtifactRefV1,
        route_plan_ref: VersionedArtifactRefV1,
        report_goal_id: str,
    ) -> ReportRequestPlanV1:
        """Bind a resolved request after the RoutePlan revision exists."""

        if self.status != "resolved" or self.request is None:
            raise ValueError("only a resolved report request can build a plan")
        payload = {
            "query_envelope_ref": query_envelope_ref.model_dump(mode="json"),
            "route_plan_ref": route_plan_ref.model_dump(mode="json"),
            "report_goal_id": report_goal_id,
            "request": self.request.model_dump(mode="json"),
        }
        plan_type = (
            ReportRequestPlanV2
            if isinstance(self.request, StandardReportRequestV2)
            else ReportRequestPlanV1
        )
        return plan_type(
            report_request_plan_id=f"report-request-plan:{canonical_sha256(payload)[:32]}",
            request_id=query_envelope_ref.artifact_id,
            trace_id=query_envelope_ref.artifact_id,
            query_envelope_ref=query_envelope_ref,
            route_plan_ref=route_plan_ref,
            report_goal_id=report_goal_id,
            request=self.request,
        )


class ReportRequestResolver:
    """Resolve standard reports and fail closed for historical ad-hoc reports."""

    def __init__(
        self, *, logistics_reports_enabled: bool = False, sales_interaction_enabled: bool = False
    ) -> None:
        self._logistics_reports_enabled = logistics_reports_enabled
        self._sales_interaction_enabled = sales_interaction_enabled

    def resolve(
        self,
        *,
        envelope: QueryEnvelope,
        authorized_scope_grant: AuthorizedScopeGrantV2 | None = None,
        context_query: str | None = None,
    ) -> ReportRequestResolution:
        version_error = report_request_version_error(envelope)
        if version_error:
            return ReportRequestResolution(status="unsupported", reason_code=version_error)
        if has_historical_analysis_ref(envelope):
            return self._resolve_ad_hoc(
                envelope=envelope,
                authorized_scope_grant=authorized_scope_grant,
            )

        raw_query = envelope.query_input.raw_query
        raw_signal = classify_lf_report_intent(
            raw_query, logistics_reports_enabled=self._logistics_reports_enabled
        )
        if raw_signal.reason_code == "REPORT_DELIVERY_DECLINED":
            return ReportRequestResolution(status="not_report")
        resolved_query = (
            context_query
            if self._sales_interaction_enabled and context_query and not raw_signal.requested
            else raw_query
        )
        signal = classify_lf_report_intent(
            resolved_query,
            logistics_reports_enabled=self._logistics_reports_enabled,
        )
        if not signal.requested:
            return ReportRequestResolution(status="not_report")
        if (
            self._sales_interaction_enabled
            and signal.family == "sales_standard_v1"
            and signal.reason_code in {None, "REPORT_GRANULARITY_NOT_SUPPORTED"}
        ):
            try:
                period = resolve_period_selection_v2(
                    raw_query,
                    as_of=envelope.request_context.received_at,
                    timezone=envelope.query_input.timezone,
                )
                if period is None and not raw_signal.requested and resolved_query != raw_query:
                    period = resolve_period_selection_v2(
                        resolved_query,
                        as_of=envelope.request_context.received_at,
                        timezone=envelope.query_input.timezone,
                    )
            except (ValueError, ZoneInfoNotFoundError):
                period = None
            if period is None:
                return ReportRequestResolution(
                    status="clarify",
                    reason_code="REPORT_EXACT_PERIOD_UNRESOLVED",
                    missing_requirement="time_scope",
                )
            payload = {"family": signal.family, "granularity": period.period_type, "revision": 2}
            request = StandardReportRequestV2(
                report_family_id=signal.family,
                main_period=period,
                period_mode=period.period_mode,
                timezone=envelope.query_input.timezone,
                locale=envelope.query_input.locale,
                deliverable_spec=DeliverableSpec(
                    response_mode=report_response_mode(resolved_query), report_mode="auto"
                ),
                report_profile_ref=VersionedArtifactRefV1(
                    artifact_id=f"report-profile:{signal.family}:{period.period_type}",
                    artifact_schema_version=REPORT_PROFILE_V1_SCHEMA_VERSION,
                    revision=2,
                    artifact_hash=canonical_sha256(payload),
                ),
            )
            return ReportRequestResolution(
                status="resolved",
                request=request,
                report_scope_ref=f"slot:report_scope:{canonical_sha256(request)[:24]}",
                reason_code="GOVERNED_STANDARD_REPORT_V2_RESOLVED",
            )
        if signal.reason_code == "REPORT_GRANULARITY_AMBIGUOUS":
            return ReportRequestResolution(
                status="clarify",
                reason_code=signal.reason_code,
                missing_requirement="report_scope",
            )
        if signal.reason_code is not None:
            return ReportRequestResolution(
                status="unsupported",
                reason_code=signal.reason_code,
            )
        if signal.family is None or signal.granularity is None:
            return ReportRequestResolution(
                status="clarify",
                reason_code="REPORT_SCOPE_UNRESOLVED",
                missing_requirement="report_scope",
            )

        query = "".join(envelope.query_input.raw_query.split()).lower()
        exact_date = _extract_exact_date(
            query,
            granularity=signal.granularity,
            reference_date=envelope.request_context.received_at.astimezone(
                ZoneInfo(envelope.query_input.timezone)
            ).date(),
        )
        current_to_date = requests_report_cutoff(query) or (
            signal.granularity == "month" and any(term in query for term in CURRENT_MONTH_TERMS)
        )
        if exact_date is _INVALID_EXACT_DATE:
            return ReportRequestResolution(
                status="clarify",
                reason_code="REPORT_EXACT_PERIOD_UNRESOLVED",
                missing_requirement="time_scope",
            )
        if current_to_date and exact_date is not None:
            return ReportRequestResolution(
                status="clarify",
                reason_code="REPORT_PERIOD_MODE_AMBIGUOUS",
                missing_requirement="time_scope",
            )
        period_mode: Literal["completed", "current_to_date", "exact"] = (
            "current_to_date"
            if current_to_date
            else "exact"
            if isinstance(exact_date, date)
            else "completed"
        )
        try:
            period = resolve_report_period(
                granularity=signal.granularity,
                period_mode=period_mode,
                as_of=envelope.request_context.received_at,
                timezone=envelope.query_input.timezone,
                exact_date=exact_date if isinstance(exact_date, date) else None,
            )
        except ReportPeriodUnavailableError as exc:
            return ReportRequestResolution(status="unsupported", reason_code=exc.code)
        except ValueError:
            if not current_to_date:
                raise
            # At a natural period boundary no positive interval has elapsed.
            return ReportRequestResolution(
                status="clarify",
                reason_code="REPORT_EXACT_PERIOD_UNRESOLVED",
                missing_requirement="time_scope",
            )
        start = period.primary_window.start_at.date()
        end = (period.primary_window.end_at_exclusive - timedelta(microseconds=1)).date()
        profile_payload = {
            "family": signal.family,
            "granularity": signal.granularity,
            "revision": 1,
        }
        profile_ref = VersionedArtifactRefV1(
            artifact_id=f"report-profile:{signal.family}:{signal.granularity}",
            artifact_schema_version=REPORT_PROFILE_V1_SCHEMA_VERSION,
            revision=1,
            artifact_hash=canonical_sha256(profile_payload),
        )
        request = StandardReportRequestV1(
            report_family_id=signal.family,
            main_period=ReportingPeriodRequestV1(
                period_type=signal.granularity,
                period_start=start,
                period_end=end,
            ),
            period_mode=period_mode,
            timezone=period.timezone,
            locale=envelope.query_input.locale,
            report_profile_ref=profile_ref,
        )
        return ReportRequestResolution(
            status="resolved",
            request=request,
            report_scope_ref=f"slot:report_scope:{canonical_sha256(request)[:24]}",
            reason_code="GOVERNED_STANDARD_REPORT_RESOLVED",
        )

    @staticmethod
    def _resolve_ad_hoc(
        *,
        envelope: QueryEnvelopeV2,
        authorized_scope_grant: AuthorizedScopeGrantV2 | None,
    ) -> ReportRequestResolution:
        requested_ref = envelope.requested_analysis_output_ref
        if (
            authorized_scope_grant is None
            or authorized_scope_grant.scope_outcome not in {"full", "partial"}
            or authorized_scope_grant.resolved_analysis_output_ref != requested_ref
            or authorized_scope_grant.authorized_analysis_output_ref != requested_ref
        ):
            return ReportRequestResolution(
                status="deferred",
                reason_code=REPORT_ANALYSIS_AUTHORIZATION_UNAVAILABLE,
            )
        ref = VersionedArtifactRefV1.model_validate(requested_ref.model_dump(mode="json"))
        request = AdHocReportRequestV1(authorized_analysis_output_ref=ref)
        return ReportRequestResolution(
            status="resolved",
            request=request,
            report_scope_ref=f"slot:report_scope:{canonical_sha256(request)[:24]}",
            reason_code="GOVERNED_AD_HOC_REPORT_RESOLVED",
        )


class _InvalidExactDate:
    pass


_INVALID_EXACT_DATE = _InvalidExactDate()


def _extract_exact_date(
    query: str,
    *,
    granularity: Literal["day", "week", "month"],
    reference_date: date,
) -> date | _InvalidExactDate | None:
    date_matches = [*_CN_DATE_RE.finditer(query), *_ISO_DATE_RE.finditer(query)]
    if len(date_matches) > 1:
        return _INVALID_EXACT_DATE
    if date_matches:
        match = date_matches[0]
        try:
            return date(
                int(match.group("year")),
                int(match.group("month")),
                int(match.group("day")),
            )
        except ValueError:
            return _INVALID_EXACT_DATE
    month_match = _ISO_MONTH_RE.search(query)
    try:
        month_start = (
            date(int(month_match["year"]), int(month_match["month"]), 1)
            if month_match
            else named_calendar_month_start(query, reference_date)
        )
    except ValueError:
        return _INVALID_EXACT_DATE
    if month_start is not None and granularity != "month":
        return _INVALID_EXACT_DATE
    return month_start
