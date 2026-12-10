"""Public report-center DTOs derived from governed report artifacts."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


ReportCenterStatus = Literal["generated", "failed", "delayed", "suspended"]
ReportCenterQuality = Literal["complete", "limited", "unknown"]
ReportCenterFormat = Literal["html", "pdf", "xlsx", "csv"]


class ReportCenterVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_id: str
    revision: int = Field(ge=1)
    schema_version: str
    definition_id: str
    report_family: str
    report_profile_id: str
    report_profile_revision: int = Field(ge=1)
    title: str
    granularity: str
    period_mode: str
    period_label: str
    period_start: datetime
    period_end_exclusive: datetime
    quality: ReportCenterQuality
    limitation_codes: tuple[str, ...] = ()
    material_limitations: tuple[str, ...] = ()
    data_as_of: datetime
    created_at: datetime
    created_by: str
    status: ReportCenterStatus = "generated"
    is_latest: bool
    is_archived: bool
    legacy_read_only: bool
    available_formats: tuple[ReportCenterFormat, ...]


class ReportCenterGroup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group_key: str
    definition_id: str
    report_family: str
    title: str
    granularity: str
    period_mode: str
    period_label: str
    period_start: datetime
    period_end_exclusive: datetime
    latest: ReportCenterVersion
    versions: tuple[ReportCenterVersion, ...] = Field(min_length=1)


class ReportCenterPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: tuple[ReportCenterGroup, ...]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total_groups: int = Field(ge=0)
    total_versions: int = Field(ge=0)
    integrity_failure_count: int | None = Field(default=None, ge=0)


class ReportArchiveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    archived: bool


class ReportArchiveResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_id: str
    archived: bool


class ReportRequestRecoveryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str
    report_id: str
    revision: int = Field(ge=1)
    status: Literal["generated"] = "generated"
    secure_report_path: str


class ReportExportJobResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    artifact_id: str
    report_id: str
    report_title: str
    report_revision: int | None = Field(default=None, ge=1)
    format: str
    status: Literal["queued", "running", "ready", "denied", "failed"]
    created_at: datetime
    created_by: str
    file_size_bytes: int = Field(ge=0)
    row_count: int | None = Field(default=None, ge=0)
    snapshot_content_hash: str | None = None
    artifact_sha256: str | None = None
    media_type: str | None = None
    error_message: str | None = None


class ReportExportJobListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: tuple[ReportExportJobResponse, ...]


class HistoricalAnalysisOutputRefResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    artifact_id: str
    artifact_schema_version: Literal["analysis-output-envelope.v2"]
    revision: int = Field(ge=1)
    artifact_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class HistoricalAnalysisSummaryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    analysis_output_ref: HistoricalAnalysisOutputRefResponse
    metric_ids: tuple[str, ...]
    dimension_ids: tuple[str, ...]
    outcome: Literal["deliverable", "deliverable_with_limitations"]
    limitation_codes: tuple[str, ...]
    data_as_of: datetime | None
    produced_at: datetime


class HistoricalAnalysisListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: tuple[HistoricalAnalysisSummaryResponse, ...]


__all__ = [
    "ReportArchiveRequest",
    "ReportArchiveResponse",
    "ReportCenterFormat",
    "ReportCenterGroup",
    "ReportCenterPage",
    "ReportCenterQuality",
    "ReportCenterStatus",
    "ReportCenterVersion",
    "ReportExportJobListResponse",
    "ReportExportJobResponse",
    "HistoricalAnalysisListResponse",
    "HistoricalAnalysisOutputRefResponse",
    "HistoricalAnalysisSummaryResponse",
    "ReportRequestRecoveryResponse",
]
