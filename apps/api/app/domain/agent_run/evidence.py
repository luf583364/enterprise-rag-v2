"""Evidence DTOs that keep facts, document excerpts and validation scope distinct."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


class EvidenceAssemblyContext(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    plan_id: str
    permission_scope: str
    entity_refs: list[str] = Field(default_factory=list)
    period_start: date | None = None
    period_end: date | None = None


class EvidenceBundleItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    item_id: str = Field(default_factory=lambda: str(uuid4()))
    requirement_id: str
    item_type: Literal["fact_payload", "knowledge_excerpt"]
    tool_call_id: str
    node_id: str
    source_versions: dict[str, str]
    data_as_of: datetime
    permission_scope: str
    entity_refs: list[str] = Field(default_factory=list)
    period_start: date | None = None
    period_end: date | None = None
    content: dict[str, Any]
    content_hash: str


class EvidenceBundle(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    bundle_id: str = Field(default_factory=lambda: str(uuid4()))
    plan_id: str
    items: list[EvidenceBundleItem] = Field(default_factory=list)
    requirement_coverage: dict[str, Literal["covered", "missing"]]
    tool_call_ids: list[str] = Field(default_factory=list)
