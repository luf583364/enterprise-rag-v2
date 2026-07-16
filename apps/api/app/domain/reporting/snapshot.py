"""Frozen request, job and immutable report snapshot contracts."""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.domain.reporting.period_resolver import ReportPeriod


class ReportRequest(BaseModel):
    report_type: str
    period_type: ReportPeriod
    anchor_date: date
    requested_by: str
    requested_by_role: str


class ReportJob(BaseModel):
    job_id: str
    report_request: ReportRequest
    status: Literal["pending", "running", "succeeded", "failed"]
    report_id: str | None = None
    error: str | None = None
    created_at: datetime
    updated_at: datetime


class ReportSnapshot(BaseModel):
    report_id: str
    report_type: str
    period_type: ReportPeriod | Literal["custom"]
    period_start: date
    period_end: date
    data_as_of: datetime
    template_id: str
    template_version: str
    metrics_snapshot: list[dict[str, Any]]
    charts_snapshot: list[dict[str, Any]]
    tables_snapshot: list[dict[str, Any]]
    narrative: str
    source_query_ids: list[str]
    plans_snapshot: list[dict[str, Any]] = Field(default_factory=list)
    detail_projection: list[dict[str, Any]] = Field(default_factory=list)
    source_snapshot: dict[str, Any] = Field(default_factory=dict)
    metric_versions: dict[str, str] = Field(default_factory=dict)
    trace_id: str | None = None
    release_id: str | None = None
    workspace_mode: Literal["business"] = "business"
    created_at: datetime
    created_by: str
    created_by_role: str
    status: Literal["ready"] = "ready"
    export_artifacts: dict[str, Any] = Field(default_factory=dict)
    content_hash: str
    is_latest: bool = True


def snapshot_content_hash(
    metrics_snapshot: list[dict[str, Any]],
    charts_snapshot: list[dict[str, Any]],
    tables_snapshot: list[dict[str, Any]],
    narrative: str,
    governance_snapshot: dict[str, Any] | None = None,
) -> str:
    payload = {
        "metrics_snapshot": metrics_snapshot,
        "charts_snapshot": charts_snapshot,
        "tables_snapshot": tables_snapshot,
        "narrative": narrative,
    }
    if governance_snapshot:
        payload["governance_snapshot"] = governance_snapshot
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def report_governance_snapshot(snapshot: ReportSnapshot) -> dict[str, Any]:
    payload = {
        "plans_snapshot": snapshot.plans_snapshot,
        "detail_projection": snapshot.detail_projection,
        "source_snapshot": snapshot.source_snapshot,
        "metric_versions": snapshot.metric_versions,
        "trace_id": snapshot.trace_id,
    }
    return payload if any(value for value in payload.values()) else {}
