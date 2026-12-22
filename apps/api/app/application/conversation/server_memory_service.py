"""QR-03 orchestration for shadow comparison and primary single-writer memory."""

from __future__ import annotations

import hashlib
import json
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Literal

import anyio
from pydantic import BaseModel

from app.application.conversation.session_message_service import SessionMessageService
from app.application.analysis.attachment_analysis_reuse import reusable_attachment_view
from app.core.config import Settings
from app.domain.context.session_store import StoredConversationMessage
from app.domain.context.query_plan import CONTEXT_DEPENDENT_FALLBACK, QueryPlan, history_recall_plan
from app.domain.agent_run.models import ContextPacket
from app.domain.query_routing.analysis_binding import AnalysisAnchorV1
from app.domain.query_routing.query_envelope import QueryEnvelope
from app.domain.agent_run.task_progress_v2 import ExecutionTaskProgressV2
from app.domain.context.conversation_outcome import (
    CONVERSATION_OUTCOME_KEY,
    HISTORY_RECALL_VALIDATED_KEY,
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
    AgentFilesEvent,
    RouteEvent,
    StartEvent,
    TableEvent,
    TaskProgressEvent,
    WarningEvent,
)

ServerMemoryMode = Literal["disabled", "shadow", "primary"]


class ServerMemoryConfigurationError(RuntimeError):
    """An enabled mode is missing a mandatory data-control prerequisite."""


class ServerMemoryRequestInvalid(ValueError):
    """A primary request omitted its correlation or revision contract."""


@dataclass(slots=True)
class AnalysisTurn:
    """Request-scoped exchange with the existing primary message writer."""

    previous: AnalysisAnchorV1 | None = None
    completed: AnalysisAnchorV1 | None = None

    def attach(self, packet: ContextPacket) -> ContextPacket:
        plan = packet.query_plan
        if not self.previous:
            return packet
        if (
            packet.mode == "clarification"
            and plan.action == "clarify"
            and plan.rule_hit == CONTEXT_DEPENDENT_FALLBACK
            and not plan.reason_tags
            and self.previous.has_threshold_operand(plan.raw_query)
        ):
            # No rewrite provider made a decision. Let the existing semantic
            # call check the proposed change against the trusted conditions.
            review = QueryPlan(
                raw_query=plan.raw_query,
                action="pass_through",
                relation_type="recent_context_followup",
                history_scope="recent",
                rule_hit=CONTEXT_DEPENDENT_FALLBACK,
            )
            return packet.model_copy(
                update={
                    "mode": "normal",
                    "analysis_anchor": self.previous,
                    "effective_query": plan.raw_query,
                    "query_plan": review,
                }
            )
        if packet.mode != "normal":
            return packet
        if plan.action == "rewrite" and plan.relation_type == "recent_context_followup":
            # A text rewrite can erase the calendar operator. Preserve the raw
            # request and let the semantic candidate name the requested change.
            plan = plan.model_copy(
                update={"action": "pass_through", "effective_query": plan.raw_query}
            )
        elif plan.action != "pass_through":
            return packet
        return packet.model_copy(
            update={
                "analysis_anchor": self.previous,
                "effective_query": plan.raw_query,
                "query_plan": plan,
            }
        )

    @classmethod
    def prepare(cls, prepared: PreparedServerMemory, envelope: QueryEnvelope, ttl_seconds: int):
        if (
            not prepared.history_messages
            or prepared.request.clarification_resume
            or prepared.request.attachment_refs
            or not prepared.user_message
        ):
            return cls()
        last = prepared.history_messages[-1]
        if (
            last.role != "assistant"
            or last.delivery_status != "complete"
            or last.session_id != envelope.conversation_context.conversation_session_id
            or last.actor_id != envelope.actor_context.actor_id
            or last.ordinal is None
            or last.ordinal + 1 != prepared.user_message.ordinal
        ):
            return cls()
        raw = (last.structured_result or {}).get("_analysis_anchor")
        if raw is not None:
            try:
                anchor = AnalysisAnchorV1.model_validate(raw)
            except ValueError:
                return cls()
            if anchor.request_id == last.request_id and anchor.current(envelope, ttl_seconds):
                return cls(previous=anchor)
        return cls()


@dataclass(frozen=True, slots=True)
class PreparedServerMemory:
    mode: ServerMemoryMode
    request: ChatRequest
    shadow_history: list[ChatTurn] | None = None
    correlation_id: str | None = None
    user_revision: int | None = None
    user_message: StoredConversationMessage | None = None
    history_messages: tuple[StoredConversationMessage, ...] = ()
    inherited_attachment_refs: tuple[str, ...] = ()
    inaccessible_knowledge_messages: int = 0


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


def active_history_start(messages: tuple[StoredConversationMessage, ...]) -> int:
    """Keep completed cancellations readable without carrying over a closed task."""
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        outcome = (message.structured_result or {}).get(CONVERSATION_OUTCOME_KEY)
        if (
            message.role == "assistant"
            and isinstance(outcome, dict)
            and outcome.get("status") == "ready"
            and isinstance(outcome.get("reason_codes"), (list, tuple))
            and "CANCELLED_BY_USER" in outcome["reason_codes"]
        ):
            return index + 1
    return 0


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
        from app.domain.context.chat_request_binding import chat_request_binding

        binding = chat_request_binding(request)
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
            }
            if request.attachment_refs
            else {"_request_binding_digest": binding_digest},
        )
        messages, history = started.history_messages, started.context_history
        if (
            self._settings.flags.supervisor_analysis_clarification_v1
            and not request.clarification_resume
            and history_recall_plan(request.message, history) is None
        ):
            # Local and model-egress histories must use the same task boundary.
            start = active_history_start(messages)
            messages, history = messages[start:], history[start:]
        return PreparedServerMemory(
            mode="primary",
            request=request.model_copy(update={"history": history}),
            correlation_id=correlation,
            user_revision=started.session_revision,
            user_message=started.user_message,
            history_messages=messages,
            inaccessible_knowledge_messages=started.inaccessible_knowledge_messages,
        )

    async def wrap_stream(
        self,
        events: AsyncIterator[BaseModel],
        prepared: PreparedServerMemory,
        *,
        retrieval_progress_text: str,
        attachment_reuse_key: str | None = None,
        detail_rules_read: dict[str, str] | None = None,
        model_sources: Callable[[str], dict] | None = None,
        presentation_access_binding: dict | None = None,
        analysis_turn: AnalysisTurn | None = None,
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
        mixed_note = None
        mixed_detail = False
        summary_before_detail = ""
        citations: list[dict] | None = None
        structured_blocks: list[dict] = []
        answer_view_model: dict | None = None
        office_skill_run: dict | None = None
        agent_files: dict | None = None
        execution_progress: dict | None = None
        conversation_outcome: ConversationOutcomeStatus | None = None
        conversation_reason_codes: tuple[str, ...] = ()
        request_id: str | None = None
        history_recalled = False
        closed = False
        try:
            async for event in events:
                if isinstance(event, StartEvent):
                    request_id = event.request_id
                elif isinstance(event, RouteEvent):
                    history_recalled = history_recalled or event.reason == "CHAT_HISTORY_RECALL"
                    if event.reason == "mixed_shipment_result":
                        mixed_detail = True
                        summary_before_detail = "".join(answer_parts)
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
                elif isinstance(event, WarningEvent) and event.code in {
                    "MIXED_TASK_ORDER_REQUIRED",
                    "MIXED_TASK_SHIPMENT_UNDELIVERED",
                }:
                    mixed_note = event.message
                    conversation_outcome = "partial"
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
                    if (
                        event.session_id != prepared.request.session_id
                        or event.request_id != request_id
                    ):
                        raise ValueError("office task history binding mismatch")
                    office_skill_run = event.model_dump(mode="json")
                elif isinstance(event, ErrorEvent):
                    self._fail(
                        prepared, error_code=event.code, execution_progress=execution_progress
                    )
                    closed = True
                elif isinstance(event, TaskProgressEvent):
                    if event.progress.request_id != request_id:
                        raise ValueError("execution progress request binding mismatch")
                    execution_progress = self._progress(
                        prepared, event.progress.model_dump(mode="json")
                    )
                elif isinstance(event, AgentFilesEvent):
                    from app.application.orchestration.bounded_agent_online import CURRENT_RUN

                    active_run = CURRENT_RUN.get()
                    if (
                        event.session_id != prepared.request.session_id
                        or active_run is None
                        or event.run_id != active_run[1]
                    ):
                        raise ValueError("agent files history binding mismatch")
                    value = event.model_dump(mode="json")
                    if agent_files is not None and agent_files != value:
                        raise ValueError("agent files history conflict")
                    agent_files = value
                elif isinstance(event, DoneEvent) and not closed:
                    try:
                        structured_result = None
                        if answer_view_model is not None:
                            structured_result = {
                                "version": "message-structured-result.v2",
                                "answer_view_model": answer_view_model,
                            }
                            if presentation_access_binding is not None:
                                structured_result["presentation_access_binding"] = (
                                    presentation_access_binding
                                )
                            if mixed_note:
                                structured_result["shipment_followup"] = mixed_note
                            if attachment_reuse_key and not (mixed_note or mixed_detail):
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
                        if detail_rules_read:
                            # shortcut: omit row facts from model-readable history until history has scoped detail reauthorization.
                            note = "订单明细需按当前权限重新查询。"
                            citations = []
                            if mixed_detail and structured_result and answer_view_model:
                                structured_result["shipment_followup"] = note
                                answer = summary_before_detail + "\n\n" + note
                            else:
                                answer = note
                        if office_skill_run is not None:
                            structured_result = {
                                "version": "message-structured-result.v1",
                                "blocks": structured_blocks,
                                "office_skill_run": office_skill_run,
                            }
                        if agent_files is not None:
                            structured_result = {
                                **(
                                    structured_result
                                    or {"version": "message-structured-result.v1", "blocks": []}
                                ),
                                "agent_files": agent_files,
                            }
                        execution_progress = self._progress(prepared, execution_progress)
                        if execution_progress is not None:
                            structured_result = {
                                **(
                                    structured_result
                                    or {"version": "message-structured-result.v1", "blocks": []}
                                ),
                                "execution_progress": execution_progress,
                            }
                            if execution_progress.get("supervisor_plan") is not None:
                                structured_result["supervisor_plan"] = execution_progress[
                                    "supervisor_plan"
                                ]
                            if execution_progress.get("supervisor_state") is not None:
                                structured_result["supervisor_state"] = execution_progress[
                                    "supervisor_state"
                                ]
                        supervisor_plan, supervisor_state = self._supervisor_projection(
                            prepared,
                            request_id=request_id or event.request_id,
                        )
                        if supervisor_plan is not None:
                            structured_result = {
                                **(
                                    structured_result
                                    or {"version": "message-structured-result.v1", "blocks": []}
                                ),
                                "supervisor_plan": supervisor_plan,
                            }
                        if supervisor_state is not None:
                            structured_result = {
                                **(
                                    structured_result
                                    or {"version": "message-structured-result.v1", "blocks": []}
                                ),
                                "supervisor_state": supervisor_state,
                            }
                        if model_sources is not None:
                            structured_result = {
                                **(structured_result or {}),
                                "_network_model_sources": model_sources(answer),
                            }
                        if (
                            history_recalled
                            and self._settings.flags.resource_authorization_runtime_mode
                            == "enforce"
                        ):
                            structured_result = {
                                **(structured_result or {}),
                                HISTORY_RECALL_VALIDATED_KEY: True,
                            }
                        if conversation_outcome is not None:
                            structured_result = {
                                **(structured_result or {}),
                                CONVERSATION_OUTCOME_KEY: stored_conversation_outcome(
                                    conversation_outcome,
                                    reason_codes=conversation_reason_codes,
                                ),
                            }
                        if (
                            analysis_turn
                            and analysis_turn.completed
                            and answer
                            and analysis_turn.completed.request_id
                            == (request_id or event.request_id)
                        ):
                            structured_result = {
                                **(structured_result or {}),
                                "_analysis_anchor": analysis_turn.completed.model_dump(mode="json"),
                            }
                        saved = self._sessions.complete_turn(
                            prepared.request.session_id,
                            correlation_id=prepared.correlation_id or "",
                            content=answer,
                            citations=citations,
                            structured_result=structured_result,
                            request_id=request_id or event.request_id,
                            expected_revision=prepared.user_revision or 0,
                        )
                        if saved.message.delivery_status == "complete":
                            event = event.model_copy(
                                update={"message_id": saved.message.message_id}
                            )
                    except Exception:
                        self._fail(
                            prepared,
                            error_code="assistant_persist_failed",
                            execution_progress=execution_progress,
                        )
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
                    self._fail(
                        prepared,
                        error_code="stream_interrupted",
                        execution_progress=execution_progress,
                    )

    def _progress(self, prepared: PreparedServerMemory, observed: dict | None) -> dict | None:
        from app.application.orchestration.bounded_agent_online import CURRENT_RUN

        active = CURRENT_RUN.get()
        if active is not None and active[0] is not None:
            state = active[0].read(active[1])
            if state["session_id"] != prepared.request.session_id:
                raise ValueError("execution progress session binding mismatch")
            saved = state.get("execution_progress")
            if (
                saved is not None
                and observed is not None
                and saved["request_id"] != observed["request_id"]
            ):
                raise ValueError("execution progress request binding mismatch")
            if saved is not None and (
                observed is None or saved["sequence"] >= observed["sequence"]
            ):
                observed = saved
        if observed is None:
            return None
        progress = ExecutionTaskProgressV2.model_validate(observed)
        if active is not None and progress.agent_run_id not in {None, active[1]}:
            raise ValueError("execution progress run binding mismatch")
        return progress.model_dump(mode="json")

    def _supervisor_projection(
        self,
        prepared: PreparedServerMemory,
        *,
        request_id: str,
    ) -> tuple[dict | None, dict | None]:
        from app.application.orchestration.bounded_agent_online import CURRENT_RUN
        from app.application.orchestration.supervisor_task_plan import (
            SupervisorTaskPlanV1,
            build_supervisor_state,
        )

        active = CURRENT_RUN.get()
        if active is None or active[0] is None:
            return None, None
        state = active[0].read(active[1])
        if state["session_id"] != prepared.request.session_id:
            raise ValueError("supervisor projection session binding mismatch")
        journal_request_id = next(
            (
                event.get("request_id")
                for event in reversed(state.get("events", ()))
                if event.get("type") == "start" and event.get("request_id")
            ),
            None,
        )
        if journal_request_id is not None and journal_request_id != request_id:
            raise ValueError("supervisor projection request binding mismatch")
        request_id = journal_request_id or request_id
        raw_plan = state.get("supervisor_plan")
        if raw_plan is None:
            return None, None
        plan = SupervisorTaskPlanV1.model_validate(raw_plan)
        progress = state.get("execution_progress") or {}
        projection = build_supervisor_state(
            state,
            request_id=request_id,
            phase=progress.get("phase"),
            status=progress.get("status") or state.get("status"),
        )
        return (
            plan.public_projection().model_dump(mode="json"),
            projection.model_dump(mode="json") if projection is not None else None,
        )

    def _fail(
        self,
        prepared: PreparedServerMemory,
        *,
        error_code: str,
        execution_progress: dict | None = None,
    ) -> None:
        try:
            execution_progress = self._progress(prepared, execution_progress)
        except (ValueError, KeyError):
            # Invalid presentation metadata must not prevent releasing a failed turn.
            execution_progress = None
        try:
            self._sessions.fail_turn(
                prepared.request.session_id,
                correlation_id=prepared.correlation_id or "",
                error_code=error_code,
                execution_progress=execution_progress,
            )
        except Exception:
            return
