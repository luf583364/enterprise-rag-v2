"""Wire contracts for top-level unified-dialogue routing."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.domain.workspace.intent_router import WorkspaceRouteDecision
from app.domain.workspace.models import RoutingPreference
from app.schemas.chat import ChatTurn


class WorkspaceRouteRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    session_id: str = "default"
    routing_preference: RoutingPreference = "auto"
    kb_id: str | None = None
    resource_scope_mode: Literal["auto", "scoped", "all_authorized"] = "auto"
    resource_ids: list[str] = Field(default_factory=list, max_length=32)
    history: list[ChatTurn] = Field(default_factory=list, max_length=20)

    @model_validator(mode="before")
    @classmethod
    def _infer_legacy_resource_scope(cls, value: object) -> object:
        if not isinstance(value, dict) or "resource_scope_mode" in value:
            return value
        if value.get("kb_id") or value.get("resource_ids"):
            return {**value, "resource_scope_mode": "scoped"}
        return value

    @model_validator(mode="after")
    def _validate_resource_scope(self) -> "WorkspaceRouteRequest":
        normalized = list(dict.fromkeys(item.strip() for item in self.resource_ids if item.strip()))
        self.resource_ids[:] = normalized
        if self.resource_scope_mode == "scoped":
            if not normalized and not (self.kb_id or "").strip():
                raise ValueError("scoped resource mode requires at least one resource")
        elif normalized or (self.kb_id or "").strip():
            raise ValueError("explicit resources are accepted only in scoped mode")
        return self


class WorkspaceRouteResponse(BaseModel):
    trace_id: str
    decision: WorkspaceRouteDecision
