"""Versioned, safe user attachment catalog HTTP shapes."""

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class CatalogQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    q: str = Field(default="", max_length=200)
    session_id: str | None = Field(default=None, min_length=1, max_length=64)
    created_from: str | None = None
    created_to: str | None = None
    status: Literal["ready", "unavailable"] | None = None
    cursor: str | None = Field(default=None, max_length=1024)
    limit: int = Field(default=20, ge=1, le=100)

    @field_validator("created_from", "created_to")
    @classmethod
    def aware_date(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            raise ValueError("timezone required")
        return parsed.astimezone(UTC).isoformat()

    @model_validator(mode="after")
    def date_order(self):
        if self.created_from and self.created_to and self.created_from >= self.created_to:
            raise ValueError("date range must be increasing")
        return self


class CatalogItem(BaseModel):
    attachment_ref: str
    file_name: str
    content_type: str
    source_type: Literal["image", "document"]
    size_bytes: int
    created_at: str
    source_session_id: str
    source_session_title: str
    status: Literal["ready", "unavailable"]


class CatalogPage(BaseModel):
    schema_version: Literal["chat-attachment-catalog.v1"] = "chat-attachment-catalog.v1"
    items: list[CatalogItem]
    next_cursor: str | None = None


class CatalogCapability(BaseModel):
    schema_version: Literal["chat-attachment-catalog.v1"] = "chat-attachment-catalog.v1"
    enabled: bool


class CatalogDeletion(BaseModel):
    schema_version: Literal["chat-attachment-catalog.v1"] = "chat-attachment-catalog.v1"
    status: Literal["delete_pending"] = "delete_pending"
