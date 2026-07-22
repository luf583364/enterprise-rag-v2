"""Chat request/response DTOs. Mirrored in packages/shared-types/src/chat.ts."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, Field

from app.domain.workspace.models import WorkspaceMode
from app.schemas.events import CitationItem


class ChatTurn(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    message: str
    session_id: str = "default"
    kb_id: str | None = None
    collection_name: str | None = None
    history: list[ChatTurn] = Field(default_factory=list)
    stream: bool = True
    workspace_mode: WorkspaceMode = "knowledge"
    routing_trace_id: UUID | None = None
    # Client-generated retry correlation only. The server remains authoritative
    # for request_id/trace_id and binds this value to the owned session.
    client_correlation_id: str | None = Field(default=None, min_length=1, max_length=64)
    expected_session_revision: int | None = Field(default=None, ge=0)


class ChatResponse(BaseModel):
    """Non-stream shape (kept for legacy/test parity). The streaming path emits
    the events in schemas/events.py instead."""

    answer: str = ""
    table: dict | None = None
    route: str = ""
    citations: list[CitationItem] = Field(default_factory=list)
    request_id: str = ""
