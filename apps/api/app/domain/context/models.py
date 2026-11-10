"""ContextResolution — the structured-semantics DTO that replaces V1's free-text
query rewriting (fix package 二 / risk B). Never expose this directly over the
wire: app.schemas.events.ContextEvent is the sanitized subset clients see,
built from this DTO in app.application.conversation.chat_service."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

DialogueAct = Literal[
    "new_question", "follow_up", "verify_previous_answer", "clarify", "correction"
]


class ContextResolution(BaseModel):
    dialogue_act: DialogueAct
    standalone_query: str
    entities: dict[str, str] = Field(default_factory=dict)
    must_retrieve: bool
    must_cite: bool
    inherited_context: dict[str, Any] | None = None
