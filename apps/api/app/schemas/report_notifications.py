"""Allowlisted in-app report notification projections."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ReportNotificationBodyV1(BaseModel):
    """Delivery-owned body; it contains no report rows, SQL, or policy details."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    report_name: str = Field(min_length=1)
    period: str = Field(min_length=1)
    data_as_of: datetime
    status: Literal[
        "complete",
        "limited",
        "corrected_complete",
        "corrected_limited",
    ]
    material_limitations: tuple[str, ...] = Field(default_factory=tuple, max_length=16)
    secure_link: str = Field(pattern=r"^/api/report-notifications/[^/]+/content$")


class ReportNotificationItemV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    delivery_record_id: str
    delivery_revision: int = Field(ge=1)
    opened_at: datetime | None = None
    body: ReportNotificationBodyV1


class ReportNotificationListV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    items: tuple[ReportNotificationItemV1, ...]
    unread_count: int = Field(ge=0)


class ReportNotificationOpenV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    notification: ReportNotificationItemV1
    report_snapshot_id: str
    report_snapshot_revision: int = Field(ge=1)
    secure_report_path: str


__all__ = [
    "ReportNotificationBodyV1",
    "ReportNotificationItemV1",
    "ReportNotificationListV1",
    "ReportNotificationOpenV1",
]
