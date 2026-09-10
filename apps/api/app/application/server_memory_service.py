"""QR-03 orchestration for shadow comparison and primary single-writer memory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel

from app.application.session_message_service import SessionMessageService
from app.application.attachment_analysis_reuse import reusable_attachment_view
from app.core.config import Settings
from app.schemas.chat import ChatRequest, ChatTurn
from app.schemas.events import (
    AnswerDeltaEvent,
    AnswerViewEvent,
    CitationsEvent,
    DoneEvent,
    ErrorEvent,
    StartEvent,
    TableEvent,
)

ServerMemoryMode = Literal["disabled", "shadow", "primary"]


class ServerMemoryConfigurationError(RuntimeError):
    """An enabled mode is missing a mandatory data-control prerequisite."""


class ServerMemoryRequestInvalid(ValueError):
    """A primary request omitted its correlation or revision contract."""


@dataclass(frozen=True, slots=True)
class PreparedServerMemory:
    mode: ServerMemoryMode
    request: ChatRequest
    shadow_history: list[ChatTurn] | None = None
    correlation_id: str | None = None
    user_revision: int | None = None


def effective_server_memory_mode(settings: Settings) -> ServerMemoryMode:
    if not settings.flags.server_session_memory:
        return "disabled"
    mode = settings.server_session_memory_mode
    if mode == "disabled":
        return "disabled"
    if not (settings.flags.shared_context_tool and settings.flags.conversation_memory_actions):
        raise ServerMemoryConfigurationError(
            "server memory requires shared context and conversation memory actions"
        )
    return mode


class ServerMemoryService:
    def __init__(self, sessions: SessionMessageService, settings: Settings) -> None:
        self._sessions = sessions
        self._settings = settings
        self.mode = effective_server_memory_mode(settings)

    def prepare(self, request: ChatRequest) -> PreparedServerMemory:
        if self.mode == "disabled":
            return PreparedServerMemory(mode="disabled", request=request)
        if self.mode == "shadow":
            history = self._sessions.context_history(
                request.session_id,
                limit=self._settings.session_memory_max_turns,
            )
            state = self._sessions.turn_state(request.session_id)
            if (
                state.session_revision % 2 == 1
                and history
                and history[-1].role == "user"
                and history[-1].content == request.message
            ):
                # QR-02 clients may race their best-effort user mirror with
                # this request. Compare the same pre-request transcript.
                history = history[:-1]
            return PreparedServerMemory(
                mode="shadow",
                request=request,
                shadow_history=history,
            )

        correlation = str(request.client_correlation_id or "").strip()
        if not correlation or request.expected_session_revision is None:
            raise ServerMemoryRequestInvalid(
                "primary memory requires client_correlation_id and expected_session_revision"
            )
        started = self._sessions.begin_turn(
            request.session_id,
            correlation_id=correlation,
            role="user",
            content=request.message,
            expected_revision=request.expected_session_revision,
            lease_seconds=self._settings.session_memory_turn_lease_seconds,
            history_limit=self._settings.session_memory_max_turns,
        )
        return PreparedServerMemory(
            mode="primary",
            request=request.model_copy(update={"history": started.context_history}),
            correlation_id=correlation,
            user_revision=started.session_revision,
        )

    async def wrap_stream(
        self,
        events: AsyncIterator[BaseModel],
        prepared: PreparedServerMemory,
        *,
        retrieval_progress_text: str,
        attachment_reuse_key: str | None = None,
    ) -> AsyncIterator[BaseModel]:
        if prepared.mode != "primary":
            async for event in events:
                yield event
            return

        answer_parts: list[str] = []
        citations: list[dict] | None = None
        structured_blocks: list[dict] = []
        answer_view_model: dict | None = None
        request_id: str | None = None
        closed = False
        try:
            async for event in events:
                if isinstance(event, StartEvent):
                    request_id = event.request_id
                elif isinstance(event, AnswerDeltaEvent):
                    if event.content != retrieval_progress_text:
                        answer_parts.append(event.content)
                elif isinstance(event, CitationsEvent):
                    citations = [item.model_dump(mode="json") for item in event.items]
                elif isinstance(event, TableEvent):
                    structured_blocks.append(
                        {"kind": "table", "payload": event.model_dump(mode="json")}
                    )
                elif isinstance(event, AnswerViewEvent):
                    answer_view_model = event.view_model.model_dump(mode="json")
                elif isinstance(event, ErrorEvent):
                    self._fail(prepared, error_code=event.code)
                    closed = True
                elif isinstance(event, DoneEvent) and not closed:
                    try:
                        self._sessions.complete_turn(
                            prepared.request.session_id,
                            correlation_id=prepared.correlation_id or "",
                            content="".join(answer_parts),
                            citations=citations,
                            structured_result=(
                                {
                                    "version": "message-structured-result.v2",
                                    "answer_view_model": answer_view_model,
                                    **(
                                        {
                                            "attachment_analysis_request": {
                                                "message": prepared.request.message,
                                                "attachment_refs": prepared.request.attachment_refs,
                                            }
                                        }
                                        if attachment_reuse_key
                                        else {}
                                    ),
                                    **(
                                        {"attachment_analysis_reuse_key": attachment_reuse_key}
                                        if attachment_reuse_key
                                        and reusable_attachment_view(
                                            answer_view_model, prepared.request.attachment_refs
                                        )
                                        else {}
                                    ),
                                }
                                if answer_view_model is not None
                                else {
                                    "version": "message-structured-result.v1",
                                    "blocks": structured_blocks,
                                }
                                if structured_blocks
                                else None
                            ),
                            request_id=request_id or event.request_id,
                            expected_revision=prepared.user_revision or 0,
                        )
                    except Exception:
                        self._fail(prepared, error_code="assistant_persist_failed")
                        closed = True
                        yield ErrorEvent(
                            code="server_memory_write_failed",
                            message="server-side conversation persistence failed",
                        )
                    else:
                        closed = True
                yield event
        finally:
            if not closed:
                self._fail(prepared, error_code="stream_interrupted")

    def _fail(self, prepared: PreparedServerMemory, *, error_code: str) -> None:
        try:
            self._sessions.fail_turn(
                prepared.request.session_id,
                correlation_id=prepared.correlation_id or "",
                error_code=error_code,
            )
        except Exception:
            return
