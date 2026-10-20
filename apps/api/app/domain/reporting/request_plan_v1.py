"""Routing-owned request sidecar for one governed report request.

The sidecar binds an exact QueryEnvelope, RoutePlan revision, and report Goal.
It deliberately carries no authorization grant, semantic metric selection,
execution plan, query, template, or delivery implementation detail.
"""

from __future__ import annotations

from calendar import monthrange
from datetime import date, datetime, timedelta
from typing import Annotated, Literal, TypeAlias
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.analysis_output_v2 import ANALYSIS_OUTPUT_ENVELOPE_V2
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import (
    QUERY_ENVELOPE_SCHEMA_VERSION,
    QUERY_ENVELOPE_V2_SCHEMA_VERSION,
    QUERY_ENVELOPE_V3_SCHEMA_VERSION,
    ContractId,
    ContractModel,
    NonEmptyStr,
)
from app.domain.query_routing.route_plan import (
    ROUTE_PLAN_SCHEMA_VERSION,
    ROUTE_PLAN_V2_SCHEMA_VERSION,
)

REPORT_REQUEST_PLAN_V1_SCHEMA_VERSION = "report-request-plan.v1"
REPORTING_PERIOD_REQUEST_V1_SCHEMA_VERSION = "reporting-period-request.v1"
REPORT_PROFILE_V1_SCHEMA_VERSION = "report-profile.v1"

_QUERY_ENVELOPE_SCHEMA_VERSIONS = frozenset(
    {
        QUERY_ENVELOPE_SCHEMA_VERSION,
        QUERY_ENVELOPE_V2_SCHEMA_VERSION,
        QUERY_ENVELOPE_V3_SCHEMA_VERSION,
    }
)
_ROUTE_PLAN_SCHEMA_VERSIONS = frozenset({ROUTE_PLAN_SCHEMA_VERSION, ROUTE_PLAN_V2_SCHEMA_VERSION})
ReportFamilyIdV1 = Literal["sales_standard_v1", "logistics_standard_v1"]
ReportPeriodTypeV1 = Literal["day", "week", "month"]
ReportPeriodModeV1 = Literal["completed", "current_to_date", "exact"]

__all__ = [
    "REPORT_REQUEST_PLAN_V1_SCHEMA_VERSION",
    "REPORTING_PERIOD_REQUEST_V1_SCHEMA_VERSION",
    "REPORT_PROFILE_V1_SCHEMA_VERSION",
    "AdHocReportRequestV1",
    "ReportFamilyIdV1",
    "ReportPeriodModeV1",
    "ReportPeriodTypeV1",
    "ReportRequestPlanRefV1",
    "ReportRequestPlanV1",
    "ReportRequestV1",
    "ReportingPeriodRequestV1",
    "StandardReportRequestV1",
]


class ReportingPeriodRequestV1(ContractModel):
    """One server-resolved primary report window, without comparison windows."""

    schema_version: Literal[REPORTING_PERIOD_REQUEST_V1_SCHEMA_VERSION] = (
        REPORTING_PERIOD_REQUEST_V1_SCHEMA_VERSION
    )
    period_type: ReportPeriodTypeV1
    period_start: date
    period_end: date

    @field_validator("period_start", "period_end", mode="before")
    @classmethod
    def _calendar_dates_only(cls, value: object) -> object:
        if isinstance(value, datetime):
            raise ValueError("report period boundaries must be calendar dates")
        return value

    @model_validator(mode="after")
    def _window_matches_period_type(self) -> "ReportingPeriodRequestV1":
        if self.period_end < self.period_start:
            raise ValueError("report period end cannot precede its start")
        if self.period_type == "day":
            if self.period_end != self.period_start:
                raise ValueError("daily report period must contain exactly one calendar date")
        elif self.period_type == "week":
            if self.period_start.weekday() != 0:
                raise ValueError("weekly report period must start on Monday")
            if not self.period_start <= self.period_end <= self.period_start + timedelta(days=6):
                raise ValueError("weekly report period must remain inside one calendar week")
        else:
            if self.period_start.day != 1 or (
                self.period_start.year,
                self.period_start.month,
            ) != (self.period_end.year, self.period_end.month):
                raise ValueError("monthly report period must remain inside one calendar month")
        return self

    @property
    def natural_period_end(self) -> date:
        if self.period_type == "day":
            return self.period_start
        if self.period_type == "week":
            return self.period_start + timedelta(days=6)
        return date(
            self.period_start.year,
            self.period_start.month,
            monthrange(self.period_start.year, self.period_start.month)[1],
        )


class StandardReportRequestV1(ContractModel):
    """Selection of one code-authoritative standard report profile."""

    kind: Literal["standard"] = "standard"
    report_family_id: ReportFamilyIdV1
    main_period: ReportingPeriodRequestV1
    period_mode: ReportPeriodModeV1
    timezone: NonEmptyStr
    locale: NonEmptyStr = Field(pattern=r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")
    report_profile_ref: VersionedArtifactRefV1

    @field_validator("timezone")
    @classmethod
    def _timezone_is_registered(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("standard report timezone is invalid") from exc
        return value

    @model_validator(mode="after")
    def _standard_selection_is_closed(self) -> "StandardReportRequestV1":
        if self.report_profile_ref.artifact_schema_version != REPORT_PROFILE_V1_SCHEMA_VERSION:
            raise ValueError("standard request requires a governed report profile schema")
        if self.period_mode in {"completed", "exact"} and (
            self.main_period.period_end != self.main_period.natural_period_end
        ):
            raise ValueError(
                f"{self.period_mode} report requires a complete calendar "
                f"{self.main_period.period_type}"
            )
        return self


class AdHocReportRequestV1(ContractModel):
    """Selection of one AnalysisOutput ref already admitted by authorization."""

    kind: Literal["ad_hoc"] = "ad_hoc"
    authorized_analysis_output_ref: VersionedArtifactRefV1

    @model_validator(mode="after")
    def _ref_is_an_analysis_output(self) -> "AdHocReportRequestV1":
        if (
            self.authorized_analysis_output_ref.artifact_schema_version
            != ANALYSIS_OUTPUT_ENVELOPE_V2
        ):
            raise ValueError("ad hoc request requires an authorized AnalysisOutput schema")
        return self


ReportRequestV1: TypeAlias = Annotated[
    StandardReportRequestV1 | AdHocReportRequestV1,
    Field(discriminator="kind"),
]


class ReportRequestPlanRefV1(VersionedArtifactRefV1):
    """Typed immutable ref to exactly one ReportRequestPlanV1 revision."""

    artifact_schema_version: Literal[REPORT_REQUEST_PLAN_V1_SCHEMA_VERSION] = (
        REPORT_REQUEST_PLAN_V1_SCHEMA_VERSION
    )


class ReportRequestPlanV1(ContractModel):
    """Strongly bound report Goal sidecar emitted beside a RoutePlan."""

    schema_version: Literal[REPORT_REQUEST_PLAN_V1_SCHEMA_VERSION] = (
        REPORT_REQUEST_PLAN_V1_SCHEMA_VERSION
    )
    report_request_plan_id: ContractId
    revision: int = Field(default=1, ge=1)
    request_id: ContractId
    trace_id: ContractId
    query_envelope_ref: VersionedArtifactRefV1
    route_plan_ref: VersionedArtifactRefV1
    report_goal_id: ContractId
    request: ReportRequestV1

    @model_validator(mode="after")
    def _authority_refs_are_exactly_typed(self) -> "ReportRequestPlanV1":
        if self.request_id != self.trace_id:
            raise ValueError("sidecar request_id must equal trace_id during compatibility rollout")
        if self.query_envelope_ref.artifact_schema_version not in (_QUERY_ENVELOPE_SCHEMA_VERSIONS):
            raise ValueError("sidecar requires a QueryEnvelope schema")
        if self.query_envelope_ref.artifact_id != self.request_id:
            raise ValueError("sidecar QueryEnvelope artifact id must equal request_id")
        if self.query_envelope_ref.revision != 1:
            raise ValueError("sidecar QueryEnvelope ref must identify revision 1")
        if self.route_plan_ref.artifact_schema_version not in _ROUTE_PLAN_SCHEMA_VERSIONS:
            raise ValueError("sidecar requires a RoutePlan schema")
        if isinstance(self.request, AdHocReportRequestV1) and (
            self.query_envelope_ref.artifact_schema_version != QUERY_ENVELOPE_V2_SCHEMA_VERSION
            or self.route_plan_ref.artifact_schema_version != ROUTE_PLAN_V2_SCHEMA_VERSION
        ):
            raise ValueError("ad hoc report requests require the V2 authorization chain")
        return self

    @property
    def plan_hash(self) -> str:
        return canonical_sha256(self)

    def to_ref(self) -> ReportRequestPlanRefV1:
        return ReportRequestPlanRefV1(
            artifact_id=self.report_request_plan_id,
            revision=self.revision,
            artifact_hash=self.plan_hash,
        )
