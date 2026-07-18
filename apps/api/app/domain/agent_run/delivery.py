"""Delivery DTOs derived solely from a Verified Analysis Snapshot."""

from __future__ import annotations

from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


class InlinePresentation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    summary: str
    claim_texts: list[str]
    kpis: list[dict] = Field(default_factory=list)
    charts: list[dict] = Field(default_factory=list)
    table_previews: list[dict] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class DeliveryAction(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    action_type: Literal["generate_full_report"] = "generate_full_report"
    verified_snapshot_id: str
    label: str = "生成完整报告"


class VerifiedReportJob(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    job_id: str = Field(default_factory=lambda: f"verified-report-job-{uuid4()}")
    verified_snapshot_id: str
    status: Literal["pending", "running", "succeeded", "failed"]
    report_id: str | None = None
    error: str | None = None


class ReportReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    job_id: str
    status: Literal["pending", "running", "succeeded", "failed"]
    report_id: str | None = None
    error_code: str | None = None


class DeliveryBundle(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["ready", "partial_ready", "report_running", "failed"]
    inline: InlinePresentation | None = None
    report: ReportReference | None = None
    actions: list[DeliveryAction] = Field(default_factory=list)
