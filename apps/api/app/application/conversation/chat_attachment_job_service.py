"""Bounded background orchestration for async chat attachment uploads."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from threading import BoundedSemaphore
from uuid import uuid4

from app.application.conversation.chat_attachment_service import (
    ChatAttachmentService,
    attachment_policy_error_code,
)
from app.domain.context.chat_attachment import ChatAttachmentRecord, ChatAttachmentRejected
from app.domain.context.chat_attachment_job import (
    ChatAttachmentJobNotFound,
    ChatAttachmentJobRecord,
    ChatAttachmentJobStore,
    ChatAttachmentJobTransitionConflict,
)
from app.domain.network_policy.contracts import ResolvedNetworkContextV1
from app.domain.network_policy.errors import EgressPolicyDenied

JOB_DEADLINE = timedelta(seconds=120)
JOB_RETENTION = timedelta(hours=24)
_STAGE_PROGRESS = {"parsing": 60, "persisting": 90}


class ChatAttachmentJobService:
    def __init__(
        self,
        *,
        store: ChatAttachmentJobStore,
        attachments: ChatAttachmentService,
        clock=lambda: datetime.now(UTC),
        max_workers: int = 2,
    ) -> None:
        self._store = store
        self._attachments = attachments
        self._clock = clock
        self._workers = BoundedSemaphore(max_workers)

    def create_original_job(
        self,
        attachment_ref: str,
        *,
        actor_id: str,
        session_id: str,
        client_correlation_id: str,
        network_context: ResolvedNetworkContextV1,
    ) -> tuple[ChatAttachmentJobRecord, bool]:
        record, data = self._attachments.read_original(
            attachment_ref,
            actor_id=actor_id,
            session_id=session_id,
        )
        return self.create_job(
            actor_id=actor_id,
            session_id=session_id,
            client_correlation_id=client_correlation_id,
            file_name=record.file_name,
            content_type=record.content_type,
            data=data,
            source_attachment_ref=attachment_ref,
            network_context=network_context,
        )

    def create_job(
        self,
        *,
        actor_id: str,
        session_id: str,
        client_correlation_id: str,
        file_name: str | None,
        content_type: str | None,
        data: bytes,
        source_attachment_ref: str | None = None,
        network_context: ResolvedNetworkContextV1 | None = None,
    ) -> tuple[ChatAttachmentJobRecord, bool]:
        now = self._clock()
        now_iso = now.isoformat()
        self._store.recover_expired(now=now_iso)
        self._store.prune_expired(now=now_iso)
        record = ChatAttachmentJobRecord(
            job_id=f"attjob_{uuid4().hex}",
            actor_id=actor_id,
            session_id=session_id,
            client_correlation_id=client_correlation_id,
            file_name=str(file_name or ""),
            content_type=str(content_type or "application/octet-stream"),
            size_bytes=len(data),
            content_sha256=sha256(data).hexdigest(),
            status="queued",
            stage="queued",
            progress=0,
            attachment_ref=None,
            error_code=None,
            created_at=now_iso,
            updated_at=now_iso,
            deadline_at=(now + JOB_DEADLINE).isoformat(),
            expires_at=(now + JOB_RETENTION).isoformat(),
            worker_lease_expires_at=None,
            revision=0,
            source_attachment_ref=source_attachment_ref,
            network_context=network_context,
        )
        return self._store.create(record)

    def process_job(
        self,
        job_id: str,
        *,
        actor_id: str,
        session_id: str,
        data: bytes | None = None,
        model_scope: Callable[[ChatAttachmentJobRecord], AbstractContextManager] | None = None,
    ) -> None:
        attachment: ChatAttachmentRecord | None = None
        with self._workers:
            now_iso = self._clock().isoformat()
            self._store.recover_expired(now=now_iso)
            try:
                current = self._store.get_owned(job_id, actor_id=actor_id, session_id=session_id)
            except ChatAttachmentJobNotFound:
                return
            if current.status != "queued":
                return
            try:
                if current.network_context is not None and (
                    data is not None or model_scope is None
                ):
                    raise EgressPolicyDenied("network_context_required")
                if current.network_context is None and (
                    data is None
                    or len(data) != current.size_bytes
                    or sha256(data).hexdigest() != current.content_sha256
                ):
                    raise ChatAttachmentRejected(
                        "ATTACHMENT_SOURCE_VERSION_CHANGED",
                        "attachment bytes do not match the queued file version",
                        status_code=409,
                    )
                current = self._transition(
                    current,
                    status="processing",
                    stage="validating",
                    progress=20,
                )

                def on_stage(stage: str) -> None:
                    nonlocal current
                    if stage == "validating":
                        return
                    current = self._transition(
                        current,
                        status="processing",
                        stage=stage,
                        progress=_STAGE_PROGRESS[stage],
                    )

                scope = (
                    model_scope(current) if current.network_context is not None else nullcontext()
                )
                with scope:
                    if current.source_attachment_ref is not None:
                        attachment = self._attachments.process_original(
                            current.source_attachment_ref,
                            actor_id=actor_id,
                            session_id=session_id,
                            expected_content_hash=current.content_sha256,
                            on_stage=on_stage,
                            source_job_id=job_id,
                        )
                    else:
                        attachment = self._attachments.upload(
                            actor_id=actor_id,
                            session_id=session_id,
                            file_name=current.file_name,
                            content_type=current.content_type,
                            data=data,
                            on_stage=on_stage,
                            source_job_id=job_id,
                        )
                current = self._transition(
                    current,
                    status="ready",
                    stage="ready",
                    progress=100,
                    attachment_ref=attachment.attachment_ref,
                )
            except ChatAttachmentRejected as exc:
                self._fail(job_id, actor_id=actor_id, session_id=session_id, code=exc.code)
            except EgressPolicyDenied as exc:
                self._fail(
                    job_id,
                    actor_id=actor_id,
                    session_id=session_id,
                    code=attachment_policy_error_code(exc.code),
                )
            except ChatAttachmentJobTransitionConflict:
                if current.source_attachment_ref is None:
                    self._delete_if_saved(attachment, actor_id=actor_id, session_id=session_id)
            except Exception:
                if current.source_attachment_ref is None:
                    self._delete_if_saved(attachment, actor_id=actor_id, session_id=session_id)
                self._fail(
                    job_id,
                    actor_id=actor_id,
                    session_id=session_id,
                    code="ATTACHMENT_JOB_FAILED",
                )
            finally:
                if current.source_attachment_ref is not None and current.status != "ready":
                    self._attachments.abort_original_processing(
                        current.source_attachment_ref,
                        actor_id=actor_id,
                        session_id=session_id,
                        source_job_id=job_id,
                    )

    def get_job(self, job_id: str, *, actor_id: str, session_id: str) -> ChatAttachmentJobRecord:
        self._store.recover_expired(now=self._clock().isoformat())
        return self._store.get_owned(job_id, actor_id=actor_id, session_id=session_id)

    def cancel_job(self, job_id: str, *, actor_id: str, session_id: str) -> ChatAttachmentJobRecord:
        current = self.get_job(job_id, actor_id=actor_id, session_id=session_id)
        if current.status in {"ready", "failed"}:
            return current
        return self._store.transition_owned(
            job_id,
            actor_id=actor_id,
            session_id=session_id,
            expected_revision=current.revision,
            status="failed",
            stage="failed",
            progress=current.progress,
            error_code="ATTACHMENT_JOB_CANCELLED",
            updated_at=self._clock().isoformat(),
        )

    def recover_expired_jobs(self) -> int:
        return self._store.recover_expired(now=self._clock().isoformat())

    def _transition(
        self,
        current: ChatAttachmentJobRecord,
        *,
        status: str,
        stage: str,
        progress: int,
        attachment_ref: str | None = None,
    ) -> ChatAttachmentJobRecord:
        now = self._clock()
        if now.isoformat() >= current.deadline_at:
            self._fail(
                current.job_id,
                actor_id=current.actor_id,
                session_id=current.session_id,
                code="ATTACHMENT_JOB_TIMED_OUT",
            )
            raise ChatAttachmentJobTransitionConflict("attachment job deadline exceeded")
        return self._store.transition_owned(
            current.job_id,
            actor_id=current.actor_id,
            session_id=current.session_id,
            expected_revision=current.revision,
            status=status,  # type: ignore[arg-type]
            stage=stage,  # type: ignore[arg-type]
            progress=progress,
            attachment_ref=attachment_ref,
            updated_at=now.isoformat(),
            worker_lease_expires_at=(now + JOB_DEADLINE).isoformat()
            if status == "processing"
            else None,
        )

    def _fail(self, job_id: str, *, actor_id: str, session_id: str, code: str) -> None:
        try:
            current = self._store.get_owned(job_id, actor_id=actor_id, session_id=session_id)
            if current.status in {"ready", "failed"}:
                return
            self._store.transition_owned(
                job_id,
                actor_id=actor_id,
                session_id=session_id,
                expected_revision=current.revision,
                status="failed",
                stage="failed",
                progress=current.progress,
                error_code=code,
                updated_at=self._clock().isoformat(),
            )
        except (ChatAttachmentJobNotFound, ChatAttachmentJobTransitionConflict):
            return

    def _delete_if_saved(
        self,
        attachment: ChatAttachmentRecord | None,
        *,
        actor_id: str,
        session_id: str,
    ) -> None:
        if attachment is None:
            return
        try:
            self._attachments.delete(
                attachment.attachment_ref,
                actor_id=actor_id,
                session_id=session_id,
            )
        except Exception:
            return
