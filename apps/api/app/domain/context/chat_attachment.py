"""Server-owned chat attachment records and storage port."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from app.domain.context.attachment_retrieval_index import (
    AttachmentEmbeddingFingerprintV1,
    AttachmentRetrievalIndexV1,
)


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
    def save_original(
        self,
        record: ChatAttachmentRecord,
        *,
        original: bytes,
        suffix: str,
    ) -> None: ...

    def read_owned_uploaded_original(
        self,
        attachment_ref: str,
        *,
        actor_id: str,
        session_id: str,
    ) -> tuple[ChatAttachmentRecord, bytes]: ...

    def complete_uploaded(
        self,
        record: ChatAttachmentRecord,
        *,
        extracted_text: str,
        analysis_manifest_json: str,
        source_job_id: str | None = None,
    ) -> None: ...

    def abort_uploaded_completion(
        self,
        attachment_ref: str,
        *,
        actor_id: str,
        session_id: str,
        source_job_id: str | None,
    ) -> bool: ...

    def save(
        self,
        record: ChatAttachmentRecord,
        *,
        original: bytes,
        suffix: str,
        extracted_text: str,
        analysis_manifest_json: str,
        source_job_id: str | None = None,
    ) -> None: ...

    def read_owned(
        self,
        attachment_ref: str,
        *,
        actor_id: str,
        session_id: str,
    ) -> tuple[ChatAttachmentRecord, str]: ...

    def read_owned_analysis_manifest(
        self,
        attachment_ref: str,
        *,
        actor_id: str,
        session_id: str,
    ) -> tuple[ChatAttachmentRecord, str]: ...

    def write_owned_retrieval_index(
        self,
        attachment_ref: str,
        *,
        actor_id: str,
        session_id: str,
        index: AttachmentRetrievalIndexV1,
    ) -> None: ...

    def read_owned_retrieval_index(
        self,
        attachment_ref: str,
        *,
        actor_id: str,
        session_id: str,
        expected_manifest_hash: str,
        expected_chunk_manifest_hash: str,
        expected_chunker_version: str,
        expected_embedding_fingerprint: AttachmentEmbeddingFingerprintV1,
    ) -> tuple[ChatAttachmentRecord, AttachmentRetrievalIndexV1]: ...

    def list_owned(
        self,
        *,
        actor_id: str,
        session_id: str,
    ) -> list[ChatAttachmentRecord]: ...

    def read_owned_original(
        self,
        attachment_ref: str,
        *,
        actor_id: str,
        session_id: str,
    ) -> tuple[ChatAttachmentRecord, bytes]: ...

    def delete_owned(
        self,
        attachment_ref: str,
        *,
        actor_id: str,
        session_id: str,
    ) -> None: ...

    def delete_session_owned(self, *, actor_id: str, session_id: str) -> int: ...


class ChatAttachmentNotFound(LookupError):
    """Absent and ownership-mismatched references intentionally look identical."""


class ChatAttachmentRejected(ValueError):
    def __init__(self, code: str, message: str, *, status_code: int) -> None:
        self.code = code
        self.status_code = status_code
        super().__init__(message)


class ChatAttachmentDerivedIndexStale(ValueError):
    """A derived index is absent, corrupt, or no longer bound to current input."""

    def __init__(self, reason_code: str) -> None:
        self.reason_code = reason_code
        super().__init__(reason_code)
