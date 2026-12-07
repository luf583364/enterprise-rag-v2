"""Immutable lifecycle and code-authoritative bootstrap for report definitions."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from app.application.access.effective_capability_service import AuthorizationContext
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.identity.models import UserStatus
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.reporting.definition_v1 import (
    REPORT_TEMPLATE_V1_SCHEMA_VERSION,
    StandardReportDefinitionV1,
)
from app.domain.reporting.request_plan_v1 import REPORT_PROFILE_V1_SCHEMA_VERSION
from app.domain.reporting.schedule_v1 import ReportScheduleV1
from app.domain.reporting.template_models import ReportRenderTemplateRegistry
from app.infrastructure.persistence.sqlite_report_schedule_store import (
    ConcurrentReportRevisionError,
    SqliteReportScheduleStore,
)
from app.schemas.report_definitions import (
    ReportDefinitionDraftRequest,
    ReportDefinitionListResponse,
    PublishedReportDefinitionListResponse,
    PublishedReportDefinitionOption,
)


class ReportDefinitionAccessDenied(PermissionError):
    pass


class ReportDefinitionConflict(RuntimeError):
    pass


class ReportDefinitionManagementService:
    def __init__(
        self,
        *,
        organization_id: str,
        store: SqliteReportScheduleStore,
        enabled: bool,
        templates: ReportRenderTemplateRegistry | None = None,
        clock=None,
    ) -> None:
        self._organization_id = organization_id
        self._store = store
        self._enabled = enabled
        self._templates = templates or ReportRenderTemplateRegistry()
        self._clock = clock or (lambda: datetime.now(UTC))

    def list_definitions(self, *, actor: AuthorizationContext) -> ReportDefinitionListResponse:
        self._require_manage(actor)
        return ReportDefinitionListResponse(
            items=self._store.list_latest_definitions(organization_id=self._organization_id)
        )

    def create_draft(
        self,
        request: ReportDefinitionDraftRequest,
        *,
        actor: AuthorizationContext,
    ) -> StandardReportDefinitionV1:
        self._require_enabled()
        self._require_manage(actor)
        definition = self._build_definition(
            definition_id=f"report-definition:{uuid4()}",
            request=request,
            actor_id=actor.actor_id,
            status="draft",
        )
        self._save(definition, 0, actor.actor_id, "definition_create", "DEFINITION_DRAFT_CREATED")
        return definition

    def list_published_for_scheduling(
        self, *, actor: AuthorizationContext
    ) -> PublishedReportDefinitionListResponse:
        if actor.user_status is not UserStatus.ACTIVE or not actor.has_capability(
            "report.schedule.manage"
        ):
            raise ReportDefinitionAccessDenied("published report definitions denied")
        definitions = self._store.list_latest_definitions(organization_id=self._organization_id)
        return PublishedReportDefinitionListResponse(
            items=tuple(
                PublishedReportDefinitionOption(
                    definition_ref=item.to_ref(),
                    display_name=item.display_name,
                    report_family_id=item.report_family_id,
                    granularity=item.granularity,
                    template_id=item.template_ref.artifact_id,
                    template_version=(item.template_version or str(item.template_ref.revision)),
                    locale=item.locale,
                    timezone=item.timezone,
                    currency=item.currency,
                )
                for item in definitions
                if item.status == "published"
            )
        )

    def publish(
        self, definition_id: str, expected_revision: int, *, actor: AuthorizationContext
    ) -> StandardReportDefinitionV1:
        self._require_enabled()
        self._require_manage(actor)
        current = self._require_latest(definition_id, expected_revision)
        if current.status != "draft":
            raise ReportDefinitionConflict("only a draft definition can be published")
        now = self._now()
        published = _next_definition(
            current,
            actor_id=actor.actor_id,
            now=now,
            status="published",
            published_at=now,
            retired_at=None,
        )
        self._save(
            published,
            current.revision,
            actor.actor_id,
            "definition_publish",
            "DEFINITION_PUBLISHED",
        )
        return published

    def retire(
        self, definition_id: str, expected_revision: int, *, actor: AuthorizationContext
    ) -> StandardReportDefinitionV1:
        self._require_enabled()
        self._require_manage(actor)
        current = self._require_latest(definition_id, expected_revision)
        if current.status != "published":
            raise ReportDefinitionConflict("only a published definition can be retired")
        now = self._now()
        retired = _next_definition(
            current,
            actor_id=actor.actor_id,
            now=now,
            status="retired",
            published_at=current.published_at,
            retired_at=now,
        )
        self._save(
            retired,
            current.revision,
            actor.actor_id,
            "definition_retire",
            "DEFINITION_RETIRED",
        )
        self._suspend_active_schedules(retired, now)
        return retired

    def bootstrap_sales_definitions(self) -> tuple[StandardReportDefinitionV1, ...]:
        """Idempotently seed the three server-owned sales definition families."""

        created = []
        now = self._now()
        for granularity, label in (
            ("day", "销售日报"),
            ("week", "销售周报"),
            ("month", "销售月报"),
        ):
            definition_id = f"report-definition:sales:{granularity}"
            existing = self._store.get_latest_definition(definition_id)
            if existing is not None:
                created.append(existing)
                continue
            request = ReportDefinitionDraftRequest(
                display_name=label,
                report_family_id="sales_standard_v1",
                granularity=granularity,
            )
            definition = self._build_definition(
                definition_id=definition_id,
                request=request,
                actor_id="system:report-definition-bootstrap",
                status="published",
                now=now,
            )
            try:
                self._store.save_definition_with_audit(
                    definition,
                    expected_previous_revision=0,
                    actor_id="system:report-definition-bootstrap",
                    action="definition_bootstrap",
                    reason_code="SALES_DEFINITION_BOOTSTRAPPED",
                    occurred_at=now,
                )
            except ConcurrentReportRevisionError:
                definition = self._store.get_latest_definition(definition_id)
                if definition is None:
                    raise
            created.append(definition)
        return tuple(created)

    def _build_definition(
        self,
        *,
        definition_id: str,
        request: ReportDefinitionDraftRequest,
        actor_id: str,
        status: str,
        now: datetime | None = None,
    ) -> StandardReportDefinitionV1:
        if request.report_family_id == "logistics_standard_v1":
            raise ReportDefinitionConflict("logistics report definitions are disabled")
        template = self._templates.for_report_type(request.report_family_id)
        timestamp = now or self._now()
        profile_payload = {
            "family": request.report_family_id,
            "granularity": request.granularity,
            "revision": 1,
        }
        return StandardReportDefinitionV1(
            definition_id=definition_id,
            organization_id=self._organization_id,
            display_name=request.display_name,
            report_family_id=request.report_family_id,
            granularity=request.granularity,
            report_profile_ref=VersionedArtifactRefV1(
                artifact_id=(f"report-profile:{request.report_family_id}:{request.granularity}"),
                artifact_schema_version=REPORT_PROFILE_V1_SCHEMA_VERSION,
                revision=1,
                artifact_hash=canonical_sha256(profile_payload),
            ),
            template_ref=VersionedArtifactRefV1(
                artifact_id=template.template_id,
                artifact_schema_version=REPORT_TEMPLATE_V1_SCHEMA_VERSION,
                revision=1,
                artifact_hash=canonical_sha256(template),
            ),
            template_version=template.template_version,
            status=status,
            locale=request.locale,
            timezone=request.timezone,
            currency=request.currency,
            created_by_actor_id=actor_id,
            created_at=timestamp,
            published_at=timestamp if status == "published" else None,
        )

    def _require_latest(self, definition_id: str, expected_revision: int):
        current = self._store.get_latest_definition(definition_id)
        if (
            current is None
            or current.organization_id != self._organization_id
            or current.revision != expected_revision
        ):
            raise ReportDefinitionConflict("definition revision changed; refresh and retry")
        return current

    def _save(self, definition, expected, actor_id, action, reason) -> None:
        try:
            self._store.save_definition_with_audit(
                definition,
                expected_previous_revision=expected,
                actor_id=actor_id,
                action=action,
                reason_code=reason,
                occurred_at=self._now(),
            )
        except ConcurrentReportRevisionError as exc:
            raise ReportDefinitionConflict(
                "definition revision changed; refresh and retry"
            ) from exc

    def _suspend_active_schedules(self, retired, now: datetime) -> None:
        for schedule in self._store.list_current_schedules(
            organization_id=self._organization_id,
            status="active",
        ):
            if schedule.definition_ref.artifact_id != retired.definition_id:
                continue
            payload = schedule.model_dump(mode="python")
            payload.update(
                revision=schedule.revision + 1,
                status="suspended",
                suspension_reason_code="REPORT_DEFINITION_RETIRED",
                supersedes=schedule.to_ref(),
                created_at=now,
            )
            suspended = ReportScheduleV1.model_validate(payload)
            self._store.save_schedule_with_audit(
                suspended,
                expected_previous_revision=schedule.revision,
                actor_id=retired.created_by_actor_id,
                audit_events=(("permission_loss_suspend", "REPORT_DEFINITION_RETIRED"),),
                occurred_at=now,
            )

    @staticmethod
    def _require_manage(actor: AuthorizationContext) -> None:
        if actor.user_status is not UserStatus.ACTIVE or not actor.has_capability(
            "report.template.manage"
        ):
            raise ReportDefinitionAccessDenied("report definition management denied")

    def _require_enabled(self) -> None:
        if not self._enabled:
            raise ReportDefinitionConflict("report definition mutations are disabled")

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("report definition management clock must be timezone-aware")
        return value


def _next_definition(current, *, actor_id: str, now: datetime, **updates):
    payload = current.model_dump(mode="python")
    payload.update(
        revision=current.revision + 1,
        supersedes=current.to_ref(),
        created_by_actor_id=actor_id,
        created_at=now,
    )
    payload.update(updates)
    return StandardReportDefinitionV1.model_validate(payload)


__all__ = [
    "ReportDefinitionAccessDenied",
    "ReportDefinitionConflict",
    "ReportDefinitionManagementService",
]
