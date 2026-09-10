"""Untrusted schedule commands and server-owned report-control projections."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.domain.agent_run.execution_result import ScopeGrantRef
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.reporting.definition_v1 import StandardReportDefinitionRefV1
from app.domain.reporting.schedule_v1 import (
    ReportRecurrenceV1,
    ReportRetryPolicyV1,
    ReportRunV1,
    ReportScheduleV1,
)


class _Dto(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ReportScheduleDraftRequest(_Dto):
    definition_ref: StandardReportDefinitionRefV1
    recurrence: ReportRecurrenceV1
    timezone: str = Field(min_length=1)
    readiness_deadline_minutes: int = Field(default=120, ge=1, le=10_080)
    retry_policy: ReportRetryPolicyV1 = Field(default_factory=ReportRetryPolicyV1)
    recipient_actor_ids: tuple[str, ...] = Field(min_length=1, max_length=256)


class ReportScheduleRevisionRequest(_Dto):
    expected_revision: int = Field(ge=1)


class ReportSchedulePreviewRequest(ReportScheduleRevisionRequest):
    preview_report_snapshot_id: str = Field(min_length=1)
    preview_report_snapshot_revision: int = Field(ge=1)


class ReportScheduleEditRequest(ReportScheduleRevisionRequest):
    recurrence: ReportRecurrenceV1
    timezone: str = Field(min_length=1)
    readiness_deadline_minutes: int = Field(ge=1, le=10_080)
    retry_policy: ReportRetryPolicyV1


class ReportScheduleTemplateUpgradeRequest(ReportScheduleRevisionRequest):
    definition_ref: StandardReportDefinitionRefV1


class ReportScheduleRecipientsRequest(ReportScheduleRevisionRequest):
    recipient_actor_ids: tuple[str, ...] = Field(min_length=1, max_length=256)


class ReportScheduleBackfillRequest(ReportScheduleRevisionRequest):
    pass


class ReportSchedulePreviewResponse(_Dto):
    schedule_id: str
    schedule_revision: int
    definition_ref: StandardReportDefinitionRefV1
    template_ref: VersionedArtifactRefV1
    preview_report_snapshot_ref: VersionedArtifactRefV1
    authorized_scope_ref: ScopeGrantRef
    previewed_at: datetime


class ReportRunProjection(_Dto):
    run: ReportRunV1
    snapshot_quality: str | None = None
    delivery_status: str
    export_status: str
    status_reason: str | None = None


class ReportScheduleProjection(_Dto):
    schedule: ReportScheduleV1
    definition_name: str
    pinned_template_ref: VersionedArtifactRefV1
    authorized_scope_ref: ScopeGrantRef | None = None
    version_count: int = Field(ge=1)
    can_manage: bool
    action_reason: str | None = None
    latest_run: ReportRunProjection | None = None


class ReportScheduleListResponse(_Dto):
    items: tuple[ReportScheduleProjection, ...]


class ReportRunHistoryResponse(_Dto):
    items: tuple[ReportRunProjection, ...]


class ReportScheduleBackfillResponse(_Dto):
    status: str
    reason_code: str
    run: ReportRunV1 | None = None


__all__ = [
    "ReportRunHistoryResponse",
    "ReportRunProjection",
    "ReportScheduleBackfillRequest",
    "ReportScheduleBackfillResponse",
    "ReportScheduleDraftRequest",
    "ReportScheduleEditRequest",
    "ReportScheduleListResponse",
    "ReportSchedulePreviewRequest",
    "ReportSchedulePreviewResponse",
    "ReportScheduleProjection",
    "ReportScheduleRecipientsRequest",
    "ReportScheduleRevisionRequest",
    "ReportScheduleTemplateUpgradeRequest",
]
