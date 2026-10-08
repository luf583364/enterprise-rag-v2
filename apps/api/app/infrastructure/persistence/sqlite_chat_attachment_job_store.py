"""SQLite job state and audit events for async chat attachment processing."""

from __future__ import annotations

from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import IntegrityError

from app.domain.context.chat_attachment_job import (
    ChatAttachmentJobConflict,
    ChatAttachmentJobEvent,
    ChatAttachmentJobNotFound,
    ChatAttachmentJobRecord,
    ChatAttachmentJobStore,
    ChatAttachmentJobTransitionConflict,
)
from app.domain.network_policy.contracts import ResolvedNetworkContextV1
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import ChatAttachmentJobEventRow, ChatAttachmentJobRow

_STAGE_ORDER = {"queued": 0, "validating": 1, "parsing": 2, "persisting": 3, "ready": 4}


class SqliteChatAttachmentJobStore(ChatAttachmentJobStore):
    def __init__(self, sessions: SessionFactory, *, catalog_required: bool = False) -> None:
        self._sessions = sessions
        self._catalog_required = catalog_required

    def create(self, record: ChatAttachmentJobRecord) -> tuple[ChatAttachmentJobRecord, bool]:
        with self._sessions() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            existing = session.scalar(
                select(ChatAttachmentJobRow).where(
                    ChatAttachmentJobRow.actor_id == record.actor_id,
                    ChatAttachmentJobRow.session_id == record.session_id,
                    ChatAttachmentJobRow.client_correlation_id == record.client_correlation_id,
                )
            )
            if existing is not None:
                _require_same_payload(existing, record)
                return _record(existing), False
            values = dict(record.__dict__)
            context = values.pop("network_context")
            row = ChatAttachmentJobRow(
                **values,
                network_context_json=context.model_dump_json() if context is not None else None,
            )
            try:
                session.add(row)
                session.flush()
                session.add(
                    ChatAttachmentJobEventRow(
                        job_id=record.job_id,
                        from_status=None,
                        to_status=record.status,
                        stage=record.stage,
                        progress=record.progress,
                        error_code=None,
                        occurred_at=record.created_at,
                    )
                )
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                raise ChatAttachmentJobConflict("attachment job create conflict") from exc
            return record, True

    def get_owned(self, job_id: str, *, actor_id: str, session_id: str) -> ChatAttachmentJobRecord:
        with self._sessions() as session:
            row = session.scalar(
                select(ChatAttachmentJobRow).where(
                    ChatAttachmentJobRow.job_id == job_id,
                    ChatAttachmentJobRow.actor_id == actor_id,
                    ChatAttachmentJobRow.session_id == session_id,
                )
            )
            if row is None:
                raise ChatAttachmentJobNotFound("attachment job not found")
            return _record(row)

    def transition_owned(
        self,
        job_id: str,
        *,
        actor_id: str,
        session_id: str,
        expected_revision: int,
        status: str,
        stage: str,
        progress: int,
        updated_at: str,
        attachment_ref: str | None = None,
        error_code: str | None = None,
        worker_lease_expires_at: str | None = None,
    ) -> ChatAttachmentJobRecord:
        with self._sessions() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            current = session.scalar(
                select(ChatAttachmentJobRow).where(
                    ChatAttachmentJobRow.job_id == job_id,
                    ChatAttachmentJobRow.actor_id == actor_id,
                    ChatAttachmentJobRow.session_id == session_id,
                )
            )
            if current is None:
                raise ChatAttachmentJobNotFound("attachment job not found")
            _validate_transition(current, status=status, stage=stage, progress=progress)
            _validate_terminal_values(
                status=status,
                stage=stage,
                progress=progress,
                attachment_ref=attachment_ref,
                error_code=error_code,
            )
            previous_status = current.status
            result = session.execute(
                update(ChatAttachmentJobRow)
                .where(
                    ChatAttachmentJobRow.job_id == job_id,
                    ChatAttachmentJobRow.actor_id == actor_id,
                    ChatAttachmentJobRow.session_id == session_id,
                    ChatAttachmentJobRow.revision == expected_revision,
                )
                .values(
                    status=status,
                    stage=stage,
                    progress=progress,
                    attachment_ref=attachment_ref,
                    error_code=error_code,
                    updated_at=updated_at,
                    worker_lease_expires_at=worker_lease_expires_at,
                    revision=expected_revision + 1,
                )
            )
            if result.rowcount != 1:
                session.rollback()
                raise ChatAttachmentJobTransitionConflict("attachment job revision conflict")
            if status == "ready":
                from app.infrastructure.persistence.tables import ChatAttachmentCatalogRow
                from app.infrastructure.persistence.sqlite_chat_attachment_catalog import (
                    publish_in_session,
                )

                candidate = session.get(ChatAttachmentCatalogRow, attachment_ref)
                if candidate is None and self._catalog_required:
                    raise ChatAttachmentJobTransitionConflict(
                        "attachment publication candidate missing"
                    )
                if candidate is not None:
                    if (
                        candidate.source_job_id != job_id
                        or candidate.actor_id != actor_id
                        or candidate.source_session_id != session_id
                        or current.deadline_at <= updated_at
                    ):
                        raise ChatAttachmentJobTransitionConflict("attachment publication conflict")
                    publish_in_session(session, candidate)
            session.add(
                ChatAttachmentJobEventRow(
                    job_id=job_id,
                    from_status=previous_status,
                    to_status=status,
                    stage=stage,
                    progress=progress,
                    error_code=error_code,
                    occurred_at=updated_at,
                )
            )
            session.commit()
        return self.get_owned(job_id, actor_id=actor_id, session_id=session_id)

    def recover_expired(self, *, now: str) -> int:
        recovered = 0
        with self._sessions() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            rows = session.scalars(
                select(ChatAttachmentJobRow).where(
                    ChatAttachmentJobRow.status.in_(("queued", "processing")),
                    (
                        (ChatAttachmentJobRow.deadline_at <= now)
                        | (
                            (ChatAttachmentJobRow.status == "processing")
                            & ChatAttachmentJobRow.worker_lease_expires_at.is_not(None)
                            & (ChatAttachmentJobRow.worker_lease_expires_at <= now)
                        )
                    ),
                )
            ).all()
            for row in rows:
                code = (
                    "ATTACHMENT_JOB_TIMED_OUT"
                    if row.deadline_at <= now
                    else "ATTACHMENT_JOB_INTERRUPTED"
                )
                previous = row.status
                row.status = "failed"
                row.stage = "failed"
                row.error_code = code
                row.updated_at = now
                row.worker_lease_expires_at = None
                row.revision += 1
                session.add(
                    ChatAttachmentJobEventRow(
                        job_id=row.job_id,
                        from_status=previous,
                        to_status="failed",
                        stage="failed",
                        progress=row.progress,
                        error_code=code,
                        occurred_at=now,
                    )
                )
                recovered += 1
            session.commit()
        return recovered

    def prune_expired(self, *, now: str) -> int:
        with self._sessions() as session:
            result = session.execute(
                delete(ChatAttachmentJobRow).where(
                    ChatAttachmentJobRow.status.in_(("ready", "failed")),
                    ChatAttachmentJobRow.expires_at <= now,
                )
            )
            session.commit()
            return int(result.rowcount or 0)

    def events(self, job_id: str) -> tuple[ChatAttachmentJobEvent, ...]:
        with self._sessions() as session:
            rows = session.scalars(
                select(ChatAttachmentJobEventRow)
                .where(ChatAttachmentJobEventRow.job_id == job_id)
                .order_by(ChatAttachmentJobEventRow.event_id)
            ).all()
            return tuple(
                ChatAttachmentJobEvent(
                    job_id=row.job_id,
                    from_status=row.from_status,
                    to_status=row.to_status,
                    stage=row.stage,
                    progress=row.progress,
                    error_code=row.error_code,
                    occurred_at=row.occurred_at,
                )
                for row in rows
            )


def _record(row: ChatAttachmentJobRow) -> ChatAttachmentJobRecord:
    return ChatAttachmentJobRecord(
        job_id=row.job_id,
        actor_id=row.actor_id,
        session_id=row.session_id,
        client_correlation_id=row.client_correlation_id,
        file_name=row.file_name,
        content_type=row.content_type,
        size_bytes=row.size_bytes,
        content_sha256=row.content_sha256,
        status=row.status,  # type: ignore[arg-type]
        stage=row.stage,  # type: ignore[arg-type]
        progress=row.progress,
        attachment_ref=row.attachment_ref,
        error_code=row.error_code,
        created_at=row.created_at,
        updated_at=row.updated_at,
        deadline_at=row.deadline_at,
        expires_at=row.expires_at,
        worker_lease_expires_at=row.worker_lease_expires_at,
        revision=row.revision,
        source_attachment_ref=row.source_attachment_ref,
        network_context=ResolvedNetworkContextV1.model_validate_json(row.network_context_json)
        if row.network_context_json is not None
        else None,
    )


def _require_same_payload(
    existing: ChatAttachmentJobRow, requested: ChatAttachmentJobRecord
) -> None:
    if (
        existing.file_name,
        existing.content_type,
        existing.size_bytes,
        existing.content_sha256,
        existing.source_attachment_ref,
    ) != (
        requested.file_name,
        requested.content_type,
        requested.size_bytes,
        requested.content_sha256,
        requested.source_attachment_ref,
    ):
        raise ChatAttachmentJobConflict("correlation id was reused with different content")
    retained = _record(existing).network_context
    if (
        retained.model_dump(exclude={"request_id", "trace_id"}) if retained is not None else None
    ) != (
        requested.network_context.model_dump(exclude={"request_id", "trace_id"})
        if requested.network_context is not None
        else None
    ):
        raise ChatAttachmentJobConflict(
            "correlation id was reused with a different network context"
        )


def _validate_transition(
    current: ChatAttachmentJobRow, *, status: str, stage: str, progress: int
) -> None:
    if current.status in {"ready", "failed"}:
        raise ChatAttachmentJobTransitionConflict("attachment job is already terminal")
    if status == "failed":
        if progress != current.progress:
            raise ValueError("failed transitions keep the last progress value")
        return
    if current.status == "queued":
        if (status, stage, progress) != ("processing", "validating", 20):
            raise ValueError("queued jobs may only start validation")
        return
    if status == "processing":
        if stage not in {"parsing", "persisting"}:
            raise ValueError("processing jobs require a processing stage")
        if _STAGE_ORDER[stage] <= _STAGE_ORDER[current.stage] or progress <= current.progress:
            raise ValueError("processing stages must advance")
        return
    if (status, stage, progress) != ("ready", "ready", 100):
        raise ValueError("processing jobs may only complete as ready")


def _validate_terminal_values(
    *,
    status: str,
    stage: str,
    progress: int,
    attachment_ref: str | None,
    error_code: str | None,
) -> None:
    if status == "ready":
        if stage != "ready" or progress != 100 or not attachment_ref or error_code:
            raise ValueError("ready jobs require only an attachment reference")
    elif status == "failed":
        if stage != "failed" or not error_code or attachment_ref:
            raise ValueError("failed jobs require only an error code")
    elif attachment_ref or error_code:
        raise ValueError("non-terminal jobs cannot expose terminal fields")
