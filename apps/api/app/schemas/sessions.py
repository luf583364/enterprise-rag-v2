"""Session/message DTOs (P1-2). Mirrored in apps/web/src/types/sessions.ts
once the frontend wires server sessions (Codex task; until then the web app
keeps its local Pinia pools — the shapes here already match its ChatSession
`type: "dialogue" | "qa"` split so the swap is mechanical)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel

SessionType = Literal["dialogue", "qa"]


class SessionDTO(BaseModel):
    session_id: str
    session_type: SessionType
    title: str = ""
    created_at: str
    updated_at: str


class CreateSessionRequest(BaseModel):
    session_type: SessionType
    title: str = ""


class RenameSessionRequest(BaseModel):
    title: str


class MessageDTO(BaseModel):
    message_id: str
    session_id: str
    role: Literal["user", "assistant"]
    content: str
    citations: list[dict[str, Any]] | None = None  # CitationItem dicts (frozen shape)
    request_id: str | None = None  # joins a message to its observability trace
    created_at: str


class AppendMessageRequest(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    citations: list[dict[str, Any]] | None = None
    request_id: str | None = None
