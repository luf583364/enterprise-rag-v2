"""Frozen request, job and immutable report snapshot contracts."""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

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


REPORT_NARRATIVE_SNAPSHOT_V1 = "report-narrative-snapshot.v1"


class ReportNarrativeSnapshotV1(BaseModel):
    """Delivery-owned placement of already verified Answer View prose."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[REPORT_NARRATIVE_SNAPSHOT_V1] = REPORT_NARRATIVE_SNAPSHOT_V1
    narrative_id: str = Field(min_length=1, max_length=128)
    placement: Literal["executive", "performance", "dimension", "governance"]
    audience: Literal["management"] = "management"
    title: str = Field(min_length=1, max_length=512)
    body: str = Field(min_length=1, max_length=16_000)
    claim_text_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    claim_ids: tuple[str, ...] = Field(min_length=1, max_length=256)
    data_view_ids: tuple[str, ...] = Field(default_factory=tuple, max_length=64)
    citation_ids: tuple[str, ...] = Field(min_length=1, max_length=256)
    evidence_ids: tuple[str, ...] = Field(min_length=1, max_length=256)

    @model_validator(mode="after")
    def _binding_is_closed(self) -> "ReportNarrativeSnapshotV1":
        for values, label in (
            (self.claim_ids, "Claim"),
            (self.data_view_ids, "data view"),
            (self.citation_ids, "Citation"),
            (self.evidence_ids, "Evidence"),
        ):
            if len(values) != len(set(values)):
                raise ValueError(f"report narrative {label} IDs must be unique")
        if self.placement in {"dimension", "performance"} and not self.data_view_ids:
            raise ValueError(
                "performance and dimension report narratives require a data view binding"
            )
        if self.placement in {"executive", "governance"} and self.data_view_ids:
            raise ValueError(
                "executive and governance report narratives may not bind data views"
            )
        return self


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
    narratives_snapshot: list[ReportNarrativeSnapshotV1] = Field(default_factory=list)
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

    @model_validator(mode="after")
    def _narrative_citations_are_closed(self) -> "ReportSnapshot":
        if not self.narratives_snapshot:
            return self
        raw_citations = self.source_snapshot.get("citations")
        if not isinstance(raw_citations, list):
            raise ValueError(
                "report narratives require the frozen Citation-to-Evidence catalog"
            )
        evidence_by_citation = {
            item.get("citation_id"): item.get("evidence_id")
            for item in raw_citations
            if isinstance(item, dict)
            and isinstance(item.get("citation_id"), str)
            and isinstance(item.get("evidence_id"), str)
        }
        narrative_ids: set[str] = set()
        for narrative in self.narratives_snapshot:
            if narrative.narrative_id in narrative_ids:
                raise ValueError("report narrative IDs must be unique")
            narrative_ids.add(narrative.narrative_id)
            resolved = tuple(
                dict.fromkeys(
                    evidence_by_citation.get(citation_id)
                    for citation_id in narrative.citation_ids
                )
            )
            if None in resolved or set(resolved) != set(narrative.evidence_ids):
                raise ValueError(
                    "report narrative citations must resolve exactly to its Evidence IDs"
                )
            if len(narrative.claim_ids) == 1:
                expected_claim_text_hash = hashlib.sha256(
                    json.dumps(
                        {
                            "claim_id": narrative.claim_ids[0],
                            "text": narrative.body,
                        },
                        ensure_ascii=False,
                        sort_keys=True,
                        separators=(",", ":"),
                    ).encode("utf-8")
                ).hexdigest()
                if narrative.claim_text_hash != expected_claim_text_hash:
                    raise ValueError("report narrative Claim text hash mismatch")
        return self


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
    if snapshot.narratives_snapshot:
        payload["narratives_snapshot"] = [
            item.model_dump(mode="json") for item in snapshot.narratives_snapshot
        ]
    return payload if any(value for value in payload.values()) else {}
