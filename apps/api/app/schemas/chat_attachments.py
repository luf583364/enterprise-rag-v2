"""Safe response DTOs for chat attachment upload."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


class ChatAttachmentUploadResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    attachment_ref: str
    file_name: str
    content_type: str
    size_bytes: int
    source_type: Literal["image", "document"]
    status: Literal["ready"] = "ready"
    content_truncated: bool = False


class ChatAttachmentItemResponse(ChatAttachmentUploadResponse):
    created_at: str
