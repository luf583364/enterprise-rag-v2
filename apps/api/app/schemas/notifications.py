"""Notification-center v1: metadata only, never a second business result."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


class AnnouncementWrite(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    publication_key: str = Field(min_length=16, max_length=64, pattern=r"^[a-zA-Z0-9-]+$")
    kind: Literal["update", "maintenance", "incident", "recovery"]
    title: str = Field(min_length=1, max_length=100)
    body: str = Field(min_length=1, max_length=4000)


class NotificationItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str
    kind: Literal["conversation", "report", "attachment", "system"]
    status: Literal["complete", "partial", "failed", "info"]
    title: str
    description: str
    occurred_at: datetime
    read: bool = False
    target_id: str
    session_id: str | None = None
    announcement_kind: Literal["update", "maintenance", "incident", "recovery"] | None = None


class NotificationList(BaseModel):
    schema_version: Literal["notification-center.v1"] = "notification-center.v1"
    enabled: bool = True
    items: list[NotificationItem] = Field(default_factory=list)
    unread_count: int = 0
    truncated: bool = False
    unavailable_sources: list[Literal["report"]] = Field(default_factory=list)


class ReadNotifications(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[Annotated[str, Field(min_length=1, max_length=320)]] = Field(
        min_length=1, max_length=200
    )


class AnnouncementDetail(BaseModel):
    id: str
    kind: Literal["update", "maintenance", "incident", "recovery"]
    title: str
    body: str
    published_at: datetime
