"""SQLite control-plane persistence for governed recurring reports."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Final
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.reporting.definition_v1 import StandardReportDefinitionV1
from app.domain.reporting.delivery_record_v1 import ReportDeliveryRecordV1
from app.domain.reporting.schedule_v1 import (
    ReportRecipientRevisionV1,
    ReportRunV1,
    ReportScheduleV1,
)
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import (
    ExportArtifactRow,
    ReportControlAuditEventRow,
    ReportDefinitionRevisionRow,
    ReportDeliveryRecordRow,
    ReportRecipientRevisionRow,
    ReportRunRow,
    ReportScheduleRevisionRow,
    ReportSnapshotV4Row,
)

REPORT_CONTROL_AUDIT_ACTIONS: Final[frozenset[str]] = frozenset(
    {
        "create",
        "preview_confirm",
        "activate",
        "pause",
        "resume",
        "edit",
        "template_upgrade",
        "recipient_change",
        "archive",
        "purge",
        "permission_loss_suspend",
        "delivery_queued",
        "delivery_delivered",
        "delivery_failed",
        "delivery_skipped",
        "delivery_opened",
        "request_resolved",
        "request_refused",
        "execution_submitted",
        "execution_completed",
        "execution_failed",
        "snapshot_created",
        "snapshot_reused",
        "snapshot_superseded",
        "backfill",
        "definition_create",
        "definition_publish",
        "definition_retire",
        "definition_bootstrap",
        "run_status_notice",
    }
)


class ConcurrentReportRevisionError(RuntimeError):
    pass


class ReportRunLeaseUnavailable(RuntimeError):
    pass


class SqliteReportScheduleStore:
    def __init__(self, session_factory: SessionFactory) -> None:
        self._sessions = session_factory

    def save_definition(
        self,
        definition: StandardReportDefinitionV1,
        *,
        expected_previous_revision: int,
    ) -> StandardReportDefinitionV1:
        if definition.revision != expected_previous_revision + 1:
            raise ConcurrentReportRevisionError("definition revision compare-and-swap failed")
        with self._sessions() as session:
            latest = session.scalar(
                select(ReportDefinitionRevisionRow.revision)
                .where(ReportDefinitionRevisionRow.definition_id == definition.definition_id)
                .order_by(ReportDefinitionRevisionRow.revision.desc())
                .limit(1)
            )
            if (latest or 0) != expected_previous_revision:
                raise ConcurrentReportRevisionError("definition revision compare-and-swap failed")
            session.add(_definition_row(definition))
            _commit_revision(session, "definition revision")
        return definition

    def get_definition(
        self, definition_id: str, revision: int
    ) -> StandardReportDefinitionV1 | None:
        with self._sessions() as session:
            row = session.get(ReportDefinitionRevisionRow, (definition_id, revision))
            if row is None:
                return None
            return _validated_payload(
                StandardReportDefinitionV1,
                row.payload_json,
                row.record_hash,
            )

    def get_latest_definition(self, definition_id: str) -> StandardReportDefinitionV1 | None:
        with self._sessions() as session:
            row = session.scalar(
                select(ReportDefinitionRevisionRow)
                .where(ReportDefinitionRevisionRow.definition_id == definition_id)
                .order_by(ReportDefinitionRevisionRow.revision.desc())
                .limit(1)
            )
        if row is None:
            return None
        return _validated_payload(StandardReportDefinitionV1, row.payload_json, row.record_hash)

    def list_latest_definitions(
        self, *, organization_id: str
    ) -> tuple[StandardReportDefinitionV1, ...]:
        with self._sessions() as session:
            rows = session.scalars(
                select(ReportDefinitionRevisionRow)
                .where(ReportDefinitionRevisionRow.organization_id == organization_id)
                .order_by(
                    ReportDefinitionRevisionRow.definition_id,
                    ReportDefinitionRevisionRow.revision.desc(),
                )
            ).all()
        latest: dict[str, StandardReportDefinitionV1] = {}
        for row in rows:
            latest.setdefault(
                row.definition_id,
                _validated_payload(
                    StandardReportDefinitionV1,
                    row.payload_json,
                    row.record_hash,
                ),
            )
        return tuple(latest[key] for key in sorted(latest))

    def save_definition_with_audit(
        self,
        definition: StandardReportDefinitionV1,
        *,
        expected_previous_revision: int,
        actor_id: str,
        action: str,
        reason_code: str,
        occurred_at: datetime,
    ) -> StandardReportDefinitionV1:
        if action not in REPORT_CONTROL_AUDIT_ACTIONS:
            raise ValueError("unsupported definition audit action")
        if definition.revision != expected_previous_revision + 1:
            raise ConcurrentReportRevisionError("definition revision compare-and-swap failed")
        with self._sessions() as session:
            latest = session.scalar(
                select(ReportDefinitionRevisionRow.revision)
                .where(ReportDefinitionRevisionRow.definition_id == definition.definition_id)
                .order_by(ReportDefinitionRevisionRow.revision.desc())
                .limit(1)
            )
            if (latest or 0) != expected_previous_revision:
                raise ConcurrentReportRevisionError("definition revision compare-and-swap failed")
            session.add(_definition_row(definition))
            session.add(
                _audit_row(
                    organization_id=definition.organization_id,
                    actor_id=actor_id,
                    action=action,
                    resource_type="report_definition",
                    resource_id=definition.definition_id,
                    resource_revision=definition.revision,
                    reason_code=reason_code,
                    occurred_at=occurred_at,
                )
            )
            _commit_revision(session, "definition revision")
        return definition

    def save_recipient_revision(
        self,
        recipients: ReportRecipientRevisionV1,
        *,
        expected_previous_revision: int,
    ) -> ReportRecipientRevisionV1:
        if recipients.revision != expected_previous_revision + 1:
            raise ConcurrentReportRevisionError("recipient revision compare-and-swap failed")
        with self._sessions() as session:
            latest = session.scalar(
                select(ReportRecipientRevisionRow.revision)
                .where(
                    ReportRecipientRevisionRow.recipient_revision_id
                    == recipients.recipient_revision_id
                )
                .order_by(ReportRecipientRevisionRow.revision.desc())
                .limit(1)
            )
            if (latest or 0) != expected_previous_revision:
                raise ConcurrentReportRevisionError("recipient revision compare-and-swap failed")
            session.add(_recipient_row(recipients))
            _commit_revision(session, "recipient revision")
        return recipients

    def get_recipient_revision(
        self, recipient_revision_id: str, revision: int
    ) -> ReportRecipientRevisionV1 | None:
        with self._sessions() as session:
            row = session.get(
                ReportRecipientRevisionRow,
                (recipient_revision_id, revision),
            )
            if row is None:
                return None
            return _validated_payload(
                ReportRecipientRevisionV1,
                row.payload_json,
                row.record_hash,
            )

    def save_schedule(
        self,
        schedule: ReportScheduleV1,
        *,
        expected_previous_revision: int,
    ) -> ReportScheduleV1:
        if schedule.revision != expected_previous_revision + 1:
            raise ConcurrentReportRevisionError("schedule revision compare-and-swap failed")
        with self._sessions() as session:
            current = session.scalar(
                select(ReportScheduleRevisionRow)
                .where(
                    ReportScheduleRevisionRow.schedule_id == schedule.schedule_id,
                    ReportScheduleRevisionRow.is_current.is_(True),
                )
                .limit(1)
            )
            current_revision = current.revision if current is not None else 0
            if current_revision != expected_previous_revision:
                raise ConcurrentReportRevisionError("schedule revision compare-and-swap failed")
            if current is not None:
                current.is_current = False
            session.add(_schedule_row(schedule))
            _commit_revision(session, "schedule revision")
        return schedule

    def save_schedule_with_audit(
        self,
        schedule: ReportScheduleV1,
        *,
        expected_previous_revision: int,
        actor_id: str,
        audit_events: tuple[tuple[str, str], ...],
        occurred_at: datetime,
        request_id: str | None = None,
        trace_id: str | None = None,
    ) -> ReportScheduleV1:
        """Commit one schedule revision and its mandatory audit events together."""

        if not audit_events or any(
            action not in REPORT_CONTROL_AUDIT_ACTIONS for action, _ in audit_events
        ):
            raise ValueError("schedule revision requires supported audit events")
        if schedule.revision != expected_previous_revision + 1:
            raise ConcurrentReportRevisionError("schedule revision compare-and-swap failed")
        with self._sessions() as session:
            current = session.scalar(
                select(ReportScheduleRevisionRow)
                .where(
                    ReportScheduleRevisionRow.schedule_id == schedule.schedule_id,
                    ReportScheduleRevisionRow.is_current.is_(True),
                )
                .limit(1)
            )
            current_revision = current.revision if current is not None else 0
            if current_revision != expected_previous_revision:
                raise ConcurrentReportRevisionError("schedule revision compare-and-swap failed")
            if current is not None:
                current.is_current = False
            session.add(_schedule_row(schedule))
            for action, reason_code in audit_events:
                session.add(
                    _audit_row(
                        organization_id=schedule.organization_id,
                        actor_id=actor_id,
                        action=action,
                        resource_type="report_schedule",
                        resource_id=schedule.schedule_id,
                        resource_revision=schedule.revision,
                        request_id=request_id,
                        trace_id=trace_id,
                        outcome="succeeded",
                        reason_code=reason_code,
                        occurred_at=occurred_at,
                    )
                )
            _commit_revision(session, "schedule revision")
        return schedule

    def get_schedule(
        self, schedule_id: str, revision: int | None = None
    ) -> ReportScheduleV1 | None:
        with self._sessions() as session:
            if revision is None:
                row = session.scalar(
                    select(ReportScheduleRevisionRow)
                    .where(
                        ReportScheduleRevisionRow.schedule_id == schedule_id,
                        ReportScheduleRevisionRow.is_current.is_(True),
                    )
                    .limit(1)
                )
            else:
                row = session.get(ReportScheduleRevisionRow, (schedule_id, revision))
            if row is None:
                return None
            return _validated_payload(ReportScheduleV1, row.payload_json, row.record_hash)

    def list_current_schedules(
        self, *, organization_id: str, status: str | None = None
    ) -> tuple[ReportScheduleV1, ...]:
        with self._sessions() as session:
            statement = select(ReportScheduleRevisionRow).where(
                ReportScheduleRevisionRow.organization_id == organization_id,
                ReportScheduleRevisionRow.is_current.is_(True),
            )
            if status is not None:
                statement = statement.where(ReportScheduleRevisionRow.status == status)
            rows = session.scalars(
                statement.order_by(
                    ReportScheduleRevisionRow.schedule_id,
                    ReportScheduleRevisionRow.revision,
                )
            ).all()
            return tuple(
                _validated_payload(ReportScheduleV1, row.payload_json, row.record_hash)
                for row in rows
            )

    def list_schedule_revisions(self, schedule_id: str) -> tuple[ReportScheduleV1, ...]:
        with self._sessions() as session:
            rows = session.scalars(
                select(ReportScheduleRevisionRow)
                .where(ReportScheduleRevisionRow.schedule_id == schedule_id)
                .order_by(ReportScheduleRevisionRow.revision.desc())
            ).all()
        return tuple(
            _validated_payload(ReportScheduleV1, row.payload_json, row.record_hash) for row in rows
        )

    def list_runs_for_schedule(self, schedule_id: str) -> tuple[ReportRunV1, ...]:
        with self._sessions() as session:
            rows = session.scalars(
                select(ReportRunRow)
                .where(ReportRunRow.schedule_id == schedule_id)
                .order_by(
                    ReportRunRow.nominal_period_end.desc(),
                    ReportRunRow.updated_at.desc(),
                )
            ).all()
        return tuple(
            _validated_payload(ReportRunV1, row.payload_json, row.record_hash) for row in rows
        )

    def list_export_statuses_for_snapshot(self, content_hash: str) -> tuple[str, ...]:
        with self._sessions() as session:
            return tuple(
                session.scalars(
                    select(ExportArtifactRow.status)
                    .where(ExportArtifactRow.snapshot_content_hash == content_hash)
                    .order_by(ExportArtifactRow.created_at.desc())
                ).all()
            )

    def create_run(self, run: ReportRunV1) -> ReportRunV1:
        if run.revision != 1:
            raise ConcurrentReportRevisionError("new report run must start at revision 1")
        with self._sessions() as session:
            session.add(_run_row(run))
            _commit_revision(session, "nominal report run")
        return run

    def get_run(self, run_id: str) -> ReportRunV1 | None:
        with self._sessions() as session:
            row = session.get(ReportRunRow, run_id)
            if row is None:
                return None
            return _validated_payload(ReportRunV1, row.payload_json, row.record_hash)

    def find_run_for_snapshot(self, snapshot_ref) -> ReportRunV1 | None:
        """Resolve the durable scheduled run that produced one exact snapshot ref."""

        with self._sessions() as session:
            rows = session.scalars(
                select(ReportRunRow)
                .where(ReportRunRow.status == "generated")
                .order_by(ReportRunRow.updated_at.desc())
            ).all()
        for row in rows:
            run = _validated_payload(ReportRunV1, row.payload_json, row.record_hash)
            if run.report_snapshot_ref == snapshot_ref:
                return run
        return None

    def replace_run(
        self,
        run: ReportRunV1,
        *,
        expected_row_version: int,
        worker_id: str,
        updated_at: datetime,
    ) -> ReportRunV1:
        if run.revision != expected_row_version + 1:
            raise ConcurrentReportRevisionError("run compare-and-swap failed")
        payload = run.model_dump(mode="json")
        updated_at_iso = _aware_iso(updated_at)
        values: dict[str, object | None] = {
            "row_version": run.revision,
            "status": run.status,
            "payload_json": payload,
            "record_hash": canonical_sha256(run),
            "updated_at": updated_at_iso,
        }
        if run.status != "running":
            values.update(lease_owner=None, lease_expires_at=None)
        with self._sessions() as session:
            changed = session.execute(
                update(ReportRunRow)
                .where(
                    ReportRunRow.run_id == run.run_id,
                    ReportRunRow.row_version == expected_row_version,
                    ReportRunRow.lease_owner == worker_id,
                    ReportRunRow.lease_expires_at > updated_at_iso,
                )
                .values(**values)
            ).rowcount
            if changed != 1:
                session.rollback()
                raise ConcurrentReportRevisionError("run compare-and-swap failed")
            session.commit()
        return run

    def claim_run_lease(
        self,
        *,
        run_id: str,
        expected_row_version: int,
        worker_id: str,
        now: datetime,
        lease_expires_at: datetime,
    ) -> None:
        now_iso = _aware_iso(now)
        lease_iso = _aware_iso(lease_expires_at)
        if lease_expires_at <= now:
            raise ValueError("run lease must expire after now")
        with self._sessions() as session:
            changed = session.execute(
                update(ReportRunRow)
                .where(
                    ReportRunRow.run_id == run_id,
                    ReportRunRow.row_version == expected_row_version,
                    ReportRunRow.status.in_(("planned", "waiting_for_data", "running")),
                    (ReportRunRow.lease_owner.is_(None))
                    | (ReportRunRow.lease_expires_at <= now_iso),
                )
                .values(lease_owner=worker_id, lease_expires_at=lease_iso)
            ).rowcount
            if changed != 1:
                session.rollback()
                raise ReportRunLeaseUnavailable(run_id)
            session.commit()

    def renew_run_lease(
        self,
        *,
        run_id: str,
        expected_row_version: int,
        worker_id: str,
        now: datetime,
        lease_expires_at: datetime,
    ) -> None:
        """Extend only the live lease held by the same worker and run revision."""

        now_iso = _aware_iso(now)
        lease_iso = _aware_iso(lease_expires_at)
        if lease_expires_at <= now:
            raise ValueError("run lease must expire after now")
        with self._sessions() as session:
            changed = session.execute(
                update(ReportRunRow)
                .where(
                    ReportRunRow.run_id == run_id,
                    ReportRunRow.row_version == expected_row_version,
                    ReportRunRow.lease_owner == worker_id,
                    ReportRunRow.lease_expires_at > now_iso,
                )
                .values(lease_expires_at=lease_iso)
            ).rowcount
            if changed != 1:
                session.rollback()
                raise ReportRunLeaseUnavailable(run_id)
            session.commit()

    def save_delivery(self, delivery: ReportDeliveryRecordV1) -> ReportDeliveryRecordV1:
        with self._sessions() as session:
            session.add(_delivery_row(delivery))
            _commit_revision(session, "report delivery revision")
        return delivery

    def save_delivery_with_audit(
        self,
        delivery: ReportDeliveryRecordV1,
        *,
        organization_id: str,
        actor_id: str,
        action: str,
        resource_revision: int,
        reason_code: str,
        occurred_at: datetime,
        details: dict[str, object] | None = None,
        request_id: str | None = None,
        trace_id: str | None = None,
        outcome: str = "succeeded",
    ) -> ReportDeliveryRecordV1:
        """Commit a delivery revision and its mandatory audit event together."""

        if action not in REPORT_CONTROL_AUDIT_ACTIONS:
            raise ValueError(f"unsupported report control audit action: {action}")
        with self._sessions() as session:
            session.add(_delivery_row(delivery))
            session.add(
                _audit_row(
                    organization_id=organization_id,
                    actor_id=actor_id,
                    action=action,
                    resource_type="report_delivery",
                    resource_id=delivery.delivery_record_id,
                    resource_revision=resource_revision,
                    request_id=request_id,
                    trace_id=trace_id,
                    outcome=outcome,
                    reason_code=reason_code,
                    occurred_at=occurred_at,
                    details=details,
                )
            )
            _commit_revision(session, "report delivery revision")
        return delivery

    def get_delivery(self, delivery_record_id: str, revision: int) -> ReportDeliveryRecordV1 | None:
        with self._sessions() as session:
            row = session.get(ReportDeliveryRecordRow, (delivery_record_id, revision))
            if row is None:
                return None
            return _validated_payload(
                ReportDeliveryRecordV1,
                row.payload_json,
                row.record_hash,
            )

    def get_latest_delivery(self, delivery_record_id: str) -> ReportDeliveryRecordV1 | None:
        with self._sessions() as session:
            row = session.scalar(
                select(ReportDeliveryRecordRow)
                .where(ReportDeliveryRecordRow.delivery_record_id == delivery_record_id)
                .order_by(ReportDeliveryRecordRow.revision.desc())
                .limit(1)
            )
            if row is None:
                return None
            return _validated_payload(
                ReportDeliveryRecordV1,
                row.payload_json,
                row.record_hash,
            )

    def list_latest_deliveries_for_recipient(
        self,
        recipient_actor_id: str,
    ) -> tuple[ReportDeliveryRecordV1, ...]:
        with self._sessions() as session:
            rows = session.scalars(
                select(ReportDeliveryRecordRow)
                .where(ReportDeliveryRecordRow.recipient_actor_id == recipient_actor_id)
                .order_by(
                    ReportDeliveryRecordRow.queued_at.desc(),
                    ReportDeliveryRecordRow.delivery_record_id,
                    ReportDeliveryRecordRow.revision.desc(),
                )
            ).all()
        latest: dict[str, ReportDeliveryRecordV1] = {}
        for row in rows:
            latest.setdefault(
                row.delivery_record_id,
                _validated_payload(
                    ReportDeliveryRecordV1,
                    row.payload_json,
                    row.record_hash,
                ),
            )
        return tuple(latest.values())

    def list_latest_deliveries_for_snapshot(
        self,
        *,
        report_snapshot_id: str,
        report_snapshot_revision: int,
    ) -> tuple[ReportDeliveryRecordV1, ...]:
        with self._sessions() as session:
            rows = session.scalars(
                select(ReportDeliveryRecordRow)
                .where(
                    ReportDeliveryRecordRow.payload_json["report_snapshot_ref"][
                        "artifact_id"
                    ].as_string()
                    == report_snapshot_id,
                    ReportDeliveryRecordRow.payload_json["report_snapshot_ref"][
                        "revision"
                    ].as_integer()
                    == report_snapshot_revision,
                )
                .order_by(
                    ReportDeliveryRecordRow.delivery_record_id,
                    ReportDeliveryRecordRow.revision.desc(),
                )
            ).all()
        latest: dict[str, ReportDeliveryRecordV1] = {}
        for row in rows:
            delivery = _validated_payload(
                ReportDeliveryRecordV1,
                row.payload_json,
                row.record_hash,
            )
            if (
                delivery.report_snapshot_ref.artifact_id == report_snapshot_id
                and delivery.report_snapshot_ref.revision == report_snapshot_revision
            ):
                latest.setdefault(delivery.delivery_record_id, delivery)
        return tuple(latest.values())

    def purge_snapshot_with_audit(
        self,
        *,
        report_snapshot_id: str,
        organization_id: str,
        actor_id: str,
        occurred_at: datetime,
        reason_code: str,
        export_root: Path | None = None,
        request_id: str | None = None,
        trace_id: str | None = None,
    ) -> int:
        """Delete one fully archived V4 series and append its audit atomically."""

        with self._sessions() as session:
            rows = session.scalars(
                select(ReportSnapshotV4Row).where(
                    ReportSnapshotV4Row.report_snapshot_id == report_snapshot_id
                )
            ).all()
            if not rows:
                raise KeyError(report_snapshot_id)
            if any(not row.is_archived for row in rows):
                raise ValueError("report snapshot must be archived before purge")
            export_rows = session.scalars(
                select(ExportArtifactRow).where(ExportArtifactRow.report_id == report_snapshot_id)
            ).all()
            export_paths = tuple(
                Path(row.file_path).resolve() for row in export_rows if row.file_path
            )
            staged_paths: list[tuple[Path, Path]] = []
            staging_dir: Path | None = None
            if export_paths:
                if export_root is None:
                    raise ValueError("report export root is required for purge")
                resolved_root = export_root.resolve()
                if any(
                    path == resolved_root or resolved_root not in path.parents
                    for path in export_paths
                ):
                    raise ValueError("report export path escapes the configured root")
                for path in export_paths:
                    if path.exists() and not path.is_file():
                        raise ValueError("report export path is not a file")
                staging_dir = resolved_root / ".purge-quarantine" / str(uuid4())
                staging_dir.mkdir(parents=True, exist_ok=False)
                try:
                    for index, path in enumerate(export_paths):
                        if not path.exists():
                            continue
                        staged = staging_dir / f"{index}-{path.name}"
                        path.replace(staged)
                        staged_paths.append((path, staged))
                except Exception:
                    _restore_staged_exports(staged_paths)
                    _remove_empty_staging(staging_dir)
                    raise
            revisions = tuple(sorted(row.revision for row in rows))
            try:
                for row in export_rows:
                    session.delete(row)
                for row in rows:
                    session.delete(row)
                session.add(
                    _audit_row(
                        organization_id=organization_id,
                        actor_id=actor_id,
                        action="purge",
                        resource_type="report_snapshot_v4",
                        resource_id=report_snapshot_id,
                        resource_revision=max(revisions),
                        request_id=request_id,
                        trace_id=trace_id,
                        outcome="succeeded",
                        reason_code=reason_code,
                        occurred_at=occurred_at,
                        details={
                            "purged_revisions": list(revisions),
                            "purged_export_artifacts": len(export_rows),
                            "delivery_history": "retained_as_tombstone",
                        },
                    )
                )
                session.commit()
            except Exception:
                session.rollback()
                _restore_staged_exports(staged_paths)
                if staging_dir is not None:
                    _remove_empty_staging(staging_dir)
                raise
        for _, staged in staged_paths:
            staged.unlink(missing_ok=True)
        if staging_dir is not None:
            _remove_empty_staging(staging_dir)
        return len(rows)

    def archive_snapshot_with_audit(
        self,
        *,
        report_snapshot_id: str,
        snapshot_owner_actor_id: str,
        organization_id: str,
        actor_id: str,
        occurred_at: datetime,
        reason_code: str,
        request_id: str | None = None,
        trace_id: str | None = None,
    ) -> None:
        """Archive one V4 series and append the control audit in one transaction."""

        occurred_at_iso = _aware_iso(occurred_at)
        with self._sessions() as session:
            rows = session.scalars(
                select(ReportSnapshotV4Row).where(
                    ReportSnapshotV4Row.report_snapshot_id == report_snapshot_id,
                    ReportSnapshotV4Row.created_by == snapshot_owner_actor_id,
                )
            ).all()
            if not rows:
                raise KeyError(report_snapshot_id)
            for row in rows:
                row.is_archived = True
                row.archived_at = occurred_at_iso
                row.archived_by = snapshot_owner_actor_id
            session.add(
                _audit_row(
                    organization_id=organization_id,
                    actor_id=actor_id,
                    action="archive",
                    resource_type="report_snapshot_v4",
                    resource_id=report_snapshot_id,
                    resource_revision=max(row.revision for row in rows),
                    request_id=request_id,
                    trace_id=trace_id,
                    outcome="succeeded",
                    reason_code=reason_code,
                    occurred_at=occurred_at,
                )
            )
            session.commit()

    def append_audit(
        self,
        *,
        organization_id: str,
        actor_id: str,
        action: str,
        resource_type: str,
        resource_id: str,
        resource_revision: int | None,
        reason_code: str,
        occurred_at: datetime,
        details: dict[str, object] | None = None,
        request_id: str | None = None,
        trace_id: str | None = None,
        outcome: str = "succeeded",
    ) -> str:
        if action not in REPORT_CONTROL_AUDIT_ACTIONS:
            raise ValueError(f"unsupported report control audit action: {action}")
        event_id = f"report-audit:{uuid4()}"
        with self._sessions() as session:
            session.add(
                _audit_row(
                    audit_event_id=event_id,
                    organization_id=organization_id,
                    actor_id=actor_id,
                    action=action,
                    resource_type=resource_type,
                    resource_id=resource_id,
                    resource_revision=resource_revision,
                    request_id=request_id,
                    trace_id=trace_id,
                    outcome=outcome,
                    reason_code=reason_code,
                    occurred_at=occurred_at,
                    details=details,
                )
            )
            session.commit()
        return event_id


def _audit_row(
    *,
    organization_id: str,
    actor_id: str,
    action: str,
    resource_type: str,
    resource_id: str,
    resource_revision: int | None,
    reason_code: str,
    occurred_at: datetime,
    request_id: str | None = None,
    trace_id: str | None = None,
    outcome: str = "succeeded",
    details: dict[str, object] | None = None,
    audit_event_id: str | None = None,
) -> ReportControlAuditEventRow:
    if not outcome:
        raise ValueError("report control audit outcome must not be empty")
    return ReportControlAuditEventRow(
        audit_event_id=audit_event_id or f"report-audit:{uuid4()}",
        organization_id=organization_id,
        actor_id=actor_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        resource_revision=resource_revision,
        request_id=request_id,
        trace_id=trace_id,
        outcome=outcome,
        reason_code=reason_code,
        occurred_at=_aware_iso(occurred_at),
        details_json=details or {},
    )


def _definition_row(definition: StandardReportDefinitionV1) -> ReportDefinitionRevisionRow:
    return ReportDefinitionRevisionRow(
        definition_id=definition.definition_id,
        revision=definition.revision,
        organization_id=definition.organization_id,
        status=definition.status,
        report_family_id=definition.report_family_id,
        template_id=definition.template_ref.artifact_id,
        template_revision=definition.template_ref.revision,
        payload_json=definition.model_dump(mode="json"),
        record_hash=canonical_sha256(definition),
        created_at=definition.created_at.isoformat(),
    )


def _recipient_row(recipients: ReportRecipientRevisionV1) -> ReportRecipientRevisionRow:
    return ReportRecipientRevisionRow(
        recipient_revision_id=recipients.recipient_revision_id,
        revision=recipients.revision,
        organization_id=recipients.organization_id,
        payload_json=recipients.model_dump(mode="json"),
        record_hash=canonical_sha256(recipients),
        created_at=recipients.created_at.isoformat(),
    )


def _schedule_row(schedule: ReportScheduleV1) -> ReportScheduleRevisionRow:
    return ReportScheduleRevisionRow(
        schedule_id=schedule.schedule_id,
        revision=schedule.revision,
        organization_id=schedule.organization_id,
        owner_actor_id=schedule.owner_actor_id,
        definition_id=schedule.definition_ref.artifact_id,
        definition_revision=schedule.definition_ref.revision,
        recipient_revision_id=schedule.recipient_revision_ref.artifact_id,
        recipient_revision=schedule.recipient_revision_ref.revision,
        status=schedule.status,
        is_current=True,
        payload_json=schedule.model_dump(mode="json"),
        record_hash=canonical_sha256(schedule),
        created_at=schedule.created_at.isoformat(),
    )


def _run_row(run: ReportRunV1) -> ReportRunRow:
    return ReportRunRow(
        run_id=run.run_id,
        row_version=run.revision,
        schedule_id=run.schedule_ref.artifact_id,
        schedule_revision=run.schedule_ref.revision,
        organization_id=run.organization_id,
        owner_actor_id=run.owner_actor_id,
        nominal_period_start=run.nominal_period.period_start.isoformat(),
        nominal_period_end=run.nominal_period.period_end.isoformat(),
        status=run.status,
        payload_json=run.model_dump(mode="json"),
        record_hash=canonical_sha256(run),
        lease_owner=None,
        lease_expires_at=None,
        updated_at=run.planned_at.isoformat(),
    )


def _delivery_row(delivery: ReportDeliveryRecordV1) -> ReportDeliveryRecordRow:
    return ReportDeliveryRecordRow(
        delivery_record_id=delivery.delivery_record_id,
        revision=delivery.revision,
        run_id=delivery.run_ref.artifact_id,
        recipient_actor_id=delivery.recipient_actor_id,
        recipient_revision=delivery.recipient_revision_ref.revision,
        channel=delivery.channel,
        status=delivery.status,
        payload_json=delivery.model_dump(mode="json"),
        record_hash=canonical_sha256(delivery),
        queued_at=delivery.queued_at.isoformat(),
    )


def _validated_payload(model_type, payload: dict, expected_hash: str):
    value = model_type.model_validate(payload)
    if canonical_sha256(value) != expected_hash:
        raise ValueError("stored report control-plane payload hash mismatch")
    return value


def _commit_revision(session, label: str) -> None:
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise ConcurrentReportRevisionError(f"duplicate {label}") from exc


def _aware_iso(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("report control-plane timestamps must be timezone-aware")
    return value.isoformat()


def _restore_staged_exports(staged_paths: list[tuple[Path, Path]]) -> None:
    for original, staged in reversed(staged_paths):
        if staged.exists():
            staged.replace(original)


def _remove_empty_staging(staging_dir: Path) -> None:
    current = staging_dir
    for _ in range(2):
        try:
            current.rmdir()
        except OSError:
            return
        current = current.parent


__all__ = [
    "ConcurrentReportRevisionError",
    "REPORT_CONTROL_AUDIT_ACTIONS",
    "ReportRunLeaseUnavailable",
    "SqliteReportScheduleStore",
]
