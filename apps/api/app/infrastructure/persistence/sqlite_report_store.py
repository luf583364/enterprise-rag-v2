"""SQLite persistence for independent report jobs and immutable snapshots."""

from __future__ import annotations

from datetime import date, datetime

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.reporting.integrity import (
    ReportSnapshotIntegrityError,
    ReportSnapshotMetadata,
    ReportSnapshotReadResult,
)
from app.domain.reporting.snapshot import ReportJob, ReportRequest, ReportSnapshot
from app.domain.reporting.snapshot import report_governance_snapshot, snapshot_content_hash
from app.domain.reporting.snapshot_v3 import (
    REPORT_SNAPSHOT_V3_SCHEMA_VERSION,
    HistoricalReportSnapshotV3AuthorizationV1,
    ReportSnapshotV3,
    is_historical_v3_authorization_payload,
)
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import ReportJobRow, ReportSnapshotRow


PersistedReportSnapshot = ReportSnapshot | ReportSnapshotV3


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

    def save_snapshot(self, snapshot: PersistedReportSnapshot) -> PersistedReportSnapshot:
        """Insert once and atomically flip prior versions' is_latest flag."""

        if isinstance(snapshot, HistoricalReportSnapshotV3AuthorizationV1):
            raise ValueError("historical ReportSnapshotV3 is read-only")

        with self._sessions() as session:
            report_id = _report_id(snapshot)
            if session.get(ReportSnapshotRow, report_id) is not None:
                raise ValueError(f"report snapshot already exists: {report_id}")
            previous = session.scalars(
                select(ReportSnapshotRow).where(
                    ReportSnapshotRow.report_type == _report_type(snapshot),
                    ReportSnapshotRow.period_type == _period_type(snapshot),
                    ReportSnapshotRow.period_start == _period_start(snapshot).isoformat(),
                    ReportSnapshotRow.period_end == _period_end(snapshot).isoformat(),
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
                raise ValueError(f"report snapshot already exists: {report_id}") from exc
        return snapshot

    def get_snapshot(self, report_id: str) -> PersistedReportSnapshot | None:
        with self._sessions() as session:
            row = session.get(ReportSnapshotRow, report_id)
            return _to_snapshot(row) if row is not None else None

    def get_snapshot_metadata(self, report_id: str) -> ReportSnapshotMetadata | None:
        statement = _metadata_statement().where(ReportSnapshotRow.report_id == report_id)
        with self._sessions() as session:
            row = session.execute(statement).one_or_none()
        return _to_metadata(row) if row is not None else None

    def list_snapshot_metadata(
        self,
        report_type: str | None = None,
    ) -> list[ReportSnapshotMetadata]:
        statement = _metadata_statement()
        if report_type is not None:
            statement = statement.where(ReportSnapshotRow.report_type == report_type)
        statement = statement.order_by(
            ReportSnapshotRow.created_at.desc(), ReportSnapshotRow.report_id.desc()
        )
        with self._sessions() as session:
            rows = session.execute(statement).all()
        return [_to_metadata(row) for row in rows]

    def list_snapshot_results(
        self,
        *,
        report_ids: tuple[str, ...] | None = None,
        report_type: str | None = None,
    ) -> list[ReportSnapshotReadResult]:
        if report_ids == ():
            return []
        statement = select(ReportSnapshotRow)
        if report_ids is not None:
            statement = statement.where(ReportSnapshotRow.report_id.in_(report_ids))
        if report_type is not None:
            statement = statement.where(ReportSnapshotRow.report_type == report_type)
        statement = statement.order_by(
            ReportSnapshotRow.created_at.desc(), ReportSnapshotRow.report_id.desc()
        )
        with self._sessions() as session:
            rows = session.scalars(statement).all()
        results: list[ReportSnapshotReadResult] = []
        for row in rows:
            metadata = _to_metadata(row)
            try:
                snapshot = _to_snapshot(row)
            except ReportSnapshotIntegrityError as failure:
                results.append(ReportSnapshotReadResult(metadata=metadata, failure=failure))
            else:
                results.append(ReportSnapshotReadResult(metadata=metadata, snapshot=snapshot))
        return results

    def list_snapshots(self, report_type: str | None = None) -> list[PersistedReportSnapshot]:
        return [
            result.snapshot
            for result in self.list_snapshot_results(report_type=report_type)
            if result.snapshot is not None
        ]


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


def _snapshot_row(snapshot: PersistedReportSnapshot) -> ReportSnapshotRow:
    if isinstance(snapshot, ReportSnapshotV3):
        return _snapshot_v3_row(snapshot)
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
        schema_version=None,
        snapshot_payload_json=None,
    )


def _snapshot_v3_row(snapshot: ReportSnapshotV3) -> ReportSnapshotRow:
    payload = snapshot.model_dump(mode="json", round_trip=True)
    return ReportSnapshotRow(
        report_id=snapshot.report_snapshot_id,
        report_type=_report_type(snapshot),
        period_type="month",
        period_start=snapshot.reporting_period.period_start.isoformat(),
        period_end=snapshot.reporting_period.period_end.isoformat(),
        data_as_of=snapshot.data_as_of.isoformat(),
        template_id="sales_monthly_v1",
        template_version="1",
        metrics_snapshot_json=[],
        charts_snapshot_json=[],
        tables_snapshot_json=[],
        narrative="",
        source_query_ids_json=[],
        narratives_snapshot_json=[],
        plans_snapshot_json=[],
        detail_projection_json=[],
        source_snapshot_json={},
        metric_versions_json={
            item.metric_id: item.definition_version for item in snapshot.metric_definition_versions
        },
        trace_id=None,
        release_id=None,
        workspace_mode="business",
        created_at=snapshot.creator_provenance.created_at.isoformat(),
        created_by=snapshot.creator_provenance.actor_ref,
        created_by_role=snapshot.creator_provenance.role_id,
        status="ready",
        export_artifacts_json={},
        content_hash=snapshot.content_hash,
        is_latest=True,
        schema_version=REPORT_SNAPSHOT_V3_SCHEMA_VERSION,
        snapshot_payload_json=payload,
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


def _to_snapshot(row: ReportSnapshotRow) -> PersistedReportSnapshot:
    try:
        if row.schema_version is None:
            return _to_legacy_snapshot(row)
        if row.schema_version != REPORT_SNAPSHOT_V3_SCHEMA_VERSION:
            reason = (
                "LEGACY_SCHEMA_MISCLASSIFIED"
                if isinstance(row.snapshot_payload_json, dict)
                and row.snapshot_payload_json.get("schema_version")
                == REPORT_SNAPSHOT_V3_SCHEMA_VERSION
                else "UNKNOWN_INTEGRITY_FAILURE"
            )
            raise _integrity_failure(row, reason)
        return _to_v3_snapshot(row)
    except ReportSnapshotIntegrityError:
        raise
    except (KeyError, TypeError, ValueError, ValidationError):
        raise _integrity_failure(row, "UNKNOWN_INTEGRITY_FAILURE") from None


def _to_legacy_snapshot(row: ReportSnapshotRow) -> ReportSnapshot:
    snapshot = ReportSnapshot(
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
    expected = snapshot_content_hash(
        snapshot.metrics_snapshot,
        snapshot.charts_snapshot,
        snapshot.tables_snapshot,
        snapshot.narrative,
        report_governance_snapshot(snapshot),
    )
    if expected != row.content_hash:
        raise _integrity_failure(row, "IMMUTABLE_FIELD_MUTATED")
    return snapshot


def _to_v3_snapshot(row: ReportSnapshotRow) -> PersistedReportSnapshot:
    payload = row.snapshot_payload_json
    if not isinstance(payload, dict):
        raise _integrity_failure(row, "PAYLOAD_CORRUPTED")
    payload_hash = payload.get("content_hash")
    raw_payload = {
        key: value
        for key, value in payload.items()
        if key not in {"schema_version", "content_hash"}
    }
    if (
        payload.get("report_snapshot_id") != row.report_id
        or payload_hash != row.content_hash
    ):
        raise _integrity_failure(row, "IMMUTABLE_FIELD_MUTATED")
    if not isinstance(payload_hash, str) or canonical_sha256(raw_payload) != payload_hash:
        raise _integrity_failure(row, "PAYLOAD_CORRUPTED")
    try:
        return ReportSnapshotV3.model_validate(payload)
    except ValidationError:
        if not is_historical_v3_authorization_payload(payload):
            raise _integrity_failure(row, "UNKNOWN_INTEGRITY_FAILURE") from None
    try:
        return HistoricalReportSnapshotV3AuthorizationV1.model_validate(payload)
    except ValidationError:
        raise _integrity_failure(row, "UNKNOWN_INTEGRITY_FAILURE") from None


def _metadata_statement():
    return select(
        ReportSnapshotRow.report_id,
        ReportSnapshotRow.report_type,
        ReportSnapshotRow.created_at,
        ReportSnapshotRow.created_by,
        ReportSnapshotRow.schema_version,
    )


def _to_metadata(row) -> ReportSnapshotMetadata:
    return ReportSnapshotMetadata(
        report_id=row.report_id,
        report_type=row.report_type,
        created_at=row.created_at,
        created_by=row.created_by,
        schema_version=row.schema_version,
    )


def _integrity_failure(row: ReportSnapshotRow, reason_code) -> ReportSnapshotIntegrityError:
    return ReportSnapshotIntegrityError(
        report_snapshot_id=row.report_id,
        reason_code=reason_code,
        schema_version=row.schema_version,
    )


def _report_type(snapshot: PersistedReportSnapshot) -> str:
    if isinstance(snapshot, ReportSnapshotV3):
        return (
            "sales_summary" if snapshot.report_kind == "fixed_sales_monthly" else "analysis_result"
        )
    return snapshot.report_type


def _report_id(snapshot: PersistedReportSnapshot) -> str:
    return (
        snapshot.report_snapshot_id
        if isinstance(snapshot, ReportSnapshotV3)
        else snapshot.report_id
    )


def _period_type(snapshot: PersistedReportSnapshot) -> str:
    return "month" if isinstance(snapshot, ReportSnapshotV3) else snapshot.period_type


def _period_start(snapshot: PersistedReportSnapshot) -> date:
    return (
        snapshot.reporting_period.period_start
        if isinstance(snapshot, ReportSnapshotV3)
        else snapshot.period_start
    )


def _period_end(snapshot: PersistedReportSnapshot) -> date:
    return (
        snapshot.reporting_period.period_end
        if isinstance(snapshot, ReportSnapshotV3)
        else snapshot.period_end
    )
