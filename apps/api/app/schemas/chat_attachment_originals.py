"""Original-file upload and explicit processing contracts."""

from typing import Literal, Self

from pydantic import AwareDatetime, Field, model_validator

from app.domain.model_access.contracts import ModelAccessDTO, ObjectId, Revision
from app.domain.network_policy.contracts import (
    MAX_OCR_SOURCE_BYTES,
    SourceVersionRefV1,
    original_attachment_source_id,
)

ORIGINAL_FILE_NAME_MAX_LENGTH = 255


class ChatAttachmentOriginalV1(ModelAccessDTO):
    schema_version: Literal["chat-attachment-original.v1"] = "chat-attachment-original.v1"
    attachment_ref: ObjectId
    session_id: ObjectId
    file_name: str = Field(min_length=1, max_length=ORIGINAL_FILE_NAME_MAX_LENGTH)
    content_type: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(strict=True, ge=1, le=MAX_OCR_SOURCE_BYTES)
    source_type: Literal["image", "document"]
    status: Literal["uploaded"] = "uploaded"
    content_truncated: Literal[False] = False
    created_at: AwareDatetime
    source_version: SourceVersionRefV1

    @model_validator(mode="after")
    def original_identity(self) -> Self:
        if (
            self.source_version.kind != "attachment"
            or self.source_version.source_id != original_attachment_source_id(self.attachment_ref)
            or self.source_version.version != f"sha256:{self.source_version.content_hash}"
        ):
            raise ValueError("original source identity mismatch")
        return self


class ChatAttachmentProcessV1(ModelAccessDTO):
    schema_version: Literal["chat-attachment-process.v1"]
    session_id: ObjectId
    client_correlation_id: str = Field(min_length=1, max_length=96)
    expected_network_binding_revision: Revision
