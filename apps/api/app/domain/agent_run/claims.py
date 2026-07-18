"""Claim contracts; every numerical assertion must be traceable to evidence."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


class AnalysisClaim(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    claim_id: str = Field(default_factory=lambda: str(uuid4()))
    claim_type: Literal["numeric_fact", "comparison", "interpretation"]
    text: str
    metric_id: str | None = None
    numeric_value: float | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    entity_refs: list[str] = Field(default_factory=list)
    period_start: date | None = None
    period_end: date | None = None
    data_as_of: datetime | None = None
    status: Literal["proposed", "verified", "rejected", "hypothesis", "limitation"] = "proposed"
    reason_code: str | None = None


class VerifiedAnalysisSnapshot(BaseModel):
    """Immutable delivery source; later presentation/report layers only read it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    verified_snapshot_id: str = Field(default_factory=lambda: str(uuid4()))
    plan_id: str
    verified_claims: list[AnalysisClaim]
    evidence_item_ids: list[str]
    kpis: list[dict] = Field(default_factory=list)
    chart_specs: list[dict] = Field(default_factory=list)
    table_previews: list[dict] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    data_as_of: datetime
    version: str = "vas-v1"
    content_hash: str
