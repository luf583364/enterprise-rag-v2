"""Governed in-app effects for durable ReportSnapshotV4 revisions."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from urllib.parse import quote

from app.application.access.effective_capability_service import AuthorizationContext
from app.application.access.report_access_policy import ReportAccessDenied
from app.application.access.report_artifact_scope_authorizer import (
    ReportArtifactScopeAuthorizer,
    ReportArtifactScopeDenied,
)
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.identity.models import UserStatus
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.reporting.definition_v1 import StandardReportDefinitionV1
from app.domain.reporting.delivery_record_v1 import ReportDeliveryRecordV1
from app.domain.reporting.schedule_v1 import REPORT_RUN_V1_SCHEMA_VERSION, ReportRunV1
from app.domain.reporting.snapshot_v4 import ReportSnapshotV4
from app.infrastructure.persistence.sqlite_report_schedule_store import (
    ConcurrentReportRevisionError,
    SqliteReportScheduleStore,
)
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore
from app.schemas.report_notifications import (
    ReportNotificationBodyV1,
    ReportNotificationItemV1,
    ReportNotificationListV1,
    ReportNotificationOpenV1,
)


class CurrentRecipientAuthorizationResolver(Protocol):
    def resolve_current(self, actor_id: str) -> AuthorizationContext | None:
        """Resolve current identity and capabilities for one internal actor."""


@dataclass(frozen=True, slots=True)
class ReportDeliveryBatchResult:
    deliveries: tuple[ReportDeliveryRecordV1, ...]


class ReportInAppDeliveryService:
    """Create and read only in-app report effects after durable generation."""

    def __init__(
        self,
        *,
        control_store: SqliteReportScheduleStore,
        report_store: SqliteReportStore,
        authorization_resolver: CurrentRecipientAuthorizationResolver,
        scope_authorizer: ReportArtifactScopeAuthorizer,
    ) -> None:
        self._control = control_store
        self._reports = report_store
        self._authorization = authorization_resolver
        self._scope = scope_authorizer

    def deliver_generated(
        self,
        *,
        run_id: str,
        delivered_at: datetime,
    ) -> ReportDeliveryBatchResult:
        _require_aware(delivered_at)
        run, snapshot, definition = self._load_generated(run_id)
        recipients = self._delivery_recipients(run, snapshot)
        delivered: list[ReportDeliveryRecordV1] = []
        for recipient_actor_id in recipients:
            try:
                delivery = self._deliver_one(
                    run=run,
                    snapshot=snapshot,
                    recipient_actor_id=recipient_actor_id,
                    delivered_at=delivered_at,
                )
            except Exception:
                # An infrastructure failure for one recipient must not suppress
                # effects already completed for other authorized recipients.
                current = self._find_effect(run, snapshot, recipient_actor_id)
                if current is None:
                    continue
                if current.status == "queued":
                    try:
                        current = self._finish(
                            current,
                            snapshot,
                            status="failed",
                            reason_code="delivery_effect_failed",
                            occurred_at=delivered_at,
                        )
                    except Exception:
                        continue
                delivery = current
            delivered.append(delivery)
        # Loading the definition before effects proves that the frozen name is
        # still resolvable; bodies themselves remain read-time projections.
        _validate_definition_matches_run(definition, run)
        return ReportDeliveryBatchResult(deliveries=tuple(delivered))

    def list_notifications(
        self,
        *,
        actor: AuthorizationContext,
    ) -> ReportNotificationListV1:
        values: list[ReportNotificationItemV1] = []
        for delivery in self._control.list_latest_deliveries_for_recipient(actor.actor_id):
            if delivery.status != "delivered":
                continue
            try:
                snapshot = self._load_delivery_snapshot(delivery)
                self._authorize(
                    actor=actor,
                    recipient_actor_id=delivery.recipient_actor_id,
                    snapshot=snapshot,
                    action="report.notification.list",
                )
                values.append(self._project(delivery, snapshot))
            except (KeyError, ReportAccessDenied, ReportArtifactScopeDenied):
                continue
        values.sort(
            key=lambda item: (item.body.data_as_of, item.delivery_record_id),
            reverse=True,
        )
        return ReportNotificationListV1(
            items=tuple(values),
            unread_count=sum(item.opened_at is None for item in values),
        )

    def open_notification(
        self,
        *,
        delivery_record_id: str,
        actor: AuthorizationContext,
        opened_at: datetime,
    ) -> ReportNotificationOpenV1:
        _require_aware(opened_at)
        delivery = self._control.get_latest_delivery(delivery_record_id)
        if delivery is None or delivery.status != "delivered":
            raise KeyError(delivery_record_id)
        snapshot = self._load_delivery_snapshot(delivery)
        # Re-reading exact canonical HTML verifies durability and integrity at
        # the secure-open boundary without exposing it in the notification.
        html = self._reports.get_canonical_html_v4(
            snapshot.report_snapshot_id,
            revision=snapshot.revision,
        )
        if not html:
            raise KeyError(snapshot.report_snapshot_id)
        self._authorize(
            actor=actor,
            recipient_actor_id=delivery.recipient_actor_id,
            snapshot=snapshot,
            action="report.notification.open",
        )
        if delivery.opened_at is None:
            delivery = delivery.model_copy(
                update={"revision": delivery.revision + 1, "opened_at": opened_at}
            )
            try:
                self._save_with_audit(
                    delivery,
                    snapshot,
                    "delivery_opened",
                    "RECIPIENT_OPENED",
                    opened_at,
                )
            except ConcurrentReportRevisionError:
                current = self._control.get_latest_delivery(delivery_record_id)
                if current is None or current.opened_at is None:
                    raise
                delivery = current
        item = self._project(delivery, snapshot)
        return ReportNotificationOpenV1(
            notification=item,
            report_snapshot_id=snapshot.report_snapshot_id,
            report_snapshot_revision=snapshot.revision,
            secure_report_path=(
                f"/api/report-notifications/{quote(delivery.delivery_record_id, safe='')}/content"
            ),
        )

    def open_notification_content(
        self,
        *,
        delivery_record_id: str,
        actor: AuthorizationContext,
        opened_at: datetime,
    ) -> tuple[ReportNotificationOpenV1, bytes]:
        opened = self.open_notification(
            delivery_record_id=delivery_record_id,
            actor=actor,
            opened_at=opened_at,
        )
        content = self._reports.get_canonical_html_v4(
            opened.report_snapshot_id,
            revision=opened.report_snapshot_revision,
        )
        if not content:
            raise KeyError(opened.report_snapshot_id)
        return opened, content

    def _load_generated(
        self, run_id: str
    ) -> tuple[ReportRunV1, ReportSnapshotV4, StandardReportDefinitionV1]:
        run = self._control.get_run(run_id)
        if run is None or run.status != "generated" or run.report_snapshot_ref is None:
            raise ValueError("in-app delivery requires a generated report run")
        snapshot = self._reports.get_snapshot_v4(
            run.report_snapshot_ref.artifact_id,
            revision=run.report_snapshot_ref.revision,
        )
        if snapshot is None or snapshot.to_ref() != run.report_snapshot_ref:
            raise ValueError("generated run snapshot ref is unavailable or mismatched")
        html = self._reports.get_canonical_html_v4(
            snapshot.report_snapshot_id,
            revision=snapshot.revision,
        )
        if not html:
            raise ValueError("canonical HTML must be durable before in-app delivery")
        definition = self._control.get_definition(
            run.definition_ref.artifact_id,
            run.definition_ref.revision,
        )
        if definition is None:
            raise ValueError("generated report definition is unavailable")
        return run, snapshot, definition

    def _delivery_recipients(
        self,
        run: ReportRunV1,
        snapshot: ReportSnapshotV4,
    ) -> tuple[str, ...]:
        if snapshot.supersedes is not None:
            previous = self._control.list_latest_deliveries_for_snapshot(
                report_snapshot_id=snapshot.supersedes.artifact_id,
                report_snapshot_revision=snapshot.supersedes.revision,
            )
            for delivery in previous:
                previous_run = self._control.get_run(delivery.run_ref.artifact_id)
                if (
                    previous_run is None
                    or previous_run.definition_ref != run.definition_ref
                    or previous_run.schedule_ref.artifact_id != run.schedule_ref.artifact_id
                ):
                    raise ValueError(
                        "corrected report recipients require the same schedule and definition"
                    )
            return tuple(sorted({item.recipient_actor_id for item in previous}))
        recipients = self._control.get_recipient_revision(
            run.recipient_revision_ref.artifact_id,
            run.recipient_revision_ref.revision,
        )
        if recipients is None or recipients.organization_id != run.organization_id:
            raise ValueError("generated report recipient revision is unavailable or mismatched")
        return recipients.recipient_actor_ids

    def _deliver_one(
        self,
        *,
        run: ReportRunV1,
        snapshot: ReportSnapshotV4,
        recipient_actor_id: str,
        delivered_at: datetime,
    ) -> ReportDeliveryRecordV1:
        existing = self._find_effect(run, snapshot, recipient_actor_id)
        if existing is not None and existing.status != "queued":
            return existing
        base_revision = (snapshot.revision - 1) * 3 + 1
        delivery_record_id = _delivery_record_id(
            snapshot.report_snapshot_id,
            recipient_actor_id,
        )
        queued = existing or ReportDeliveryRecordV1(
            delivery_record_id=delivery_record_id,
            revision=base_revision,
            run_ref=_run_ref(run),
            report_snapshot_ref=snapshot.to_ref(),
            snapshot_quality=snapshot.quality,
            recipient_revision_ref=run.recipient_revision_ref,
            recipient_actor_id=recipient_actor_id,
            status="queued",
            queued_at=delivered_at,
        )
        if existing is None:
            try:
                self._save_with_audit(
                    queued,
                    snapshot,
                    "delivery_queued",
                    "CANONICAL_HTML_READY",
                    delivered_at,
                )
            except ConcurrentReportRevisionError:
                current = self._find_effect(run, snapshot, recipient_actor_id)
                if current is None:
                    raise
                if current.status != "queued":
                    return current
                queued = current
        try:
            actor = self._authorization.resolve_current(recipient_actor_id)
            if actor is None:
                raise ReportAccessDenied("report recipient is unavailable")
            self._authorize(
                actor=actor,
                recipient_actor_id=recipient_actor_id,
                snapshot=snapshot,
                action="report.delivery",
            )
        except (ReportAccessDenied, ReportArtifactScopeDenied):
            return self._finish(
                queued,
                snapshot,
                status="skipped",
                reason_code="recipient_access_denied",
                occurred_at=delivered_at,
            )
        except Exception:
            return self._finish(
                queued,
                snapshot,
                status="failed",
                reason_code="delivery_effect_failed",
                occurred_at=delivered_at,
            )
        return self._finish(
            queued,
            snapshot,
            status="delivered",
            reason_code=None,
            occurred_at=delivered_at,
        )

    def _finish(
        self,
        queued: ReportDeliveryRecordV1,
        snapshot: ReportSnapshotV4,
        *,
        status: str,
        reason_code: str | None,
        occurred_at: datetime,
    ) -> ReportDeliveryRecordV1:
        update: dict[str, object] = {
            "revision": queued.revision + 1,
            "status": status,
            "outcome_reason_code": reason_code,
        }
        if status == "delivered":
            update["delivered_at"] = occurred_at
        finished = queued.model_copy(update=update)
        self._save_with_audit(
            finished,
            snapshot,
            f"delivery_{status}",
            reason_code or "IN_APP_NOTIFICATION_STORED",
            occurred_at,
        )
        return finished

    def _save_with_audit(
        self,
        delivery: ReportDeliveryRecordV1,
        snapshot: ReportSnapshotV4,
        action: str,
        reason_code: str,
        occurred_at: datetime,
    ) -> None:
        outcome = {
            "delivery_failed": "failed",
            "delivery_skipped": "skipped",
            "delivery_queued": "submitted",
        }.get(action, "succeeded")
        self._control.save_delivery_with_audit(
            delivery,
            organization_id=self._load_run_organization(delivery),
            actor_id=delivery.recipient_actor_id,
            action=action,
            resource_revision=snapshot.revision,
            reason_code=reason_code,
            occurred_at=occurred_at,
            request_id=snapshot.request_ref.request_id,
            trace_id=snapshot.request_ref.trace_id,
            outcome=outcome,
            details={"snapshot_quality": snapshot.quality},
        )

    def _load_run_organization(self, delivery: ReportDeliveryRecordV1) -> str:
        run = self._control.get_run(delivery.run_ref.artifact_id)
        if run is None:
            raise ValueError("report delivery run is unavailable")
        return run.organization_id

    def _find_effect(
        self,
        run: ReportRunV1,
        snapshot: ReportSnapshotV4,
        recipient_actor_id: str,
    ) -> ReportDeliveryRecordV1 | None:
        for delivery in self._control.list_latest_deliveries_for_snapshot(
            report_snapshot_id=snapshot.report_snapshot_id,
            report_snapshot_revision=snapshot.revision,
        ):
            if delivery.recipient_actor_id == recipient_actor_id:
                return delivery
        return None

    def _load_delivery_snapshot(self, delivery: ReportDeliveryRecordV1) -> ReportSnapshotV4:
        snapshot = self._reports.get_snapshot_v4(
            delivery.report_snapshot_ref.artifact_id,
            revision=delivery.report_snapshot_ref.revision,
        )
        if snapshot is None or snapshot.to_ref() != delivery.report_snapshot_ref:
            raise KeyError(delivery.report_snapshot_ref.artifact_id)
        return snapshot

    def _authorize(
        self,
        *,
        actor: AuthorizationContext,
        recipient_actor_id: str,
        snapshot: ReportSnapshotV4,
        action: str,
    ) -> None:
        if (
            actor.actor_id != recipient_actor_id
            or actor.user_status is not UserStatus.ACTIVE
            or not actor.has_capability("report.read")
        ):
            raise ReportAccessDenied("report recipient access denied")
        self._scope.require_current_scope(actor=actor, snapshot=snapshot, action=action)

    def _project(
        self,
        delivery: ReportDeliveryRecordV1,
        snapshot: ReportSnapshotV4,
    ) -> ReportNotificationItemV1:
        run = self._control.get_run(delivery.run_ref.artifact_id)
        if run is None:
            raise KeyError(delivery.run_ref.artifact_id)
        definition = self._control.get_definition(
            run.definition_ref.artifact_id,
            run.definition_ref.revision,
        )
        if definition is None:
            raise KeyError(run.definition_ref.artifact_id)
        _validate_definition_matches_run(definition, run)
        prefix = "corrected_" if snapshot.supersedes is not None else ""
        material = tuple(
            item.message
            for item in snapshot.limitations
            if item.severity in {"warning", "blocking"}
        )[:16]
        body = ReportNotificationBodyV1(
            report_name=definition.display_name,
            period=snapshot.reporting_period.period_label,
            data_as_of=snapshot.data_as_of,
            status=f"{prefix}{snapshot.quality}",
            material_limitations=material,
            secure_link=(
                f"/api/report-notifications/{quote(delivery.delivery_record_id, safe='')}/content"
            ),
        )
        return ReportNotificationItemV1(
            delivery_record_id=delivery.delivery_record_id,
            delivery_revision=delivery.revision,
            opened_at=delivery.opened_at,
            body=body,
        )


def _delivery_record_id(report_snapshot_id: str, recipient_actor_id: str) -> str:
    digest = hashlib.sha256(
        f"{report_snapshot_id}\0{recipient_actor_id}\0in_app".encode()
    ).hexdigest()
    return f"report-delivery:{digest[:32]}"


def _run_ref(run: ReportRunV1) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=run.run_id,
        artifact_schema_version=REPORT_RUN_V1_SCHEMA_VERSION,
        revision=run.revision,
        artifact_hash=canonical_sha256(run),
    )


def _validate_definition_matches_run(
    definition: StandardReportDefinitionV1,
    run: ReportRunV1,
) -> None:
    if (
        definition.to_ref() != run.definition_ref
        or definition.organization_id != run.organization_id
    ):
        raise ValueError("report definition does not match generated run")


def _require_aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("report delivery timestamps must be timezone-aware")


__all__ = [
    "CurrentRecipientAuthorizationResolver",
    "ReportDeliveryBatchResult",
    "ReportInAppDeliveryService",
]
