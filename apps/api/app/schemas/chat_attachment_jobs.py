"""Public v1 contract for async chat attachment processing."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ChatAttachmentCapabilityResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    mode: Literal["sync_v1", "async_job_v1", "original_job_v1"]
    allow_csv: bool = False


class ChatAttachmentJobResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["chat-attachment-job.v1"] = "chat-attachment-job.v1"
    job_id: str = Field(min_length=1)
    session_id: str = Field(min_length=1)
    status: Literal["queued", "processing", "ready", "failed"]
    stage: Literal["queued", "validating", "parsing", "persisting", "ready", "failed"]
    progress: int = Field(ge=0, le=100)
    attachment_ref: str | None = None
    error_code: str | None = None
    created_at: datetime
    updated_at: datetime
    expires_at: datetime

    @model_validator(mode="after")
    def validate_terminal_fields(self) -> "ChatAttachmentJobResponse":
        if self.status == "queued":
            if self.stage != "queued" or self.progress != 0:
                raise ValueError("queued jobs require queued stage at zero progress")
        elif self.status == "processing":
            expected_progress = {"validating": 20, "parsing": 60, "persisting": 90}
            if expected_progress.get(self.stage) != self.progress:
                raise ValueError("processing jobs require a fixed processing stage")
        elif self.status == "ready":
            if self.stage != "ready" or self.progress != 100 or not self.attachment_ref:
                raise ValueError("ready jobs require a ready attachment")
            if self.error_code is not None:
                raise ValueError("ready jobs cannot expose an error")
        elif self.attachment_ref is not None:
            raise ValueError("only ready jobs may expose an attachment reference")
        if self.status == "failed":
            if self.stage != "failed" or not self.error_code:
                raise ValueError("failed jobs require a safe error code")
        elif self.error_code is not None:
            raise ValueError("only failed jobs may expose an error")
        return self
