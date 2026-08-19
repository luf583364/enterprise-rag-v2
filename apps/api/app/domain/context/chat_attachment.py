"""Server-owned chat attachment records and storage port."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol


AttachmentSourceType = Literal["image", "document"]


@dataclass(frozen=True, slots=True)
class ChatAttachmentRecord:
    attachment_ref: str
    actor_id: str
    session_id: str
    file_name: str
    content_type: str
    size_bytes: int
    source_type: AttachmentSourceType
    content_truncated: bool
    created_at: str


class ChatAttachmentStore(Protocol):
    def save(
        self,
        record: ChatAttachmentRecord,
        *,
        original: bytes,
        suffix: str,
        extracted_text: str,
    ) -> None: ...

    def read_owned(
        self,
        attachment_ref: str,
        *,
        actor_id: str,
        session_id: str,
    ) -> tuple[ChatAttachmentRecord, str]: ...


class ChatAttachmentNotFound(LookupError):
    """Absent and ownership-mismatched references intentionally look identical."""


class ChatAttachmentRejected(ValueError):
    def __init__(self, code: str, message: str, *, status_code: int) -> None:
        self.code = code
        self.status_code = status_code
        super().__init__(message)
