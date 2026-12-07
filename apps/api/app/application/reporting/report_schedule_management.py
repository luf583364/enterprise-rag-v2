"""Application boundary for immutable report-schedule management."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4
from typing import Protocol

from app.application.access.effective_capability_service import AuthorizationContext
from app.application.access.report_artifact_scope_authorizer import ReportArtifactScopeAuthorizer
from app.application.reporting.report_schedule_coordinator import (
    ReportScheduleAdvanceResult,
    ReportScheduleCoordinator,
)
from app.domain.identity.models import UserStatus
from app.domain.reporting.schedule_v1 import (
    ReportRecipientRevisionV1,
    ReportRunV1,
    ReportScheduleConfirmationV1,
    ReportScheduleV1,
    ScheduledReportFrozenAuthorizationV1,
)
from app.domain.reporting.snapshot_v4 import ReportSnapshotV4
from app.infrastructure.persistence.sqlite_report_schedule_store import (
    ConcurrentReportRevisionError,
    SqliteReportScheduleStore,
)
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore
from app.schemas.report_schedules import (
    ReportRunHistoryResponse,
    ReportRunProjection,
    ReportScheduleBackfillRequest,
    ReportScheduleDraftRequest,
    ReportScheduleEditRequest,
    ReportScheduleListResponse,
    ReportSchedulePreviewRequest,
    ReportSchedulePreviewResponse,
    ReportScheduleProjection,
    ReportScheduleRecipientsRequest,
    ReportScheduleTemplateUpgradeRequest,
)


class ReportScheduleAccessDenied(PermissionError):
    pass


class ReportScheduleConflict(RuntimeError):
    pass


class ScheduledReportActivationScopeBuilder(Protocol):
    def freeze_activation_scope(
        self,
        *,
        actor: AuthorizationContext,
        schedule: ReportScheduleV1,
        definition,
        snapshot: ReportSnapshotV4,
        now: datetime,
    ) -> ScheduledReportFrozenAuthorizationV1: ...


class ReportScheduleManagementService:
    def __init__(
        self,
        *,
        organization_id: str,
        control_store: SqliteReportScheduleStore,
        report_store: SqliteReportStore,
        scope_authorizer: ReportArtifactScopeAuthorizer | None = None,
        coordinator: ReportScheduleCoordinator | None = None,
        activation_scope_builder: ScheduledReportActivationScopeBuilder | None = None,
        enabled: bool = True,
        clock=None,
    ) -> None:
        self._organization_id = organization_id
        self._control = control_store
        self._reports = report_store
        self._scope = scope_authorizer
        self._coordinator = coordinator
        self._activation_scope_builder = activation_scope_builder
        self._enabled = enabled
        self._clock = clock or (lambda: datetime.now(UTC))

    def list_schedules(
        self,
        *,
        actor: AuthorizationContext,
        status: str | None = None,
    ) -> ReportScheduleListResponse:
        self._require_manage(actor)
        schedules = self._control.list_current_schedules(
            organization_id=self._organization_id,
            status=status,
        )
        return ReportScheduleListResponse(
            items=tuple(self._project_schedule(item, actor) for item in schedules)
        )

    def get_schedule(
        self,
        schedule_id: str,
        *,
        actor: AuthorizationContext,
    ) -> ReportScheduleProjection:
        schedule = self._require_schedule(schedule_id, actor)
        return self._project_schedule(schedule, actor)

    def create_draft(
        self,
        request: ReportScheduleDraftRequest,
        *,
        actor: AuthorizationContext,
    ) -> ReportScheduleProjection:
        self._require_enabled()
        self._require_manage(actor)
        definition = self._control.get_definition(
            request.definition_ref.artifact_id,
            request.definition_ref.revision,
        )
        if (
            definition is None
            or definition.to_ref() != request.definition_ref
            or definition.organization_id != self._organization_id
            or not definition.is_schedulable
        ):
            raise ReportScheduleConflict("report definition is unavailable")
        _require_recurrence_matches_definition(request.recurrence, definition.granularity)
        now = self._now()
        recipient_id = f"report-recipients:{uuid4()}"
        recipients = ReportRecipientRevisionV1(
            recipient_revision_id=recipient_id,
            organization_id=self._organization_id,
            recipient_actor_ids=request.recipient_actor_ids,
            created_by_actor_id=actor.actor_id,
            created_at=now,
        )
        self._control.save_recipient_revision(recipients, expected_previous_revision=0)
        schedule = ReportScheduleV1(
            schedule_id=f"report-schedule:{uuid4()}",
            organization_id=self._organization_id,
            owner_actor_id=actor.actor_id,
            definition_ref=definition.to_ref(),
            template_ref=definition.template_ref,
            template_version=definition.template_version,
            recipient_revision_ref=recipients.to_ref(),
            timezone=request.timezone,
            recurrence=request.recurrence,
            readiness_deadline_minutes=request.readiness_deadline_minutes,
            retry_policy=request.retry_policy,
            status="draft",
            created_at=now,
        )
        self._save_revision(
            None,
            schedule,
            actor=actor,
            audit_events=(("create", "SCHEDULE_DRAFT_CREATED"),),
        )
        return self._project_schedule(schedule, actor)

    def preview(
        self,
        schedule_id: str,
        request: ReportSchedulePreviewRequest,
        *,
        actor: AuthorizationContext,
    ) -> ReportSchedulePreviewResponse:
        self._require_enabled()
        schedule = self._require_schedule(schedule_id, actor, request.expected_revision)
        definition = self._require_definition(schedule)
        snapshot = self._reports.get_snapshot_v4(
            request.preview_report_snapshot_id,
            revision=request.preview_report_snapshot_revision,
            actor_id=schedule.owner_actor_id,
        )
        if (
            snapshot is None
            or snapshot.report_family != definition.report_family_id
            or snapshot.report_profile_ref != definition.report_profile_ref
        ):
            raise ReportScheduleConflict("preview report does not match the schedule definition")
        render_identity = self._reports.get_snapshot_v4_render_identity(
            snapshot.report_snapshot_id,
            revision=snapshot.revision,
            actor_id=schedule.owner_actor_id,
        )
        expected_template = (
            schedule.template_ref.artifact_id,
            schedule.template_version or str(schedule.template_ref.revision),
        )
        if render_identity is None or render_identity[:2] != expected_template:
            raise ReportScheduleConflict("preview report does not use the pinned template revision")
        if self._scope is None:
            raise ReportScheduleConflict("current report scope validation is unavailable")
        self._scope.require_current_scope(
            actor=actor,
            snapshot=snapshot,
            action="report.schedule.preview",
        )
        return ReportSchedulePreviewResponse(
            schedule_id=schedule.schedule_id,
            schedule_revision=schedule.revision,
            definition_ref=schedule.definition_ref,
            template_ref=schedule.template_ref,
            preview_report_snapshot_ref=snapshot.to_ref(),
            authorized_scope_ref=snapshot.creator_provenance.authorization_ref,
            previewed_at=self._now(),
        )

    def activate(
        self,
        schedule_id: str,
        request: ReportSchedulePreviewRequest,
        *,
        actor: AuthorizationContext,
    ) -> ReportScheduleProjection:
        self._require_enabled()
        preview = self.preview(schedule_id, request, actor=actor)
        current = self._require_schedule(schedule_id, actor, request.expected_revision)
        definition = self._require_definition(current)
        _require_recurrence_matches_definition(
            current.recurrence,
            definition.granularity,
        )
        snapshot = self._reports.get_snapshot_v4(
            preview.preview_report_snapshot_ref.artifact_id,
            revision=preview.preview_report_snapshot_ref.revision,
            actor_id=current.owner_actor_id,
        )
        if snapshot is None:
            raise ReportScheduleConflict("preview report is unavailable")
        frozen_authorization = (
            self._activation_scope_builder.freeze_activation_scope(
                actor=actor,
                schedule=current,
                definition=definition,
                snapshot=snapshot,
                now=self._now(),
            )
            if self._activation_scope_builder is not None
            else None
        )
        confirmation = ReportScheduleConfirmationV1(
            confirmation_id=f"report-schedule-confirmation:{uuid4()}",
            definition_ref=preview.definition_ref,
            template_ref=preview.template_ref,
            template_version=current.template_version,
            preview_report_snapshot_ref=preview.preview_report_snapshot_ref,
            frozen_authorization=frozen_authorization,
            confirmed_by_actor_id=actor.actor_id,
            confirmed_at=self._now(),
        )
        updated = self._next_revision(
            current,
            status="active",
            activation_confirmation=confirmation,
            suspension_reason_code=None,
        )
        self._save_revision(
            current,
            updated,
            actor=actor,
            audit_events=(
                ("preview_confirm", "SCHEDULE_PREVIEW_CONFIRMED"),
                ("activate", "SCHEDULE_ACTIVATED"),
            ),
        )
        return self._project_schedule(updated, actor)

    def pause(self, schedule_id: str, expected_revision: int, *, actor: AuthorizationContext):
        self._require_enabled()
        current = self._require_schedule(schedule_id, actor, expected_revision)
        if current.status != "active":
            raise ReportScheduleConflict("only an active schedule can be paused")
        return self._update_state(current, actor, "paused", "pause", "SCHEDULE_PAUSED")

    def resume(self, schedule_id: str, expected_revision: int, *, actor: AuthorizationContext):
        self._require_enabled()
        current = self._require_schedule(schedule_id, actor, expected_revision)
        if current.status != "paused" or current.activation_confirmation is None:
            raise ReportScheduleConflict("schedule requires a confirmed preview before resume")
        return self._update_state(current, actor, "active", "resume", "SCHEDULE_RESUMED")

    def edit(
        self,
        schedule_id: str,
        request: ReportScheduleEditRequest,
        *,
        actor: AuthorizationContext,
    ) -> ReportScheduleProjection:
        self._require_enabled()
        current = self._require_schedule(schedule_id, actor, request.expected_revision)
        updated = self._next_revision(
            current,
            recurrence=request.recurrence,
            timezone=request.timezone,
            readiness_deadline_minutes=request.readiness_deadline_minutes,
            retry_policy=request.retry_policy,
            status="draft",
            activation_confirmation=None,
            suspension_reason_code=None,
        )
        self._save_revision(
            current,
            updated,
            actor=actor,
            audit_events=(("edit", "SCHEDULE_EDITED_REQUIRES_PREVIEW"),),
        )
        return self._project_schedule(updated, actor)

    def upgrade_template(
        self,
        schedule_id: str,
        request: ReportScheduleTemplateUpgradeRequest,
        *,
        actor: AuthorizationContext,
    ) -> ReportScheduleProjection:
        self._require_enabled()
        current = self._require_schedule(schedule_id, actor, request.expected_revision)
        definition = self._control.get_definition(
            request.definition_ref.artifact_id,
            request.definition_ref.revision,
        )
        if (
            definition is None
            or definition.to_ref() != request.definition_ref
            or definition.organization_id != current.organization_id
            or not definition.is_schedulable
        ):
            raise ReportScheduleConflict("report definition is unavailable")
        _require_recurrence_matches_definition(
            current.recurrence,
            definition.granularity,
        )
        updated = self._next_revision(
            current,
            definition_ref=definition.to_ref(),
            template_ref=definition.template_ref,
            template_version=definition.template_version,
            status="draft",
            activation_confirmation=None,
            suspension_reason_code=None,
        )
        self._save_revision(
            current,
            updated,
            actor=actor,
            audit_events=(("template_upgrade", "SCHEDULE_TEMPLATE_UPGRADED"),),
        )
        return self._project_schedule(updated, actor)

    def revise_recipients(
        self,
        schedule_id: str,
        request: ReportScheduleRecipientsRequest,
        *,
        actor: AuthorizationContext,
    ) -> ReportScheduleProjection:
        self._require_enabled()
        current = self._require_schedule(schedule_id, actor, request.expected_revision)
        previous = self._control.get_recipient_revision(
            current.recipient_revision_ref.artifact_id,
            current.recipient_revision_ref.revision,
        )
        if previous is None:
            raise ReportScheduleConflict("recipient revision is unavailable")
        recipients = ReportRecipientRevisionV1(
            recipient_revision_id=previous.recipient_revision_id,
            revision=previous.revision + 1,
            organization_id=current.organization_id,
            recipient_actor_ids=request.recipient_actor_ids,
            created_by_actor_id=actor.actor_id,
            created_at=self._now(),
        )
        self._control.save_recipient_revision(
            recipients,
            expected_previous_revision=previous.revision,
        )
        updated = self._next_revision(current, recipient_revision_ref=recipients.to_ref())
        self._save_revision(
            current,
            updated,
            actor=actor,
            audit_events=(("recipient_change", "SCHEDULE_RECIPIENTS_REVISED"),),
        )
        return self._project_schedule(updated, actor)

    def archive(self, schedule_id: str, expected_revision: int, *, actor: AuthorizationContext):
        self._require_enabled()
        current = self._require_schedule(schedule_id, actor, expected_revision)
        updated = self._next_revision(
            current,
            status="archived",
            archived_at=self._now(),
            suspension_reason_code=None,
        )
        self._save_revision(
            current,
            updated,
            actor=actor,
            audit_events=(("archive", "SCHEDULE_ARCHIVED"),),
        )
        return self._project_schedule(updated, actor)

    def list_runs(
        self,
        schedule_id: str,
        *,
        actor: AuthorizationContext,
    ) -> ReportRunHistoryResponse:
        self._require_schedule(schedule_id, actor)
        return ReportRunHistoryResponse(
            items=tuple(
                self._project_run(run) for run in self._control.list_runs_for_schedule(schedule_id)
            )
        )

    def retry_latest_backfill(
        self,
        schedule_id: str,
        request: ReportScheduleBackfillRequest,
        *,
        actor: AuthorizationContext,
    ) -> ReportScheduleAdvanceResult:
        self._require_enabled()
        schedule = self._require_schedule(schedule_id, actor, request.expected_revision)
        if self._coordinator is None:
            raise ReportScheduleConflict("schedule coordinator is unavailable")
        result = self._coordinator.advance_latest(schedule_id=schedule_id)
        self._control.append_audit(
            organization_id=schedule.organization_id,
            actor_id=actor.actor_id,
            action="backfill",
            resource_type="report_schedule",
            resource_id=schedule.schedule_id,
            resource_revision=schedule.revision,
            outcome=(
                "failed" if result.status in {"failed", "cancelled", "suspended"} else "succeeded"
            ),
            reason_code=result.reason_code,
            occurred_at=self._now(),
            details={
                "policy": schedule.backfill_policy,
                "run_id": result.run.run_id if result.run is not None else None,
            },
        )
        return result

    def _project_schedule(
        self,
        schedule: ReportScheduleV1,
        actor: AuthorizationContext,
    ) -> ReportScheduleProjection:
        definition = self._require_definition(schedule)
        runs = self._control.list_runs_for_schedule(schedule.schedule_id)
        scope_ref = None
        if schedule.activation_confirmation is not None:
            snapshot_ref = schedule.activation_confirmation.preview_report_snapshot_ref
            snapshot = self._reports.get_snapshot_v4(
                snapshot_ref.artifact_id,
                revision=snapshot_ref.revision,
                actor_id=schedule.owner_actor_id,
            )
            if snapshot is not None:
                scope_ref = snapshot.creator_provenance.authorization_ref
        return ReportScheduleProjection(
            schedule=schedule,
            definition_name=definition.display_name,
            pinned_template_ref=schedule.template_ref,
            authorized_scope_ref=scope_ref,
            version_count=len(self._control.list_schedule_revisions(schedule.schedule_id)),
            can_manage=actor.has_capability("report.schedule.manage"),
            action_reason=_schedule_reason(schedule),
            latest_run=self._project_run(runs[0]) if runs else None,
        )

    def _project_run(self, run: ReportRunV1) -> ReportRunProjection:
        quality = None
        delivery_status = "not_created"
        export_status = "not_requested"
        if run.report_snapshot_ref is not None:
            snapshot = self._reports.get_snapshot_v4(
                run.report_snapshot_ref.artifact_id,
                revision=run.report_snapshot_ref.revision,
                actor_id=run.owner_actor_id,
            )
            if snapshot is not None:
                quality = snapshot.quality
                delivery_status = _delivery_status(
                    self._control.list_latest_deliveries_for_snapshot(
                        report_snapshot_id=snapshot.report_snapshot_id,
                        report_snapshot_revision=snapshot.revision,
                    )
                )
                export_status = _export_status(
                    self._control.list_export_statuses_for_snapshot(snapshot.content_hash)
                )
        return ReportRunProjection(
            run=run,
            snapshot_quality=quality,
            delivery_status=delivery_status,
            export_status=export_status,
            status_reason=_safe_reason(run.outcome_reason_code),
        )

    def _require_schedule(
        self,
        schedule_id: str,
        actor: AuthorizationContext,
        expected_revision: int | None = None,
    ) -> ReportScheduleV1:
        self._require_manage(actor)
        schedule = self._control.get_schedule(schedule_id)
        if schedule is None or schedule.organization_id != self._organization_id:
            raise KeyError(schedule_id)
        if expected_revision is not None and schedule.revision != expected_revision:
            raise ReportScheduleConflict("schedule revision changed; refresh and retry")
        return schedule

    def _require_definition(self, schedule: ReportScheduleV1):
        definition = self._control.get_definition(
            schedule.definition_ref.artifact_id,
            schedule.definition_ref.revision,
        )
        if definition is None or definition.to_ref() != schedule.definition_ref:
            raise ReportScheduleConflict("report definition is unavailable")
        return definition

    @staticmethod
    def _require_manage(actor: AuthorizationContext) -> None:
        if actor.user_status is not UserStatus.ACTIVE or not actor.has_capability(
            "report.schedule.manage"
        ):
            raise ReportScheduleAccessDenied("report schedule management denied")

    def _require_enabled(self) -> None:
        if not self._enabled:
            raise ReportScheduleConflict("governed report schedule mutations are disabled")

    def _update_state(self, current, actor, status, action, reason):
        updated = self._next_revision(current, status=status, suspension_reason_code=None)
        self._save_revision(
            current,
            updated,
            actor=actor,
            audit_events=((action, reason),),
        )
        return self._project_schedule(updated, actor)

    def _next_revision(self, current: ReportScheduleV1, **updates) -> ReportScheduleV1:
        payload = current.model_dump(mode="python")
        payload.update(
            revision=current.revision + 1,
            supersedes=current.to_ref(),
            created_at=self._now(),
            archived_at=None,
        )
        payload.update(updates)
        return ReportScheduleV1.model_validate(payload)

    def _save_revision(
        self,
        current: ReportScheduleV1 | None,
        updated: ReportScheduleV1,
        *,
        actor: AuthorizationContext,
        audit_events: tuple[tuple[str, str], ...],
    ) -> None:
        try:
            self._control.save_schedule_with_audit(
                updated,
                expected_previous_revision=current.revision if current is not None else 0,
                actor_id=actor.actor_id,
                audit_events=audit_events,
                occurred_at=self._now(),
            )
        except ConcurrentReportRevisionError as exc:
            raise ReportScheduleConflict("schedule revision changed; refresh and retry") from exc

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("report schedule management clock must be timezone-aware")
        return value


def _delivery_status(deliveries) -> str:
    statuses = {item.status for item in deliveries}
    for status in ("failed", "queued", "delivered", "skipped"):
        if status in statuses:
            return status
    return "not_created"


def _require_recurrence_matches_definition(recurrence, granularity: str) -> None:
    expected_frequency = {
        "day": "daily",
        "week": "weekly",
        "month": "monthly",
    }[granularity]
    if recurrence.frequency != expected_frequency:
        raise ReportScheduleConflict(
            "schedule recurrence does not match the definition granularity"
        )


def _export_status(statuses: tuple[str, ...]) -> str:
    for status in ("running", "queued", "ready", "failed"):
        if status in statuses:
            return status
    return "not_requested"


def _safe_reason(reason_code: str | None) -> str | None:
    if reason_code is None:
        return None
    return {
        "DATA_READINESS_RETRY_NOT_DUE": "数据尚未就绪，系统会按计划重试。",
        "SCHEDULE_REQUIRES_COMPLETED_PERIOD": "仅支持已完成的自然周期。",
        "REPORT_ALREADY_GENERATED": "该周期报告已经生成。",
        "RUN_CANCELLED": "本次运行已取消。",
    }.get(reason_code, "本次运行未完成，请联系管理员查看审计记录。")


def _schedule_reason(schedule: ReportScheduleV1) -> str | None:
    if schedule.status == "draft":
        return "请预览并确认后启用。"
    if schedule.status == "suspended":
        return "当前授权或绑定已变化，请管理员复核。"
    return None


__all__ = [
    "ReportScheduleAccessDenied",
    "ReportScheduleConflict",
    "ReportScheduleManagementService",
]
