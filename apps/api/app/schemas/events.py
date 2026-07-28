"""SSE event contract — **FROZEN 2026-06-26** (P0 exit gate, human decision).

Event name decided: `answer_delta` (not `delta` — explicit, won't collide with
any future *_delta event such as a hypothetical retrieval_delta). Any further
change to this contract must update, in the same PR: packages/shared-types/ +
apps/web/src/types/events.ts + apps/web/src/utils/sseParser.ts + the regression
cases (iron law #10 — no silent contract change).

Canonical event order on the wire:
  start → context? → route → retrieval? → (answer_delta* | table) → citations? →
  warning* → (error)? → done
Invariants the parser/tests enforce: start first, done last, no answer_delta
after error, citations not interleaved into answer_delta.

When `FF_V2_DELIVERY_VIEW_SSE_V1` is enabled, one authoritative `answer_view`
may follow the compatible text/table/citation events and must precede `done`.
It is idempotent by `content_hash`; a conflicting second view fails closed.
"""

from __future__ import annotations

import json
from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from app.domain.agent_run.answer_view_model import AnswerViewModelV1


class EventType(str, Enum):
    start = "start"
    context = "context"
    route = "route"
    retrieval = "retrieval"
    answer_delta = "answer_delta"
    table = "table"
    citations = "citations"
    answer_view = "answer_view"
    warning = "warning"
    error = "error"
    done = "done"


class CitationItem(BaseModel):
    """Single source of truth for a citation, end-to-end (iron law #9).
    Mirrored in packages/shared-types/src/chat.ts."""

    citation_id: str
    source_type: Literal["table_fact", "chunk", "db_row"] = "chunk"
    file_id: str | None = None
    file_name: str | None = None
    page: int | None = None
    table_id: str | None = None
    score: float | None = None
    source_span: str | None = None
    preview_text: str | None = None


class StartEvent(BaseModel):
    type: Literal[EventType.start] = EventType.start
    request_id: str
    session_id: str
    timestamp: str


class ContextEvent(BaseModel):
    type: Literal[EventType.context] = EventType.context
    dialogue_act: Literal[
        "new_question", "follow_up", "verify_previous_answer", "clarify", "correction"
    ]
    standalone_query: str
    inherits_previous_turn: bool = False


class RouteClarificationEvent(BaseModel):
    pending_route_state_id: str = Field(min_length=1, max_length=128)
    resume_token: str = Field(min_length=24, max_length=512)
    attempt: int = Field(ge=1)
    max_attempts: int = Field(ge=1)
    expires_at: datetime

    @model_validator(mode="after")
    def _validate_credential(self) -> "RouteClarificationEvent":
        if self.attempt > self.max_attempts:
            raise ValueError("clarification attempt exceeds max_attempts")
        if self.expires_at.tzinfo is None or self.expires_at.utcoffset() is None:
            raise ValueError("clarification expiry must be timezone-aware")
        return self


class RouteEvent(BaseModel):
    type: Literal[EventType.route] = EventType.route
    route: Literal["doc", "db", "chat", "hybrid", "clarify"]
    reason: str = ""
    flags: dict[str, Any] = Field(default_factory=dict)
    clarification: RouteClarificationEvent | None = None


class RetrievalEvent(BaseModel):
    type: Literal[EventType.retrieval] = EventType.retrieval
    planner: str
    table_fact_hits: int = 0
    vector_hits: int = 0
    rerank_hits: int = 0


class AnswerDeltaEvent(BaseModel):
    type: Literal[EventType.answer_delta] = EventType.answer_delta
    content: str


class TablePresentationMeta(BaseModel):
    version: Literal["table-presentation.v1"] = "table-presentation.v1"
    progressive_reveal: bool = True
    row_batch_size: int = Field(default=1, ge=1, le=100)


class TableSourceMeta(BaseModel):
    """Citation-safe source identity for a structured table result."""

    version: Literal["table-source.v1"] = "table-source.v1"
    source_kind: Literal["database", "analytics"]
    source_profile: Literal["smoke", "validation_snapshot", "production"]
    source_id: str = Field(min_length=1, max_length=128)
    source_name: str | None = Field(default=None, max_length=256)


class TableEvent(BaseModel):
    type: Literal[EventType.table] = EventType.table
    columns: list[str]
    rows: list[list[Any]]
    table_name: str | None = None
    presentation: TablePresentationMeta | None = None
    source: TableSourceMeta | None = None


class CitationsEvent(BaseModel):
    type: Literal[EventType.citations] = EventType.citations
    items: list[CitationItem] = Field(default_factory=list)


class AnswerViewEvent(BaseModel):
    """Final governed Delivery projection; legacy answer text remains compatible."""

    type: Literal[EventType.answer_view] = EventType.answer_view
    view_model: AnswerViewModelV1


class WarningEvent(BaseModel):
    type: Literal[EventType.warning] = EventType.warning
    code: str
    message: str


class ErrorEvent(BaseModel):
    type: Literal[EventType.error] = EventType.error
    code: str
    message: str


class DoneEvent(BaseModel):
    type: Literal[EventType.done] = EventType.done
    request_id: str
    latency_ms: int


def sse(event: BaseModel) -> str:
    """Serialize a pydantic event model into an SSE block (`event:`/`data:` + blank line)."""
    etype = getattr(event, "type")
    etype = etype.value if isinstance(etype, EventType) else str(etype)
    data = json.dumps(event.model_dump(mode="json"), ensure_ascii=False)
    return f"event: {etype}\ndata: {data}\n\n"
