"""SQLite persistence for independent report jobs and immutable snapshots."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.domain.reporting.snapshot import ReportJob, ReportRequest, ReportSnapshot
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import ReportJobRow, ReportSnapshotRow


class SqliteReportStore:
    def __init__(self, session_factory: SessionFactory) -> None:
        self._sessions = session_factory

    def create_job(self, job: ReportJob) -> ReportJob:
        with self._sessions() as session:
            if session.get(ReportJobRow, job.job_id) is not None:
                raise ValueError(f"report job already exists: {job.job_id}")
            session.add(_job_row(job))
            session.commit()
        return job

    def update_job(self, job: ReportJob) -> ReportJob:
        with self._sessions() as session:
            row = session.get(ReportJobRow, job.job_id)
            if row is None:
                raise KeyError(job.job_id)
            row.status = job.status
            row.report_id = job.report_id
            row.error = job.error
            row.updated_at = job.updated_at.isoformat()
            session.commit()
        return job

    def get_job(self, job_id: str) -> ReportJob | None:
        with self._sessions() as session:
            row = session.get(ReportJobRow, job_id)
            return _to_job(row) if row is not None else None

    def save_snapshot(self, snapshot: ReportSnapshot) -> ReportSnapshot:
        """Insert once and atomically flip prior versions' is_latest flag."""

        with self._sessions() as session:
            if session.get(ReportSnapshotRow, snapshot.report_id) is not None:
                raise ValueError(f"report snapshot already exists: {snapshot.report_id}")
            previous = session.scalars(
                select(ReportSnapshotRow).where(
                    ReportSnapshotRow.report_type == snapshot.report_type,
                    ReportSnapshotRow.period_type == snapshot.period_type,
                    ReportSnapshotRow.period_start == snapshot.period_start.isoformat(),
                    ReportSnapshotRow.period_end == snapshot.period_end.isoformat(),
                    ReportSnapshotRow.is_latest.is_(True),
                )
            ).all()
            for row in previous:
                row.is_latest = False
            session.add(_snapshot_row(snapshot))
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                raise ValueError(
                    f"report snapshot already exists: {snapshot.report_id}"
                ) from exc
        return snapshot

    def get_snapshot(self, report_id: str) -> ReportSnapshot | None:
        with self._sessions() as session:
            row = session.get(ReportSnapshotRow, report_id)
            return _to_snapshot(row) if row is not None else None

    def list_snapshots(self, report_type: str | None = None) -> list[ReportSnapshot]:
        statement = select(ReportSnapshotRow)
        if report_type is not None:
            statement = statement.where(ReportSnapshotRow.report_type == report_type)
        statement = statement.order_by(
            ReportSnapshotRow.created_at.desc(), ReportSnapshotRow.report_id.desc()
        )
        with self._sessions() as session:
            return [_to_snapshot(row) for row in session.scalars(statement).all()]


def _job_row(job: ReportJob) -> ReportJobRow:
    return ReportJobRow(
        job_id=job.job_id,
        report_request_json=job.report_request.model_dump(mode="json"),
        status=job.status,
        report_id=job.report_id,
        error=job.error,
        created_at=job.created_at.isoformat(),
        updated_at=job.updated_at.isoformat(),
    )


def _snapshot_row(snapshot: ReportSnapshot) -> ReportSnapshotRow:
    payload = snapshot.model_dump(mode="json")
    return ReportSnapshotRow(
        report_id=snapshot.report_id,
        report_type=snapshot.report_type,
        period_type=snapshot.period_type,
        period_start=snapshot.period_start.isoformat(),
        period_end=snapshot.period_end.isoformat(),
        data_as_of=snapshot.data_as_of.isoformat(),
        template_id=snapshot.template_id,
        template_version=snapshot.template_version,
        metrics_snapshot_json=payload["metrics_snapshot"],
        charts_snapshot_json=payload["charts_snapshot"],
        tables_snapshot_json=payload["tables_snapshot"],
        narrative=snapshot.narrative,
        source_query_ids_json=list(snapshot.source_query_ids),
        narratives_snapshot_json=payload["narratives_snapshot"],
        plans_snapshot_json=payload["plans_snapshot"],
        detail_projection_json=payload["detail_projection"],
        source_snapshot_json=payload["source_snapshot"],
        metric_versions_json=payload["metric_versions"],
        trace_id=snapshot.trace_id,
        release_id=snapshot.release_id,
        workspace_mode=snapshot.workspace_mode,
        created_at=snapshot.created_at.isoformat(),
        created_by=snapshot.created_by,
        created_by_role=snapshot.created_by_role,
        status=snapshot.status,
        export_artifacts_json=dict(snapshot.export_artifacts),
        content_hash=snapshot.content_hash,
        is_latest=snapshot.is_latest,
    )


def _to_job(row: ReportJobRow) -> ReportJob:
    return ReportJob(
        job_id=row.job_id,
        report_request=ReportRequest.model_validate(row.report_request_json),
        status=row.status,
        report_id=row.report_id,
        error=row.error,
        created_at=datetime.fromisoformat(row.created_at),
        updated_at=datetime.fromisoformat(row.updated_at),
    )


def _to_snapshot(row: ReportSnapshotRow) -> ReportSnapshot:
    return ReportSnapshot(
        report_id=row.report_id,
        report_type=row.report_type,
        period_type=row.period_type,
        period_start=date.fromisoformat(row.period_start),
        period_end=date.fromisoformat(row.period_end),
        data_as_of=datetime.fromisoformat(row.data_as_of),
        template_id=row.template_id,
        template_version=row.template_version,
        metrics_snapshot=row.metrics_snapshot_json,
        charts_snapshot=row.charts_snapshot_json,
        tables_snapshot=row.tables_snapshot_json,
        narrative=row.narrative,
        source_query_ids=row.source_query_ids_json,
        narratives_snapshot=row.narratives_snapshot_json or [],
        plans_snapshot=row.plans_snapshot_json,
        detail_projection=row.detail_projection_json,
        source_snapshot=row.source_snapshot_json,
        metric_versions=row.metric_versions_json,
        trace_id=row.trace_id,
        release_id=row.release_id,
        workspace_mode=row.workspace_mode,
        created_at=datetime.fromisoformat(row.created_at),
        created_by=row.created_by,
        created_by_role=row.created_by_role,
        status=row.status,
        export_artifacts=row.export_artifacts_json,
        content_hash=row.content_hash,
        is_latest=row.is_latest,
    )
