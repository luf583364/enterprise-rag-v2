"""QR-03 orchestration for shadow comparison and primary single-writer memory."""

from __future__ import annotations

import hashlib
import json
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Literal

import anyio
from pydantic import BaseModel

from app.application.session_message_service import SessionMessageService
from app.application.attachment_analysis_reuse import reusable_attachment_view
from app.core.config import Settings
from app.domain.context.session_store import StoredConversationMessage
from app.domain.context.conversation_outcome import (
    CONVERSATION_OUTCOME_KEY,
    ConversationOutcomeStatus,
    stored_conversation_outcome,
)
from app.schemas.chat import ChatRequest, ChatTurn
from app.schemas.events import (
    AnswerDeltaEvent,
    AnswerViewEvent,
    CitationsEvent,
    DoneEvent,
    ErrorEvent,
    OfficeSkillRunEventV1,
    RouteEvent,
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
    user_message: StoredConversationMessage | None = None
    history_messages: tuple[StoredConversationMessage, ...] = ()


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
        binding = request.model_dump(mode="json", exclude={
            "history", "stream", "expected_session_revision", "client_correlation_id",
            "routing_trace_id", "execution_progress_version", "report_delivery_progress_version",
            "delivery_stream_version",
        })
        binding_digest = hashlib.sha256(
            json.dumps(binding, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        started = self._sessions.begin_turn(
            request.session_id,
            correlation_id=correlation,
            role="user",
            content=request.message,
            expected_revision=request.expected_session_revision,
            lease_seconds=self._settings.session_memory_turn_lease_seconds,
            history_limit=self._settings.session_memory_max_turns,
            structured_result={
                "_request_binding_digest": binding_digest,
                "version": "message-structured-result.v1",
                "blocks": [
                    {
                        "kind": "attachments",
                        "payload": {
                            "attachment_refs": list(request.attachment_refs),
                        },
                    }
                ],
            } if request.attachment_refs else {"_request_binding_digest": binding_digest},
        )
        return PreparedServerMemory(
            mode="primary",
            request=request.model_copy(update={"history": started.context_history}),
            correlation_id=correlation,
            user_revision=started.session_revision,
            user_message=started.user_message,
            history_messages=started.history_messages,
        )

    async def wrap_stream(
        self,
        events: AsyncIterator[BaseModel],
        prepared: PreparedServerMemory,
        *,
        retrieval_progress_text: str,
        attachment_reuse_key: str | None = None,
        model_sources: Callable[[str], dict] | None = None,
    ) -> AsyncIterator[BaseModel]:
        if prepared.mode != "primary":
            try:
                async for event in events:
                    yield event
            finally:
                close = getattr(events, "aclose", None)
                if close is not None:
                    with anyio.CancelScope(shield=True):
                        await close()
            return

        answer_parts: list[str] = []
        citations: list[dict] | None = None
        structured_blocks: list[dict] = []
        answer_view_model: dict | None = None
        office_skill_run: dict | None = None
        conversation_outcome: ConversationOutcomeStatus | None = None
        conversation_reason_codes: tuple[str, ...] = ()
        request_id: str | None = None
        closed = False
        try:
            async for event in events:
                if isinstance(event, StartEvent):
                    request_id = event.request_id
                elif isinstance(event, RouteEvent):
                    disposition = event.flags.get("route_plan_disposition")
                    if disposition == "reject":
                        conversation_outcome = (
                            "ready" if event.reason == "CANCELLED_BY_USER" else "refused"
                        )
                    raw_reasons = event.flags.get("reason_codes")
                    if isinstance(raw_reasons, (list, tuple)):
                        conversation_reason_codes = tuple(
                            str(item) for item in raw_reasons if str(item).strip()
                        )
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
                    conversation_reason_codes = tuple(event.view_model.reason_codes)
                elif isinstance(event, OfficeSkillRunEventV1):
                    if event.session_id != prepared.request.session_id or event.request_id != request_id:
                        raise ValueError("office task history binding mismatch")
                    office_skill_run = event.model_dump(mode="json")
                elif isinstance(event, ErrorEvent):
                    self._fail(prepared, error_code=event.code)
                    closed = True
                elif isinstance(event, DoneEvent) and not closed:
                    try:
                        structured_result = None
                        if answer_view_model is not None:
                            structured_result = {
                                "version": "message-structured-result.v2",
                                "answer_view_model": answer_view_model,
                            }
                            if attachment_reuse_key:
                                structured_result["attachment_analysis_request"] = {
                                    "message": prepared.request.message,
                                    "attachment_refs": prepared.request.attachment_refs,
                                }
                                if reusable_attachment_view(
                                    answer_view_model, prepared.request.attachment_refs
                                ):
                                    structured_result["attachment_analysis_reuse_key"] = (
                                        attachment_reuse_key
                                    )
                        elif structured_blocks:
                            structured_result = {
                                "version": "message-structured-result.v1",
                                "blocks": structured_blocks,
                            }
                        answer = "".join(answer_parts)
                        if office_skill_run is not None:
                            structured_result = {"version": "message-structured-result.v1",
                                                 "blocks": structured_blocks,
                                                 "office_skill_run": office_skill_run}
                        if model_sources is not None:
                            structured_result = {
                                **(structured_result or {}),
                                "_network_model_sources": model_sources(answer),
                            }
                        if conversation_outcome is not None:
                            structured_result = {
                                **(structured_result or {}),
                                CONVERSATION_OUTCOME_KEY: stored_conversation_outcome(
                                    conversation_outcome,
                                    reason_codes=conversation_reason_codes,
                                ),
                            }
                        self._sessions.complete_turn(
                            prepared.request.session_id,
                            correlation_id=prepared.correlation_id or "",
                            content=answer,
                            citations=citations,
                            structured_result=structured_result,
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
            try:
                close = getattr(events, "aclose", None)
                if close is not None:
                    with anyio.CancelScope(shield=True):
                        await close()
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
