"""Owned catalog transactions shared by attachment publication and session deletion."""

from __future__ import annotations

from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, or_, select, text
from sqlalchemy.orm import Session

from app.domain.context.chat_attachment import ChatAttachmentNotFound, ChatAttachmentRecord
from app.domain.context.chat_attachment_catalog import CatalogEntry
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import (
    ChatAttachmentCatalogRow as Row,
    ChatAttachmentJobRow,
    SessionRow,
    UserActivityRow,
)


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def require_session(session: Session, actor_id: str, session_id: str) -> SessionRow:
    row = session.get(SessionRow, session_id)
    if row is None or row.owner_actor_id != actor_id:
        raise ChatAttachmentNotFound("attachment session not found")
    return row


def audit_in_session(session: Session, actor_id: str, action: str, ref: str) -> None:
    session.add(
        UserActivityRow(
            user_id=actor_id,
            actor_user_id=actor_id,
            username="",
            action=action,
            module="attachments",
            outcome="ok",
            detail=action,
            metadata_json={"attachment_ref": ref},
            created_at=datetime.now(UTC),
        )
    )


def publish_in_session(session: Session, row: Row) -> None:
    require_session(session, row.actor_id, row.source_session_id)
    if row.state != "staging":
        raise ChatAttachmentNotFound("attachment publication revoked")
    row.state, row.updated_at = "ready", utc_now()
    row.cleanup_after = None
    row.revision += 1
    audit_in_session(session, row.actor_id, "ATTACHMENT_PUBLISHED", row.attachment_ref)


def verify_legacy_job(session: Session, record: ChatAttachmentRecord, digest: str) -> None:
    jobs = session.scalars(
        select(ChatAttachmentJobRow).where(
            ChatAttachmentJobRow.actor_id == record.actor_id,
            ChatAttachmentJobRow.session_id == record.session_id,
            ChatAttachmentJobRow.content_sha256 == digest,
        )
    ).all()
    bound = [j for j in jobs if j.attachment_ref == record.attachment_ref]
    if (bound and any(j.status != "ready" for j in bound)) or (
        not bound and any(j.status != "ready" and j.file_name == record.file_name for j in jobs)
    ):
        raise ValueError("ambiguous upload outcome")


def revoke_in_session(session: Session, row: Row) -> None:
    if row.state in {"delete_pending", "deleted"}:
        return
    # A writer may still hold bytes; do not purge its directory until its lease expires.
    if row.state != "staging":
        row.cleanup_after = None
    row.state, row.delete_requested_at, row.updated_at = "delete_pending", utc_now(), utc_now()
    row.revision += 1
    audit_in_session(session, row.actor_id, "ATTACHMENT_REMOVED", row.attachment_ref)


def revoke_session_in_transaction(session: Session, actor_id: str, session_id: str) -> None:
    for row in session.scalars(
        select(Row).where(Row.actor_id == actor_id, Row.source_session_id == session_id)
    ):
        revoke_in_session(session, row)


def entry(row: Row, title: str = "") -> CatalogEntry:
    return CatalogEntry(
        ChatAttachmentRecord(
            attachment_ref=row.attachment_ref,
            actor_id=row.actor_id,
            session_id=row.source_session_id,
            file_name=row.file_name,
            content_type=row.content_type,
            source_type=row.source_type,
            size_bytes=row.size_bytes,
            content_truncated=row.content_truncated,
            created_at=row.created_at,
        ),
        row.state,
        row.content_sha256,
        row.source_job_id,
        title,
    )


class SqliteChatAttachmentCatalog:
    def __init__(self, sessions: SessionFactory) -> None:
        self._sessions = sessions

    def require_session(self, actor_id: str, session_id: str) -> None:
        with self._sessions() as session:
            require_session(session, actor_id, session_id)

    def reserve(self, record: ChatAttachmentRecord, digest: str, job_id: str | None) -> None:
        with self._sessions() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            require_session(session, record.actor_id, record.session_id)
            if session.get(Row, record.attachment_ref) is not None:
                raise ValueError("attachment reference already registered")
            if job_id is not None:
                job = session.get(ChatAttachmentJobRow, job_id)
                if (
                    job is None
                    or job.actor_id != record.actor_id
                    or job.session_id != record.session_id
                    or job.status != "processing"
                    or job.deadline_at <= utc_now()
                ):
                    raise ChatAttachmentNotFound("attachment job no longer active")
            values = asdict(record)
            values["source_session_id"] = values.pop("session_id")
            session.add(
                Row(
                    **values,
                    content_sha256=digest,
                    source_job_id=job_id,
                    state="staging",
                    updated_at=utc_now(),
                    revision=0,
                    cleanup_attempts=0,
                    cleanup_after=(datetime.now(UTC) + timedelta(minutes=10)).isoformat(),
                )
            )
            session.commit()

    def publish(self, ref: str, actor_id: str) -> None:
        with self._sessions() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = session.get(Row, ref)
            if row is None or row.actor_id != actor_id or row.source_job_id is not None:
                raise ChatAttachmentNotFound(ref)
            publish_in_session(session, row)
            session.commit()

    def original_uploaded(self, ref: str, actor_id: str) -> None:
        with self._sessions() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = session.get(Row, ref)
            _require_writer(session, row, actor_id)
            if row.source_job_id is not None:
                raise ChatAttachmentNotFound(ref)
            row.state, row.cleanup_after, row.updated_at = "uploaded", None, utc_now()
            row.revision += 1
            audit_in_session(session, actor_id, "ATTACHMENT_UPLOADED", ref)
            session.commit()

    def begin_completion(self, record: ChatAttachmentRecord, job_id: str | None) -> None:
        with self._sessions() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            require_session(session, record.actor_id, record.session_id)
            row = session.get(Row, record.attachment_ref)
            if row is None or row.actor_id != record.actor_id or row.state != "uploaded":
                raise ChatAttachmentNotFound(record.attachment_ref)
            original = entry(row).record
            if replace(record, content_truncated=original.content_truncated) != original:
                raise ChatAttachmentNotFound(record.attachment_ref)
            if job_id is not None:
                job = session.get(ChatAttachmentJobRow, job_id)
                if (
                    job is None
                    or job.actor_id != record.actor_id
                    or job.session_id != record.session_id
                    or job.status != "processing"
                    or job.deadline_at <= utc_now()
                    or job.content_sha256 != row.content_sha256
                    or job.size_bytes != row.size_bytes
                    or job.source_attachment_ref is not None
                    and job.source_attachment_ref != record.attachment_ref
                ):
                    raise ChatAttachmentNotFound("attachment job no longer active")
            row.state, row.source_job_id = "staging", job_id
            row.cleanup_after = (datetime.now(UTC) + timedelta(minutes=10)).isoformat()
            row.updated_at = utc_now()
            row.content_truncated = record.content_truncated
            row.revision += 1
            audit_in_session(
                session, record.actor_id, "ATTACHMENT_PROCESSING_STARTED", record.attachment_ref
            )
            session.commit()

    def completion_failed(self, ref: str, actor_id: str, *, source_job_id: str | None) -> bool:
        with self._sessions() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = session.get(Row, ref)
            if row is None or row.actor_id != actor_id or row.source_job_id != source_job_id:
                return False
            if row.state == "delete_pending":
                row.cleanup_after = None
                session.commit()
                return True
            if row.state == "staging":
                require_session(session, actor_id, row.source_session_id)
                row.state, row.cleanup_after, row.source_job_id = "uploaded", None, None
                row.content_truncated = False
                row.updated_at = utc_now()
                row.revision += 1
                audit_in_session(session, actor_id, "ATTACHMENT_PROCESSING_FAILED", ref)
                session.commit()
                return True
            return False

    def require_writable(self, ref: str, actor_id: str) -> None:
        with self._sessions() as session:
            row = session.get(Row, ref)
            _require_writer(session, row, actor_id)

    def get(self, ref: str, actor_id: str, *, live: bool = True) -> CatalogEntry | None:
        with self._sessions() as session:
            row = session.get(Row, ref)
            if row is None:
                return None
            if row.actor_id != actor_id:
                raise ChatAttachmentNotFound(ref)
            title = require_session(session, actor_id, row.source_session_id).title if live else ""
            return entry(row, title)

    def list_entries(
        self,
        actor_id: str,
        *,
        session_id: str | None = None,
        q: str = "",
        created_from: str | None = None,
        created_to: str | None = None,
        status: str | None = None,
        after: tuple[str, str] | None = None,
        limit: int | None = 21,
    ) -> list[CatalogEntry]:
        with self._sessions() as session:
            if session_id:
                require_session(session, actor_id, session_id)
            query = (
                select(Row, SessionRow.title)
                .join(
                    SessionRow,
                    and_(
                        Row.source_session_id == SessionRow.session_id,
                        Row.actor_id == SessionRow.owner_actor_id,
                    ),
                )
                .where(
                    Row.actor_id == actor_id,
                    Row.state.in_(
                        ("uploaded",) if status == "uploaded" else ("ready", "unavailable")
                    ),
                )
            )
            if session_id:
                query = query.where(Row.source_session_id == session_id)
            if q:
                query = query.where(Row.file_name.contains(q, autoescape=True))
            if created_from:
                query = query.where(Row.created_at >= created_from)
            if created_to:
                query = query.where(Row.created_at < created_to)
            if status:
                query = query.where(Row.state == status)
            if after:
                query = query.where(
                    or_(
                        Row.created_at < after[0],
                        and_(Row.created_at == after[0], Row.attachment_ref < after[1]),
                    )
                )
            rows = session.execute(
                query.order_by(Row.created_at.desc(), Row.attachment_ref.desc()).limit(limit)
            ).all()
            return [entry(row, title) for row, title in rows]

    def revoke(self, ref: str, actor_id: str) -> None:
        with self._sessions() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = session.get(Row, ref)
            if row is None or row.actor_id != actor_id:
                raise ChatAttachmentNotFound(ref)
            if row.state not in {"delete_pending", "deleted"}:
                require_session(session, actor_id, row.source_session_id)
            revoke_in_session(session, row)
            session.commit()

    def writer_finished(self, ref: str) -> None:
        with self._sessions() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = session.get(Row, ref)
            if row and row.state == "delete_pending":
                row.cleanup_after = None
                session.commit()

    def revoke_candidate(self, ref: str, actor_id: str) -> None:
        with self._sessions() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = session.get(Row, ref)
            if row and row.actor_id == actor_id:
                revoke_in_session(session, row)
                session.commit()

    def pending_for_session(self, actor_id: str, session_id: str) -> list[str]:
        with self._sessions() as session:
            return list(
                session.scalars(
                    select(Row.attachment_ref).where(
                        Row.actor_id == actor_id,
                        Row.source_session_id == session_id,
                        Row.state == "delete_pending",
                    )
                )
            )

    def import_legacy(
        self, record: ChatAttachmentRecord, digest: str, *, unavailable: bool = False
    ) -> str:
        with self._sessions() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            require_session(session, record.actor_id, record.session_id)
            existing = session.get(Row, record.attachment_ref)
            if existing:
                if (
                    existing.actor_id != record.actor_id
                    or existing.source_session_id != record.session_id
                    or (existing.state == "ready" and existing.content_sha256 != digest)
                ):
                    raise ValueError("catalog identity or hash conflict")
                return "existing"
            if not unavailable:
                verify_legacy_job(session, record, digest)
            parsed_date = datetime.fromisoformat(record.created_at)
            if parsed_date.tzinfo is None:
                raise ValueError("legacy attachment timestamp requires timezone")
            values = asdict(record)
            values["source_session_id"] = values.pop("session_id")
            values["created_at"] = (
                datetime.fromisoformat(record.created_at).astimezone(UTC).isoformat()
            )
            session.add(
                Row(
                    **values,
                    content_sha256=digest,
                    state="unavailable" if unavailable else "ready",
                    updated_at=utc_now(),
                    revision=0,
                    cleanup_attempts=0,
                )
            )
            audit_in_session(session, record.actor_id, "ATTACHMENT_IMPORTED", record.attachment_ref)
            session.commit()
            return "imported"

    def verify_legacy(self, record: ChatAttachmentRecord, digest: str) -> None:
        with self._sessions() as session:
            verify_legacy_job(session, record, digest)

    def pending(self, limit: int = 100) -> list[CatalogEntry]:
        with self._sessions() as session:
            rows = session.scalars(
                select(Row)
                .where(
                    Row.state == "delete_pending",
                    or_(Row.cleanup_after.is_(None), Row.cleanup_after <= utc_now()),
                )
                .order_by(Row.attachment_ref)
                .limit(limit)
            )
            return [entry(row) for row in rows]

    def can_clean(self, ref: str) -> bool:
        with self._sessions() as session:
            row = session.get(Row, ref)
            return bool(
                row
                and row.state == "delete_pending"
                and (row.cleanup_after is None or row.cleanup_after <= utc_now())
            )

    def cleaned(self, ref: str, *, error: bool = False) -> None:
        with self._sessions() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = session.get(Row, ref)
            if row and row.state == "delete_pending":
                row.cleanup_attempts += 1
                row.last_cleanup_error_code = "ATTACHMENT_CLEANUP_FAILED" if error else None
                row.updated_at = utc_now()
                if not error:
                    row.state, row.file_name, row.content_sha256 = "deleted", "", ""
                    audit_in_session(session, row.actor_id, "ATTACHMENT_PURGED", ref)
                session.commit()

    def unavailable(self, ref: str, actor_id: str) -> None:
        with self._sessions() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = session.get(Row, ref)
            if row and row.actor_id == actor_id and row.state in {"ready", "uploaded"}:
                row.state, row.updated_at = "unavailable", utc_now()
                row.revision += 1
                session.commit()

    def recover_staging(self, limit: int = 100) -> int:
        with self._sessions() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            rows = session.scalars(
                select(Row)
                .where(Row.state == "staging", Row.cleanup_after <= utc_now())
                .order_by(Row.attachment_ref)
                .limit(limit)
            ).all()
            recovered = 0
            for row in rows:
                job = (
                    session.get(ChatAttachmentJobRow, row.source_job_id)
                    if row.source_job_id
                    else None
                )
                if job and job.status in {"queued", "processing"} and job.deadline_at > utc_now():
                    continue
                revoke_in_session(session, row)
                recovered += 1
            session.commit()
            return recovered

    def audit(self, actor_id: str, action: str, ref: str) -> None:
        with self._sessions() as session:
            audit_in_session(session, actor_id, action, ref)
            session.commit()


def _require_writer(session: Session, row: Row | None, actor_id: str) -> None:
    if (
        row is None
        or row.actor_id != actor_id
        or row.state != "staging"
        or row.cleanup_after is None
        or row.cleanup_after <= utc_now()
    ):
        raise ChatAttachmentNotFound("attachment writer revoked or expired")
    require_session(session, actor_id, row.source_session_id)
