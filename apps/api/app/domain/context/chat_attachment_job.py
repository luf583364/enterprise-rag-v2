"""Owned async processing jobs for temporary chat attachments."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from app.domain.network_policy.contracts import ResolvedNetworkContextV1

ChatAttachmentJobStatus = Literal["queued", "processing", "ready", "failed"]
ChatAttachmentJobStage = Literal[
    "queued",
    "validating",
    "parsing",
    "persisting",
    "ready",
    "failed",
]


@dataclass(frozen=True)
class ChatAttachmentJobRecord:
    job_id: str
    actor_id: str
    session_id: str
    client_correlation_id: str
    file_name: str
    content_type: str
    size_bytes: int
    content_sha256: str
    status: ChatAttachmentJobStatus
    stage: ChatAttachmentJobStage
    progress: int
    attachment_ref: str | None
    error_code: str | None
    created_at: str
    updated_at: str
    deadline_at: str
    expires_at: str
    worker_lease_expires_at: str | None
    revision: int
    source_attachment_ref: str | None = None
    network_context: ResolvedNetworkContextV1 | None = None

    def __post_init__(self) -> None:
        if (self.source_attachment_ref is None) != (self.network_context is None):
            raise ValueError("original-file jobs require a retained network context")
        if self.network_context is not None and (
            self.network_context.actor_id != self.actor_id
            or self.network_context.conversation_session_id != self.session_id
            or not self.source_attachment_ref
        ):
            raise ValueError("job and retained network context ownership differ")


@dataclass(frozen=True)
class ChatAttachmentJobEvent:
    job_id: str
    from_status: str | None
    to_status: str
    stage: str
    progress: int
    error_code: str | None
    occurred_at: str


class ChatAttachmentJobNotFound(LookupError):
    pass


class ChatAttachmentJobConflict(RuntimeError):
    pass


class ChatAttachmentJobTransitionConflict(RuntimeError):
    pass


class ChatAttachmentJobStore(Protocol):
    def create(self, record: ChatAttachmentJobRecord) -> tuple[ChatAttachmentJobRecord, bool]: ...

    def get_owned(
        self, job_id: str, *, actor_id: str, session_id: str
    ) -> ChatAttachmentJobRecord: ...

    def transition_owned(
        self,
        job_id: str,
        *,
        actor_id: str,
        session_id: str,
        expected_revision: int,
        status: ChatAttachmentJobStatus,
        stage: ChatAttachmentJobStage,
        progress: int,
        updated_at: str,
        attachment_ref: str | None = None,
        error_code: str | None = None,
        worker_lease_expires_at: str | None = None,
    ) -> ChatAttachmentJobRecord: ...

    def recover_expired(self, *, now: str) -> int: ...

    def prune_expired(self, *, now: str) -> int: ...

    def events(self, job_id: str) -> tuple[ChatAttachmentJobEvent, ...]: ...
