"""DTOs that identify one user request and its precomputed conversation context."""

from __future__ import annotations

from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from app.domain.context.query_plan import QueryPlan
from app.domain.query_routing.analysis_binding import AnalysisAnchorV1
from app.schemas.chat import ChatTurn

CONTEXT_PACKET_SCHEMA_VERSION = "context-packet.v1"


class AgentRunEnvelope(BaseModel):
    """Non-sensitive identity and release metadata for a single user request."""

    model_config = ConfigDict(frozen=True)

    agent_run_id: str = Field(default_factory=lambda: str(uuid4()))
    request_id: str
    session_id: str | None
    workspace_mode: str | None
    raw_query: str
    release_id: str | None = None
    model_version: str | None = None


class ContextPacket(BaseModel):
    """The sole working-memory result shared by all paths of an AgentRun."""

    model_config = ConfigDict(frozen=True)

    schema_version: Literal["context-packet.v1"] = CONTEXT_PACKET_SCHEMA_VERSION
    context_packet_id: str = Field(default_factory=lambda: str(uuid4()))
    analysis_anchor: AnalysisAnchorV1 | None = Field(default=None, exclude_if=lambda v: v is None)
    envelope: AgentRunEnvelope
    effective_query: str
    query_plan: QueryPlan
    selected_turns: list[ChatTurn] = Field(default_factory=list)
    recent_window: list[ChatTurn] = Field(default_factory=list)
    memory_summary: str = ""
    selection_mode: str = "none"
    relevance_reason: str = ""
    total_turns: int = 0
    selected_count: int = 0
    memory_tokens: int = 0
    mode: Literal["normal", "history_recall", "clarification"] = "normal"
