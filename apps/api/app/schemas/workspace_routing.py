"""Wire contracts for top-level unified-dialogue routing."""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.domain.workspace.intent_router import WorkspaceRouteDecision
from app.domain.workspace.models import RoutingPreference
from app.schemas.chat import ChatTurn


class WorkspaceRouteRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    session_id: str = "default"
    routing_preference: RoutingPreference = "auto"
    kb_id: str | None = None
    history: list[ChatTurn] = Field(default_factory=list, max_length=20)


class WorkspaceRouteResponse(BaseModel):
    trace_id: str
    decision: WorkspaceRouteDecision
