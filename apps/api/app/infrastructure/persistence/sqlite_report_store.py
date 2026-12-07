"""SQLite persistence for independent report jobs and immutable snapshots."""

from __future__ import annotations

import hashlib
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Callable

from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.reporting.integrity import (
    ReportSnapshotIntegrityError,
    ReportSnapshotMetadata,
    ReportSnapshotReadResult,
)
from app.domain.reporting.snapshot import ReportJob, ReportRequest, ReportSnapshot
from app.domain.reporting.interaction_task_v1 import ReportInteractionTaskV1
from app.domain.reporting.snapshot import report_governance_snapshot, snapshot_content_hash
from app.domain.reporting.snapshot_v3 import (
    REPORT_SNAPSHOT_V3_SCHEMA_VERSION,
    HistoricalReportSnapshotV3AuthorizationV1,
    ReportSnapshotV3,
    is_historical_v3_authorization_payload,
)
from app.domain.reporting.snapshot_v4 import (
    REPORT_SNAPSHOT_V4_SCHEMA_VERSION,
    ReportSnapshotRequestAssociationV1,
    ReportSnapshotV4,
)
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import (
    GoalReportArtifactRow,
    ReportJobRow,
    ReportSnapshotRow,
    ReportSnapshotV4RequestLinkRow,
    ReportSnapshotV4Row,
)


PersistedReportSnapshot = ReportSnapshot | ReportSnapshotV3 | ReportSnapshotV4

if TYPE_CHECKING:
    from app.application.reporting.goal_report_artifact_service import GoalReportHtmlReadV1
    from app.domain.reporting.goal_report_artifact import GoalReportSnapshotV1


def _goal_report_row(row):
    from app.application.reporting.goal_report_artifact_service import GoalReportHtmlReadV1
    from app.domain.reporting.goal_report_artifact import (
        GOAL_REPORT_RENDERER_VERSION,
        GoalReportHtmlArtifactRefV1,
        GoalReportSnapshotV1,
    )

    try:
        snapshot = GoalReportSnapshotV1.model_validate(row.snapshot_payload_json)
        grant = snapshot.input.composite.grant
        if (
            row.report_snapshot_id,
            row.revision,
            row.actor_id,
            row.request_id,
            row.trace_id,
            row.report_goal_id,
            row.schema_version,
            row.input_hash,
            row.content_hash,
            row.template_id,
            row.template_version,
            row.renderer_version,
            row.created_at,
            row.idempotency_key,
        ) != (
            snapshot.report_snapshot_id,
            snapshot.revision,
            grant.actor_id,
            grant.request_id,
            grant.trace_id,
            snapshot.input.report_goal_id,
            snapshot.schema_version,
            snapshot.input.content_hash,
            snapshot.content_hash,
            snapshot.template_id,
            snapshot.template_version,
            GOAL_REPORT_RENDERER_VERSION,
            snapshot.frozen_at.isoformat(),
            canonical_sha256(
                (
                    grant.actor_id,
                    snapshot.input.content_hash,
                    snapshot.template_version,
                    GOAL_REPORT_RENDERER_VERSION,
                )
            ),
        ):
            raise ValueError("GOAL_REPORT_METADATA_MISMATCH")
        artifact = GoalReportHtmlArtifactRefV1(
            report_snapshot_id=snapshot.report_snapshot_id,
            snapshot_content_hash=snapshot.content_hash,
            html_sha256=row.canonical_html_sha256,
            byte_size=row.byte_size,
        )
        return GoalReportHtmlReadV1(snapshot, artifact, row.canonical_html)
    except Exception as exc:
        raise ReportSnapshotIntegrityError(
            report_snapshot_id=row.report_snapshot_id,
            reason_code="PAYLOAD_CORRUPTED",
            schema_version=row.schema_version,
        ) from exc


class SqliteReportStore:
    def __init__(self, session_factory: SessionFactory) -> None:
        self._sessions = session_factory

    def save_goal_report_html(
        self,
        snapshot: GoalReportSnapshotV1,
        canonical_html: bytes,
        *,
        before_commit: Callable[[], None] | None = None,
    ) -> GoalReportHtmlReadV1:
        """Commit one exact Goal snapshot and its canonical bytes atomically."""
        from app.domain.reporting.goal_report_artifact import (
            GOAL_REPORT_MAX_BYTES,
            GOAL_REPORT_RENDERER_VERSION,
            GoalReportHtmlArtifactRefV1,
            GoalReportSnapshotV1,
        )

        snapshot = GoalReportSnapshotV1.model_validate(snapshot.model_dump(mode="json"))
        if (
            not isinstance(canonical_html, bytes)
            or not 0 < len(canonical_html) <= GOAL_REPORT_MAX_BYTES
        ):
            raise ValueError("GOAL_REPORT_HTML_SIZE_LIMIT")
        request = snapshot.input
        grant = request.composite.grant
        artifact = GoalReportHtmlArtifactRefV1(
            report_snapshot_id=snapshot.report_snapshot_id,
            snapshot_content_hash=snapshot.content_hash,
            html_sha256=hashlib.sha256(canonical_html).hexdigest(),
            byte_size=len(canonical_html),
        )
        row = GoalReportArtifactRow(
            report_snapshot_id=snapshot.report_snapshot_id,
            revision=1,
            actor_id=grant.actor_id,
            request_id=grant.request_id,
            trace_id=grant.trace_id,
            report_goal_id=request.report_goal_id,
            schema_version=snapshot.schema_version,
            idempotency_key=canonical_sha256(
                (
                    grant.actor_id,
                    request.content_hash,
                    snapshot.template_version,
                    GOAL_REPORT_RENDERER_VERSION,
                )
            ),
            input_hash=request.content_hash,
            snapshot_payload_json=snapshot.model_dump(mode="json"),
            content_hash=snapshot.content_hash,
            canonical_html=canonical_html,
            canonical_html_sha256=artifact.html_sha256,
            byte_size=artifact.byte_size,
            template_id=snapshot.template_id,
            template_version=snapshot.template_version,
            renderer_version=GOAL_REPORT_RENDERER_VERSION,
            created_at=snapshot.frozen_at.isoformat(),
        )
        with self._sessions() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            existing = session.scalar(
                select(GoalReportArtifactRow).where(
                    GoalReportArtifactRow.report_snapshot_id == snapshot.report_snapshot_id,
                    GoalReportArtifactRow.actor_id == grant.actor_id,
                )
            )
            if existing is not None:
                stored = _goal_report_row(existing)
                if stored.snapshot.input != request:
                    raise ValueError("GOAL_REPORT_IDENTITY_CONFLICT")
                if before_commit is not None:
                    before_commit()
                return stored
            session.add(row)
            session.flush()
            if before_commit is not None:
                before_commit()
            session.commit()
        restored = self.read_goal_report_html(snapshot.report_snapshot_id, actor_id=grant.actor_id)
        if restored is None:
            raise ValueError("GOAL_REPORT_PERSISTENCE_RECOVERY_FAILED")
        return restored

    def read_goal_report_html(
        self,
        report_snapshot_id: str,
        *,
        actor_id: str | None = None,
    ) -> GoalReportHtmlReadV1 | None:
        """Internal exact read; public consumers must go through the scope checker."""
        statement = select(GoalReportArtifactRow).where(
            GoalReportArtifactRow.report_snapshot_id == report_snapshot_id,
        )
        if actor_id is not None:
            statement = statement.where(GoalReportArtifactRow.actor_id == actor_id)
        with self._sessions() as session:
            row = session.scalar(statement)
            return _goal_report_row(row) if row is not None else None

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
            return (
                _to_job(row)
                if row is not None
                and row.report_request_json.get("schema_version") != "report-interaction-task.v1"
                else None
            )

    def save_interaction_task(self, task: ReportInteractionTaskV1) -> None:
        job_id = "report-interaction:" + canonical_sha256(task.request_id)[:32]
        with self._sessions() as session:
            row = session.get(ReportJobRow, job_id)
            if row is not None:
                previous = ReportInteractionTaskV1.model_validate(row.report_request_json)
                if (previous.request_id, previous.actor_id, previous.session_id) != (
                    task.request_id,
                    task.actor_id,
                    task.session_id,
                ):
                    raise ValueError("report interaction job identity conflict")
                retry = (
                    previous.state == "failed"
                    and previous.analysis_ready
                    and task.state == "rendering"
                    and task.attempt == previous.attempt + 1
                )
                if previous.terminal and task != previous and not retry:
                    raise ValueError("terminal report interaction cannot be overwritten")
                row.report_request_json = task.model_dump(mode="json")
                row.status = task.state
                row.updated_at = task.updated_at.isoformat()
            else:
                session.add(
                    ReportJobRow(
                        job_id=job_id,
                        report_request_json=task.model_dump(mode="json"),
                        status=task.state,
                        created_at=task.created_at.isoformat(),
                        updated_at=task.updated_at.isoformat(),
                    )
                )
            session.commit()

    def get_interaction_task(
        self, request_id: str, *, actor_id: str
    ) -> ReportInteractionTaskV1 | None:
        job_id = "report-interaction:" + canonical_sha256(request_id)[:32]
        with self._sessions() as session:
            row = session.get(ReportJobRow, job_id)
            if (
                row is None
                or row.report_request_json.get("schema_version") != "report-interaction-task.v1"
            ):
                return None
            task = ReportInteractionTaskV1.model_validate(row.report_request_json)
            return task if task.request_id == request_id and task.actor_id == actor_id else None

    def list_interaction_tasks(
        self, *, session_id: str, actor_id: str
    ) -> tuple[ReportInteractionTaskV1, ...]:
        with self._sessions() as session:
            rows = session.scalars(
                select(ReportJobRow)
                .where(
                    ReportJobRow.report_request_json["schema_version"].as_string()
                    == "report-interaction-task.v1",
                    ReportJobRow.report_request_json["actor_id"].as_string() == actor_id,
                    ReportJobRow.report_request_json["session_id"].as_string() == session_id,
                )
                .order_by(ReportJobRow.created_at.desc())
                .limit(8)
            ).all()
            return tuple(
                ReportInteractionTaskV1.model_validate(row.report_request_json) for row in rows
            )

    def save_snapshot(self, snapshot: PersistedReportSnapshot) -> PersistedReportSnapshot:
        """Insert once and atomically flip prior versions' is_latest flag."""

        if isinstance(snapshot, ReportSnapshotV4):
            raise ValueError("ReportSnapshotV4 requires a durable canonical HTML artifact")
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

    def save_snapshot_v4(
        self,
        snapshot: ReportSnapshotV4,
        *,
        series_key: str,
        idempotency_key: str,
        canonical_html: bytes,
        template_id: str,
        template_version: str,
        renderer_version: str,
        runtime_retry_metadata: dict[str, object] | None = None,
        request_association: ReportSnapshotRequestAssociationV1 | None = None,
    ) -> ReportSnapshotV4:
        """Persist HTML and immutable payload together before exposing generated state."""

        resolved = ReportSnapshotV4.model_validate(snapshot.model_dump(mode="json"))
        if not canonical_html:
            raise ValueError("ReportSnapshotV4 canonical HTML must not be empty")
        for label, value in (("series_key", series_key), ("idempotency_key", idempotency_key)):
            if len(value) != 64 or any(character not in "0123456789abcdef" for character in value):
                raise ValueError(f"ReportSnapshotV4 {label} must be a SHA-256 digest")
        html_hash = hashlib.sha256(canonical_html).hexdigest()
        period = resolved.reporting_period
        supersedes = resolved.supersedes
        if request_association is not None and (
            request_association.actor_id != resolved.creator_provenance.actor_ref
            or request_association.request_id != resolved.request_ref.request_id
            or request_association.report_snapshot_ref != resolved.to_ref()
        ):
            raise ValueError("ReportSnapshotV4 request association mismatch")
        row = ReportSnapshotV4Row(
            report_snapshot_id=resolved.report_snapshot_id,
            revision=resolved.revision,
            series_key=series_key,
            idempotency_key=idempotency_key,
            report_family=resolved.report_family,
            period_granularity=period.granularity,
            period_mode=period.period_mode,
            period_start=period.primary_window.start_at.isoformat(),
            period_end_exclusive=period.primary_window.end_at_exclusive.isoformat(),
            created_by=resolved.creator_provenance.actor_ref,
            created_at=resolved.frozen_at.isoformat(),
            data_as_of=resolved.data_as_of.isoformat(),
            snapshot_payload_json=resolved.model_dump(mode="json", round_trip=True),
            content_hash=resolved.content_hash,
            canonical_html=canonical_html,
            canonical_html_sha256=html_hash,
            template_id=template_id,
            template_version=template_version,
            renderer_version=renderer_version,
            status="generated",
            supersedes_report_snapshot_id=(supersedes.artifact_id if supersedes else None),
            supersedes_revision=(supersedes.revision if supersedes else None),
            is_latest=True,
            is_archived=False,
            archived_at=None,
            archived_by=None,
            runtime_retry_metadata_json=dict(runtime_retry_metadata or {}),
        )
        with self._sessions() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            if (
                session.scalar(
                    select(ReportSnapshotV4Row).where(
                        ReportSnapshotV4Row.idempotency_key == idempotency_key
                    )
                )
                is not None
            ):
                raise ValueError("ReportSnapshotV4 idempotency key already exists")
            previous = session.scalars(
                select(ReportSnapshotV4Row).where(
                    ReportSnapshotV4Row.series_key == series_key,
                    ReportSnapshotV4Row.is_latest.is_(True),
                )
            ).all()
            for item in previous:
                item.is_latest = False
            session.add(row)
            try:
                session.flush()
                if request_association is not None:
                    _upsert_v4_request_association(session, request_association)
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                raise ValueError("ReportSnapshotV4 lifecycle conflict") from exc
        return resolved

    def get_snapshot(self, report_id: str) -> PersistedReportSnapshot | None:
        with self._sessions() as session:
            row = session.get(ReportSnapshotRow, report_id)
            if row is not None:
                return _to_snapshot(row)
            v4_row = session.scalar(
                select(ReportSnapshotV4Row).where(
                    ReportSnapshotV4Row.report_snapshot_id == report_id,
                    ReportSnapshotV4Row.is_latest.is_(True),
                )
            )
            return _to_v4_snapshot(v4_row) if v4_row is not None else None

    def get_snapshot_v4(
        self,
        report_snapshot_id: str,
        *,
        revision: int | None = None,
        actor_id: str | None = None,
    ) -> ReportSnapshotV4 | None:
        statement = select(ReportSnapshotV4Row).where(
            ReportSnapshotV4Row.report_snapshot_id == report_snapshot_id
        )
        if revision is None:
            statement = statement.where(ReportSnapshotV4Row.is_latest.is_(True))
        else:
            statement = statement.where(ReportSnapshotV4Row.revision == revision)
        if actor_id is not None:
            statement = statement.where(ReportSnapshotV4Row.created_by == actor_id)
        with self._sessions() as session:
            row = session.scalar(statement)
            return _to_v4_snapshot(row) if row is not None else None

    def get_snapshot_v4_by_idempotency_key(
        self,
        idempotency_key: str,
        *,
        actor_id: str,
    ) -> ReportSnapshotV4 | None:
        with self._sessions() as session:
            row = session.scalar(
                select(ReportSnapshotV4Row).where(
                    ReportSnapshotV4Row.idempotency_key == idempotency_key,
                    ReportSnapshotV4Row.created_by == actor_id,
                )
            )
            return _to_v4_snapshot(row) if row is not None else None

    def get_snapshot_v4_by_request_id(
        self,
        request_id: str,
        *,
        actor_id: str,
    ) -> ReportSnapshotV4 | None:
        """Resolve one exact V4 revision through its durable actor/request link."""

        with self._sessions() as session:
            association_row = session.get(
                ReportSnapshotV4RequestLinkRow,
                (request_id, actor_id),
            )
            if association_row is None:
                return None
            association = _to_v4_request_association(association_row)
            row = session.get(
                ReportSnapshotV4Row,
                (
                    association.report_snapshot_ref.artifact_id,
                    association.report_snapshot_ref.revision,
                ),
            )
            if row is None or row.created_by != actor_id:
                raise ReportSnapshotIntegrityError(
                    report_snapshot_id=association.report_snapshot_ref.artifact_id,
                    reason_code="REQUEST_ASSOCIATION_BROKEN",
                    schema_version=REPORT_SNAPSHOT_V4_SCHEMA_VERSION,
                )
            snapshot = _to_v4_snapshot(row)
            if snapshot.to_ref() != association.report_snapshot_ref:
                raise _v4_integrity_failure(row, "REQUEST_ASSOCIATION_BROKEN")
            return snapshot

    def get_snapshot_v4_request_association(
        self,
        request_id: str,
        *,
        actor_id: str,
    ) -> ReportSnapshotRequestAssociationV1 | None:
        with self._sessions() as session:
            row = session.get(ReportSnapshotV4RequestLinkRow, (request_id, actor_id))
            return _to_v4_request_association(row) if row is not None else None

    def associate_snapshot_v4_request(
        self,
        association: ReportSnapshotRequestAssociationV1,
        *,
        idempotency_key: str,
        runtime_retry_metadata: dict[str, object] | None = None,
    ) -> ReportSnapshotRequestAssociationV1:
        """Atomically bind a reused revision to its current request."""

        resolved = ReportSnapshotRequestAssociationV1.model_validate(
            association.model_dump(mode="json")
        )
        with self._sessions() as session:
            snapshot_row = session.scalar(
                select(ReportSnapshotV4Row).where(
                    ReportSnapshotV4Row.idempotency_key == idempotency_key,
                    ReportSnapshotV4Row.created_by == resolved.actor_id,
                )
            )
            if snapshot_row is None:
                raise KeyError(idempotency_key)
            snapshot = _to_v4_snapshot(snapshot_row)
            if snapshot.to_ref() != resolved.report_snapshot_ref:
                raise ValueError("ReportSnapshotV4 reused request association mismatch")
            if runtime_retry_metadata is not None:
                snapshot_row.runtime_retry_metadata_json = dict(runtime_retry_metadata)
            _upsert_v4_request_association(session, resolved)
            session.commit()
        return resolved

    def get_latest_snapshot_v4_by_series(
        self,
        series_key: str,
        *,
        actor_id: str,
    ) -> ReportSnapshotV4 | None:
        with self._sessions() as session:
            row = session.scalar(
                select(ReportSnapshotV4Row).where(
                    ReportSnapshotV4Row.series_key == series_key,
                    ReportSnapshotV4Row.created_by == actor_id,
                    ReportSnapshotV4Row.is_latest.is_(True),
                )
            )
            return _to_v4_snapshot(row) if row is not None else None

    def get_canonical_html_v4(
        self,
        report_snapshot_id: str,
        *,
        revision: int | None = None,
        actor_id: str | None = None,
    ) -> bytes | None:
        statement = select(ReportSnapshotV4Row).where(
            ReportSnapshotV4Row.report_snapshot_id == report_snapshot_id
        )
        if revision is None:
            statement = statement.where(ReportSnapshotV4Row.is_latest.is_(True))
        else:
            statement = statement.where(ReportSnapshotV4Row.revision == revision)
        if actor_id is not None:
            statement = statement.where(ReportSnapshotV4Row.created_by == actor_id)
        with self._sessions() as session:
            row = session.scalar(statement)
            if row is None:
                return None
            _to_v4_snapshot(row)
            _validate_v4_html(row)
            return bytes(row.canonical_html)

    def get_snapshot_v4_render_identity(
        self,
        report_snapshot_id: str,
        *,
        revision: int,
        actor_id: str,
    ) -> tuple[str, str, str] | None:
        """Return the verified template and renderer identity for one V4 revision."""

        with self._sessions() as session:
            row = session.scalar(
                select(ReportSnapshotV4Row).where(
                    ReportSnapshotV4Row.report_snapshot_id == report_snapshot_id,
                    ReportSnapshotV4Row.revision == revision,
                    ReportSnapshotV4Row.created_by == actor_id,
                )
            )
            if row is None:
                return None
            _to_v4_snapshot(row)
            _validate_v4_html(row)
            return row.template_id, row.template_version, row.renderer_version

    def update_v4_runtime_retry_metadata(
        self,
        idempotency_key: str,
        *,
        actor_id: str,
        metadata: dict[str, object],
    ) -> None:
        with self._sessions() as session:
            row = session.scalar(
                select(ReportSnapshotV4Row).where(
                    ReportSnapshotV4Row.idempotency_key == idempotency_key,
                    ReportSnapshotV4Row.created_by == actor_id,
                )
            )
            if row is None:
                raise KeyError(idempotency_key)
            row.runtime_retry_metadata_json = dict(metadata)
            session.commit()

    def set_snapshot_v4_archived(
        self,
        report_snapshot_id: str,
        *,
        actor_id: str,
        archived: bool,
        changed_at: datetime,
    ) -> None:
        with self._sessions() as session:
            rows = session.scalars(
                select(ReportSnapshotV4Row).where(
                    ReportSnapshotV4Row.report_snapshot_id == report_snapshot_id,
                    ReportSnapshotV4Row.created_by == actor_id,
                )
            ).all()
            if not rows:
                raise KeyError(report_snapshot_id)
            for row in rows:
                row.is_archived = archived
                row.archived_at = changed_at.isoformat() if archived else None
                row.archived_by = actor_id if archived else None
            session.commit()

    def get_snapshot_metadata(self, report_id: str) -> ReportSnapshotMetadata | None:
        statement = _metadata_statement().where(ReportSnapshotRow.report_id == report_id)
        with self._sessions() as session:
            row = session.execute(statement).one_or_none()
        if row is not None:
            return _to_metadata(row)
        with self._sessions() as session:
            v4_row = session.scalar(
                select(ReportSnapshotV4Row).where(
                    ReportSnapshotV4Row.report_snapshot_id == report_id,
                    ReportSnapshotV4Row.is_latest.is_(True),
                )
            )
        return _to_v4_metadata(v4_row) if v4_row is not None else None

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
            v4_statement = select(ReportSnapshotV4Row)
            if report_type is not None:
                v4_statement = v4_statement.where(ReportSnapshotV4Row.report_family == report_type)
            v4_rows = session.scalars(v4_statement).all()
        metadata = [
            *(_to_metadata(row) for row in rows),
            *(_to_v4_metadata(row) for row in v4_rows),
        ]
        return sorted(metadata, key=lambda item: (item.created_at, item.report_id), reverse=True)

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
            v4_statement = select(ReportSnapshotV4Row)
            if report_ids is not None:
                v4_statement = v4_statement.where(
                    ReportSnapshotV4Row.report_snapshot_id.in_(report_ids)
                )
            if report_type is not None:
                v4_statement = v4_statement.where(ReportSnapshotV4Row.report_family == report_type)
            v4_rows = session.scalars(v4_statement).all()
        results: list[ReportSnapshotReadResult] = []
        for row in rows:
            metadata = _to_metadata(row)
            try:
                snapshot = _to_snapshot(row)
            except ReportSnapshotIntegrityError as failure:
                results.append(ReportSnapshotReadResult(metadata=metadata, failure=failure))
            else:
                results.append(ReportSnapshotReadResult(metadata=metadata, snapshot=snapshot))
        for row in v4_rows:
            metadata = _to_v4_metadata(row)
            try:
                snapshot = _to_v4_snapshot(row)
                _validate_v4_html(row)
            except ReportSnapshotIntegrityError as failure:
                results.append(ReportSnapshotReadResult(metadata=metadata, failure=failure))
            else:
                results.append(ReportSnapshotReadResult(metadata=metadata, snapshot=snapshot))
        results.sort(
            key=lambda item: (item.metadata.created_at, item.metadata.report_id),
            reverse=True,
        )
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
    if payload.get("report_snapshot_id") != row.report_id or payload_hash != row.content_hash:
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


def _to_v4_snapshot(row: ReportSnapshotV4Row) -> ReportSnapshotV4:
    payload = row.snapshot_payload_json
    if not isinstance(payload, dict):
        raise _v4_integrity_failure(row, "PAYLOAD_CORRUPTED")
    if (
        payload.get("schema_version") != REPORT_SNAPSHOT_V4_SCHEMA_VERSION
        or payload.get("report_snapshot_id") != row.report_snapshot_id
        or payload.get("revision") != row.revision
        or payload.get("content_hash") != row.content_hash
    ):
        raise _v4_integrity_failure(row, "IMMUTABLE_FIELD_MUTATED")
    try:
        snapshot = ReportSnapshotV4.model_validate(payload)
    except (TypeError, ValueError, ValidationError):
        raise _v4_integrity_failure(row, "PAYLOAD_CORRUPTED") from None
    _validate_v4_html(row)
    return snapshot


def _upsert_v4_request_association(
    session,
    association: ReportSnapshotRequestAssociationV1,
) -> None:
    with session.no_autoflush:
        row = session.get(
            ReportSnapshotV4RequestLinkRow,
            (association.request_id, association.actor_id),
        )
    values = {
        "report_snapshot_id": association.report_snapshot_ref.artifact_id,
        "report_snapshot_revision": association.report_snapshot_ref.revision,
        "report_snapshot_hash": association.report_snapshot_ref.artifact_hash,
        "associated_at": association.associated_at.isoformat(),
    }
    if row is None:
        session.add(
            ReportSnapshotV4RequestLinkRow(
                request_id=association.request_id,
                actor_id=association.actor_id,
                **values,
            )
        )
        return
    if (
        row.report_snapshot_id != association.report_snapshot_ref.artifact_id
        or row.report_snapshot_revision != association.report_snapshot_ref.revision
        or row.report_snapshot_hash != association.report_snapshot_ref.artifact_hash
    ):
        raise ValueError("ReportSnapshotV4 request association conflict")
    for field, value in values.items():
        setattr(row, field, value)


def _to_v4_request_association(
    row: ReportSnapshotV4RequestLinkRow,
) -> ReportSnapshotRequestAssociationV1:
    try:
        return ReportSnapshotRequestAssociationV1(
            request_id=row.request_id,
            actor_id=row.actor_id,
            report_snapshot_ref={
                "artifact_id": row.report_snapshot_id,
                "artifact_schema_version": REPORT_SNAPSHOT_V4_SCHEMA_VERSION,
                "revision": row.report_snapshot_revision,
                "artifact_hash": row.report_snapshot_hash,
            },
            associated_at=row.associated_at,
        )
    except (TypeError, ValueError, ValidationError):
        raise ReportSnapshotIntegrityError(
            report_snapshot_id=row.report_snapshot_id,
            reason_code="REQUEST_ASSOCIATION_CORRUPTED",
            schema_version=REPORT_SNAPSHOT_V4_SCHEMA_VERSION,
        ) from None


def _validate_v4_html(row: ReportSnapshotV4Row) -> None:
    if hashlib.sha256(bytes(row.canonical_html)).hexdigest() != row.canonical_html_sha256:
        raise _v4_integrity_failure(row, "PAYLOAD_CORRUPTED")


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


def _to_v4_metadata(row: ReportSnapshotV4Row) -> ReportSnapshotMetadata:
    return ReportSnapshotMetadata(
        report_id=row.report_snapshot_id,
        report_type=row.report_family,
        created_at=row.created_at,
        created_by=row.created_by,
        schema_version=REPORT_SNAPSHOT_V4_SCHEMA_VERSION,
        revision=row.revision,
        is_latest=row.is_latest,
        is_archived=row.is_archived,
    )


def _integrity_failure(row: ReportSnapshotRow, reason_code) -> ReportSnapshotIntegrityError:
    return ReportSnapshotIntegrityError(
        report_snapshot_id=row.report_id,
        reason_code=reason_code,
        schema_version=row.schema_version,
    )


def _v4_integrity_failure(row: ReportSnapshotV4Row, reason_code) -> ReportSnapshotIntegrityError:
    return ReportSnapshotIntegrityError(
        report_snapshot_id=row.report_snapshot_id,
        reason_code=reason_code,
        schema_version=REPORT_SNAPSHOT_V4_SCHEMA_VERSION,
    )


def _report_type(snapshot: PersistedReportSnapshot) -> str:
    if isinstance(snapshot, ReportSnapshotV4):
        return snapshot.report_family
    if isinstance(snapshot, ReportSnapshotV3):
        return (
            "sales_summary" if snapshot.report_kind == "fixed_sales_monthly" else "analysis_result"
        )
    return snapshot.report_type


def _report_id(snapshot: PersistedReportSnapshot) -> str:
    return (
        snapshot.report_snapshot_id
        if isinstance(snapshot, (ReportSnapshotV3, ReportSnapshotV4))
        else snapshot.report_id
    )


def _period_type(snapshot: PersistedReportSnapshot) -> str:
    if isinstance(snapshot, ReportSnapshotV4):
        return snapshot.reporting_period.granularity
    return "month" if isinstance(snapshot, ReportSnapshotV3) else snapshot.period_type


def _period_start(snapshot: PersistedReportSnapshot) -> date:
    if isinstance(snapshot, ReportSnapshotV4):
        return snapshot.reporting_period.primary_window.start_at.date()
    return (
        snapshot.reporting_period.period_start
        if isinstance(snapshot, ReportSnapshotV3)
        else snapshot.period_start
    )


def _period_end(snapshot: PersistedReportSnapshot) -> date:
    if isinstance(snapshot, ReportSnapshotV4):
        return (
            snapshot.reporting_period.primary_window.end_at_exclusive - timedelta(microseconds=1)
        ).date()
    return (
        snapshot.reporting_period.period_end
        if isinstance(snapshot, ReportSnapshotV3)
        else snapshot.period_end
    )
