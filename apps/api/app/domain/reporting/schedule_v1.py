"""Immutable recurring-report schedule and run contracts."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.reporting.definition_v1 import (
    REPORT_TEMPLATE_V1_SCHEMA_VERSION,
    StandardReportDefinitionRefV1,
)
from app.domain.reporting.request_plan_v1 import ReportingPeriodRequestV1
from app.domain.reporting.snapshot_v4 import (
    REPORT_SNAPSHOT_V4_SCHEMA_VERSION,
    EffectiveReportSettingsV4,
)

REPORT_RECIPIENT_REVISION_V1_SCHEMA_VERSION = "report-recipient-revision.v1"
REPORT_SCHEDULE_V1_SCHEMA_VERSION = "report-schedule.v1"
REPORT_RUN_V1_SCHEMA_VERSION = "report-run.v1"
REPORT_SCHEDULE_CONFIRMATION_V1_SCHEMA_VERSION = "report-schedule-confirmation.v1"
SCHEDULED_REPORT_FROZEN_AUTHORIZATION_V1_SCHEMA_VERSION = "scheduled-report-frozen-authorization.v1"

ScheduleStatusV1 = Literal["draft", "active", "paused", "suspended", "archived"]
ReportRunStatusV1 = Literal[
    "planned",
    "waiting_for_data",
    "running",
    "generated",
    "delayed",
    "failed",
    "cancelled",
]


class ReportRecipientRevisionV1(ContractModel):
    schema_version: Literal[REPORT_RECIPIENT_REVISION_V1_SCHEMA_VERSION] = (
        REPORT_RECIPIENT_REVISION_V1_SCHEMA_VERSION
    )
    recipient_revision_id: ContractId
    revision: int = Field(default=1, ge=1)
    organization_id: ContractId
    recipient_actor_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=256)
    created_by_actor_id: ContractId
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def _created_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("recipient revision timestamp must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _recipients_are_unique(self) -> "ReportRecipientRevisionV1":
        if len(self.recipient_actor_ids) != len(set(self.recipient_actor_ids)):
            raise ValueError("recipient actor IDs must be unique")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.recipient_revision_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=canonical_sha256(self),
        )


class ReportRecurrenceV1(ContractModel):
    """Validated local recurrence; callers cannot submit cron text."""

    frequency: Literal["daily", "weekly", "monthly"]
    local_time: time
    weekday: int | None = Field(default=None, ge=0, le=6)
    day_of_month: int | None = Field(default=None, ge=1, le=28)

    @field_validator("local_time")
    @classmethod
    def _local_time_has_no_embedded_zone(cls, value: time) -> time:
        if value.tzinfo is not None:
            raise ValueError("recurrence local_time must use the schedule timezone")
        return value

    @model_validator(mode="after")
    def _shape_matches_frequency(self) -> "ReportRecurrenceV1":
        if self.frequency == "daily" and (
            self.weekday is not None or self.day_of_month is not None
        ):
            raise ValueError("daily recurrence cannot carry weekly/monthly selectors")
        if self.frequency == "weekly" and (self.weekday is None or self.day_of_month is not None):
            raise ValueError("weekly recurrence requires only weekday")
        if self.frequency == "monthly" and (self.day_of_month is None or self.weekday is not None):
            raise ValueError("monthly recurrence requires only day_of_month")
        return self


def latest_due_completed_period(
    *,
    recurrence: ReportRecurrenceV1,
    timezone: str,
    now: datetime,
    effective_after: datetime,
) -> ReportingPeriodRequestV1 | None:
    """Return the latest completed period whose recurrence is actually due."""

    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("schedule due clock must be timezone-aware")
    if effective_after.tzinfo is None or effective_after.utcoffset() is None:
        raise ValueError("schedule effective timestamp must be timezone-aware")
    try:
        zone = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("report schedule timezone is invalid") from exc

    local_now = now.astimezone(zone)
    due_date = local_now.date()
    if recurrence.frequency == "weekly":
        assert recurrence.weekday is not None
        due_date -= timedelta(days=(due_date.weekday() - recurrence.weekday) % 7)
    elif recurrence.frequency == "monthly":
        assert recurrence.day_of_month is not None
        due_date = due_date.replace(day=recurrence.day_of_month)

    due_at = datetime.combine(due_date, recurrence.local_time, tzinfo=zone)
    if due_at > local_now:
        if recurrence.frequency == "daily":
            due_date -= timedelta(days=1)
        elif recurrence.frequency == "weekly":
            due_date -= timedelta(days=7)
        else:
            due_date = _same_day_previous_month(due_date)
        due_at = datetime.combine(due_date, recurrence.local_time, tzinfo=zone)
    if due_at <= effective_after:
        return None

    if recurrence.frequency == "daily":
        period_end = due_date - timedelta(days=1)
        return ReportingPeriodRequestV1(
            period_type="day",
            period_start=period_end,
            period_end=period_end,
        )
    if recurrence.frequency == "weekly":
        period_end = due_date - timedelta(days=1)
        return ReportingPeriodRequestV1(
            period_type="week",
            period_start=period_end - timedelta(days=6),
            period_end=period_end,
        )

    period_end = due_date.replace(day=1) - timedelta(days=1)
    return ReportingPeriodRequestV1(
        period_type="month",
        period_start=period_end.replace(day=1),
        period_end=period_end,
    )


def _same_day_previous_month(value: date) -> date:
    if value.month == 1:
        return value.replace(year=value.year - 1, month=12)
    return value.replace(month=value.month - 1)


class ReportRetryPolicyV1(ContractModel):
    max_attempts: int = Field(default=1, ge=1, le=5)
    retry_delay_seconds: int = Field(default=60, ge=1, le=86_400)


class ScheduledReportFrozenAuthorizationV1(ContractModel):
    """Activation-time execution ceiling retained for every later run."""

    schema_version: Literal[SCHEDULED_REPORT_FROZEN_AUTHORIZATION_V1_SCHEMA_VERSION] = (
        SCHEDULED_REPORT_FROZEN_AUTHORIZATION_V1_SCHEMA_VERSION
    )
    organization_id: ContractId
    department_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=32)
    capability_keys: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=32)
    scope_grant: AuthorizedScopeGrant
    data_profile_ref: VersionedArtifactRefV1
    source_binding_ref: VersionedArtifactRefV1
    release_ref: RuntimeLineageRefV1
    report_profile_ref: VersionedArtifactRefV1
    template_ref: VersionedArtifactRefV1
    template_version: NonEmptyStr | None = None

    @field_validator("department_ids", "capability_keys")
    @classmethod
    def _sets_are_sorted_and_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != tuple(sorted(set(value))):
            raise ValueError("frozen authorization sets must be sorted and unique")
        return value

    @model_validator(mode="after")
    def _refs_are_closed(self) -> "ScheduledReportFrozenAuthorizationV1":
        grant = self.scope_grant
        if grant.scope_outcome not in {"full", "partial"}:
            raise ValueError("frozen authorization requires an executable scope grant")
        if (
            grant.source_binding_version not in self.release_ref.source_binding_versions
            or self.data_profile_ref not in self.release_ref.runtime_data_profile_refs
        ):
            raise ValueError("frozen authorization runtime refs do not close")
        return self


class ReportScheduleConfirmationV1(ContractModel):
    schema_version: Literal[REPORT_SCHEDULE_CONFIRMATION_V1_SCHEMA_VERSION] = (
        REPORT_SCHEDULE_CONFIRMATION_V1_SCHEMA_VERSION
    )
    confirmation_id: ContractId
    definition_ref: StandardReportDefinitionRefV1
    template_ref: VersionedArtifactRefV1
    template_version: NonEmptyStr | None = None
    preview_report_snapshot_ref: VersionedArtifactRefV1
    frozen_authorization: ScheduledReportFrozenAuthorizationV1 | None = None
    confirmed_by_actor_id: ContractId
    confirmed_at: datetime

    @field_validator("confirmed_at")
    @classmethod
    def _confirmed_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("schedule confirmation timestamp must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _confirmation_refs_are_typed(self) -> "ReportScheduleConfirmationV1":
        if self.template_ref.artifact_schema_version != REPORT_TEMPLATE_V1_SCHEMA_VERSION:
            raise ValueError("schedule confirmation requires a report template ref")
        if (
            self.preview_report_snapshot_ref.artifact_schema_version
            != REPORT_SNAPSHOT_V4_SCHEMA_VERSION
        ):
            raise ValueError("schedule activation requires a V4 preview snapshot")
        frozen = self.frozen_authorization
        if frozen is not None and (
            frozen.report_profile_ref.artifact_schema_version != "report-profile.v1"
            or frozen.template_ref != self.template_ref
            or frozen.template_version != self.template_version
        ):
            raise ValueError("schedule confirmation frozen refs do not match")
        return self


class ReportScheduleRefV1(VersionedArtifactRefV1):
    artifact_schema_version: Literal[REPORT_SCHEDULE_V1_SCHEMA_VERSION] = (
        REPORT_SCHEDULE_V1_SCHEMA_VERSION
    )


class ReportScheduleV1(ContractModel):
    schema_version: Literal[REPORT_SCHEDULE_V1_SCHEMA_VERSION] = REPORT_SCHEDULE_V1_SCHEMA_VERSION
    schedule_id: ContractId
    revision: int = Field(default=1, ge=1)
    organization_id: ContractId
    owner_actor_id: ContractId
    definition_ref: StandardReportDefinitionRefV1
    template_ref: VersionedArtifactRefV1
    template_version: NonEmptyStr | None = None
    recipient_revision_ref: VersionedArtifactRefV1
    timezone: NonEmptyStr
    recurrence: ReportRecurrenceV1
    readiness_deadline_minutes: int = Field(ge=1, le=10_080)
    retry_policy: ReportRetryPolicyV1 = Field(default_factory=ReportRetryPolicyV1)
    backfill_policy: Literal["latest_only"] = "latest_only"
    status: ScheduleStatusV1
    activation_confirmation: ReportScheduleConfirmationV1 | None = None
    suspension_reason_code: NonEmptyStr | None = None
    created_at: datetime
    archived_at: datetime | None = None
    supersedes: ReportScheduleRefV1 | None = None

    @field_validator("timezone")
    @classmethod
    def _timezone_is_registered(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("report schedule timezone is invalid") from exc
        return value

    @field_validator("created_at", "archived_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("report schedule timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _schedule_revision_is_closed(self) -> "ReportScheduleV1":
        if self.template_ref.artifact_schema_version != REPORT_TEMPLATE_V1_SCHEMA_VERSION:
            raise ValueError("schedule requires a pinned report template")
        if (
            self.recipient_revision_ref.artifact_schema_version
            != REPORT_RECIPIENT_REVISION_V1_SCHEMA_VERSION
        ):
            raise ValueError("schedule requires an effective recipient revision")
        if self.revision == 1 and self.supersedes is not None:
            raise ValueError("first schedule revision cannot supersede another revision")
        if self.revision > 1 and (
            self.supersedes is None
            or self.supersedes.artifact_id != self.schedule_id
            or self.supersedes.revision != self.revision - 1
        ):
            raise ValueError("schedule revision must supersede its immediate predecessor")
        if self.status == "active":
            confirmation = self.activation_confirmation
            if (
                confirmation is None
                or confirmation.definition_ref != self.definition_ref
                or confirmation.template_ref != self.template_ref
                or confirmation.template_version != self.template_version
            ):
                raise ValueError("active schedule requires matching preview confirmation")
        if self.status == "suspended" and self.suspension_reason_code is None:
            raise ValueError("suspended schedule requires a reason code")
        if self.status != "suspended" and self.suspension_reason_code is not None:
            raise ValueError("only suspended schedules carry a suspension reason")
        if self.status == "archived":
            if self.archived_at is None:
                raise ValueError("archived schedule requires archived_at")
        elif self.archived_at is not None:
            raise ValueError("only archived schedules carry archived_at")
        return self

    def to_ref(self) -> ReportScheduleRefV1:
        return ReportScheduleRefV1(
            artifact_id=self.schedule_id,
            revision=self.revision,
            artifact_hash=canonical_sha256(self),
        )


class ReportRunV1(ContractModel):
    """One immutable projection of a nominal scheduled-report run."""

    schema_version: Literal[REPORT_RUN_V1_SCHEMA_VERSION] = REPORT_RUN_V1_SCHEMA_VERSION
    run_id: ContractId
    revision: int = Field(default=1, ge=1)
    schedule_ref: ReportScheduleRefV1
    definition_ref: StandardReportDefinitionRefV1
    recipient_revision_ref: VersionedArtifactRefV1
    organization_id: ContractId
    owner_actor_id: ContractId
    nominal_period: ReportingPeriodRequestV1
    period_mode: Literal["completed"] = "completed"
    effective_settings: EffectiveReportSettingsV4
    readiness_deadline_at: datetime
    status: ReportRunStatusV1
    attempt: int = Field(default=0, ge=0, le=5)
    planned_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    report_snapshot_ref: VersionedArtifactRefV1 | None = None
    outcome_reason_code: NonEmptyStr | None = None

    @field_validator("readiness_deadline_at", "planned_at", "started_at", "finished_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("report run timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _run_state_is_closed(self) -> "ReportRunV1":
        if (
            self.recipient_revision_ref.artifact_schema_version
            != REPORT_RECIPIENT_REVISION_V1_SCHEMA_VERSION
        ):
            raise ValueError("run requires the frozen recipient revision")
        if self.nominal_period.period_end != self.nominal_period.natural_period_end:
            raise ValueError("scheduled run requires a completed natural period")
        if self.readiness_deadline_at <= self.planned_at:
            raise ValueError("readiness deadline must follow planned_at")
        terminal = self.status in {"generated", "delayed", "failed", "cancelled"}
        if terminal != (self.finished_at is not None):
            raise ValueError("terminal run status and finished_at must agree")
        if (
            self.status in {"running", "generated", "failed", "cancelled"}
            and self.started_at is None
        ):
            raise ValueError("started run state requires started_at")
        if self.status == "generated":
            if (
                self.report_snapshot_ref is None
                or self.report_snapshot_ref.artifact_schema_version
                != REPORT_SNAPSHOT_V4_SCHEMA_VERSION
            ):
                raise ValueError("generated run requires a V4 report snapshot")
        elif self.report_snapshot_ref is not None:
            raise ValueError("only generated runs carry a report snapshot")
        if self.status in {"delayed", "failed", "cancelled"} and self.outcome_reason_code is None:
            raise ValueError("non-generated terminal run requires an outcome reason")
        if self.status not in {"delayed", "failed", "cancelled"} and self.outcome_reason_code:
            raise ValueError("outcome reason is reserved for unsuccessful terminal runs")
        return self


__all__ = [
    "REPORT_RECIPIENT_REVISION_V1_SCHEMA_VERSION",
    "REPORT_RUN_V1_SCHEMA_VERSION",
    "REPORT_SCHEDULE_CONFIRMATION_V1_SCHEMA_VERSION",
    "REPORT_SCHEDULE_V1_SCHEMA_VERSION",
    "SCHEDULED_REPORT_FROZEN_AUTHORIZATION_V1_SCHEMA_VERSION",
    "ReportRecipientRevisionV1",
    "ReportRecurrenceV1",
    "ReportRetryPolicyV1",
    "ReportRunStatusV1",
    "ReportRunV1",
    "ReportScheduleConfirmationV1",
    "ReportScheduleRefV1",
    "ReportScheduleV1",
    "ScheduledReportFrozenAuthorizationV1",
    "ScheduleStatusV1",
    "latest_due_completed_period",
]
