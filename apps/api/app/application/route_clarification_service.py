"""Bounded clarification lifecycle for immutable RoutePlan revisions."""

from __future__ import annotations

import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from pydantic import BaseModel, ConfigDict

from app.domain.agent_run.models import ContextPacket
from app.domain.db.slots import extract_slots
from app.domain.query_routing.pending_state import (
    PendingRouteResume,
    PendingRouteState,
    PendingRouteStateStore,
    PendingRouteStateUnavailable,
    hash_resume_token,
)
from app.domain.query_routing.query_envelope import QueryEnvelope
from app.domain.query_routing.route_plan import AuthorizedScopeGrantRef, ScopeIntent

_TIME_SIGNAL = re.compile(
    r"(?:20\d{2}|19\d{2})\s*年|\d{4}[-/.]\d{1,2}|(?:本|上|下)?(?:年|季|季度|月|周)|至今|最近"
)
_COMPARISON_SIGNAL = re.compile(r"同比|环比|对比|比较|相比|较上|基准")
_REPORT_SCOPE_SIGNAL = re.compile(
    r"(?:销售|sales).*(?:日报|周报|月报|daily\s*report|weekly\s*report|monthly\s*report)"
    r"|(?:日报|周报|月报|daily\s*report|weekly\s*report|monthly\s*report).*(?:销售|sales)",
    re.IGNORECASE,
)

_CLARIFICATION_PRIORITY = (
    "objective",
    "semantic_understanding",
    "goal_type",
    "registered_goal",
    "business_identifier",
    "order_identifier",
    "entity",
    "timezone",
    "time_scope",
    "time_range",
    "comparison_basis",
    "report_scope",
)
_SAFE_QUESTIONS = {
    "objective": "请明确这次希望完成的任务。",
    "semantic_understanding": "请明确这次希望完成的任务。",
    "goal_type": "请明确这次希望完成的任务。",
    "registered_goal": "请明确这次希望完成的任务。",
    "business_identifier": "请补充完整的业务标识。",
    "order_identifier": "请补充完整的业务标识。",
    "entity": "请明确需要分析的对象。",
    "timezone": "请明确时间范围所采用的时区。",
    "time_scope": "请补充需要分析的时间范围。",
    "time_range": "请补充需要分析的时间范围。",
    "comparison_basis": "请补充需要采用的比较基准。",
    "report_scope": "请明确报告需要覆盖的范围。",
}
_GENERIC_SAFE_QUESTION = "请补充完成本次请求所需的关键信息。"


@dataclass(frozen=True, slots=True)
class ClarificationFocus:
    """The single policy-selected blocker exposed for this revision."""

    requirement: str
    safe_question: str


def clarification_focus(missing_requirements: tuple[str, ...]) -> ClarificationFocus:
    """Select one blocker without consuming query or model-authored wording."""

    normalized = tuple(
        dict.fromkeys(
            value.strip()
            for value in missing_requirements
            if isinstance(value, str) and value.strip()
        )
    )
    if not normalized:
        raise ValueError("clarification requires at least one missing requirement")
    available = set(normalized)
    requirement = next(
        (item for item in _CLARIFICATION_PRIORITY if item in available),
        sorted(available)[0],
    )
    return ClarificationFocus(
        requirement=requirement,
        safe_question=_SAFE_QUESTIONS.get(requirement, _GENERIC_SAFE_QUESTION),
    )


class IssuedPendingRouteState(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    state: PendingRouteState
    resume_token: str


class RouteClarificationService:
    """Create, resume and close actor-owned clarification state.

    The service never calls an LLM, retriever, database or tool.  It only
    decides whether the current top-level ContextPacket can resume a pending
    chain and maintains safe persistence metadata.
    """

    def __init__(
        self,
        store: PendingRouteStateStore,
        *,
        max_attempts: int = 3,
        ttl_seconds: int = 600,
        token_factory: Callable[[], str] | None = None,
        state_id_factory: Callable[[], str] | None = None,
    ) -> None:
        if max_attempts < 1 or max_attempts > 5:
            raise ValueError("pending route max_attempts must be between 1 and 5")
        if ttl_seconds < 30:
            raise ValueError("pending route ttl_seconds must be at least 30")
        self._store = store
        self._max_attempts = max_attempts
        self._ttl_seconds = ttl_seconds
        self._token_factory = token_factory or (lambda: secrets.token_urlsafe(32))
        self._state_id_factory = state_id_factory or (lambda: f"pending:{secrets.token_hex(16)}")

    def open(
        self,
        *,
        envelope: QueryEnvelope,
        route_plan_id: str,
        route_plan_revision: int,
        unresolved_goal_types: tuple[str, ...],
        resolved_slot_refs: tuple[str, ...],
        missing_requirements: tuple[str, ...],
        scope_intent: ScopeIntent,
        grant_ref: AuthorizedScopeGrantRef | None,
        now: datetime,
    ) -> IssuedPendingRouteState:
        token = self._token_factory()
        state = PendingRouteState(
            pending_state_id=self._state_id_factory(),
            actor_id=envelope.actor_context.actor_id,
            conversation_session_id=envelope.conversation_context.conversation_session_id,
            original_request_id=envelope.request_context.request_id,
            original_trace_id=envelope.request_context.trace_id,
            route_plan_id=route_plan_id,
            route_plan_revision=route_plan_revision,
            current_request_id=envelope.request_context.request_id,
            current_trace_id=envelope.request_context.trace_id,
            unresolved_goal_types=tuple(sorted(set(unresolved_goal_types))),
            resolved_slot_refs=tuple(sorted(set(resolved_slot_refs))),
            missing_requirements=tuple(sorted(set(missing_requirements))),
            scope_intent=scope_intent,
            authorized_scope_grant_ref=grant_ref,
            attempt=1,
            max_attempts=self._max_attempts,
            resume_token_hash=hash_resume_token(token),
            created_at=now,
            expires_at=now + timedelta(seconds=self._ttl_seconds),
        )
        self._store.create(state)
        return IssuedPendingRouteState(state=state, resume_token=token)

    def pending_for_packet(
        self,
        *,
        envelope: QueryEnvelope,
        packet: ContextPacket,
        continuation: PendingRouteResume | None,
        now: datetime,
    ) -> PendingRouteState | None:
        state = self._store.find_open(
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
            now=now,
        )
        if state is None:
            if continuation is not None:
                raise PendingRouteStateUnavailable("pending state unavailable")
            return None
        if continuation is None:
            reason = (
                "CONTINUATION_CREDENTIAL_MISSING"
                if _is_clarification_response(packet, state.missing_requirements)
                else "NEW_QUESTION_REPLACED_PENDING"
            )
            self.close(state, reason=reason, now=now)
            return None
        resumed = self.resume_with_token(
            pending_state_id=continuation.pending_route_state_id,
            resume_token=continuation.resume_token,
            envelope=envelope,
            now=now,
        )
        if resumed.pending_state_id != state.pending_state_id:
            raise PendingRouteStateUnavailable("pending state unavailable")
        if _is_clarification_response(packet, resumed.missing_requirements):
            return resumed
        self.close(resumed, reason="NEW_QUESTION_REPLACED_PENDING", now=now)
        return None

    def resume_with_token(
        self,
        *,
        pending_state_id: str,
        resume_token: str,
        envelope: QueryEnvelope,
        now: datetime,
    ) -> PendingRouteState:
        state = self._store.get_for_resume(
            pending_state_id=pending_state_id,
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
            now=now,
        )
        if not state.token_matches(resume_token):
            raise PendingRouteStateUnavailable("pending state unavailable")
        return state

    def advance(
        self,
        state: PendingRouteState,
        *,
        envelope: QueryEnvelope,
        now: datetime,
        route_plan_revision: int,
        missing_requirements: tuple[str, ...],
        resolved_slot_refs: tuple[str, ...],
        scope_intent: ScopeIntent,
        grant_ref: AuthorizedScopeGrantRef | None,
    ) -> IssuedPendingRouteState:
        if state.attempt >= state.max_attempts:
            raise PendingRouteStateUnavailable("clarification attempts exhausted")
        if route_plan_revision != state.route_plan_revision + 1:
            raise ValueError("successor route_plan_revision must increment by one")
        if (
            state.actor_id != envelope.actor_context.actor_id
            or state.conversation_session_id
            != envelope.conversation_context.conversation_session_id
        ):
            raise PendingRouteStateUnavailable("pending state unavailable")
        token = self._token_factory()
        successor_id = self._state_id_factory()
        if successor_id == state.pending_state_id:
            raise ValueError("successor pending_state_id must be unique")
        candidate = state.model_copy(
            update={
                "pending_state_id": successor_id,
                "previous_pending_state_id": state.pending_state_id,
                "current_request_id": envelope.request_context.request_id,
                "current_trace_id": envelope.request_context.trace_id,
                "route_plan_revision": route_plan_revision,
                "attempt": state.attempt + 1,
                "missing_requirements": tuple(sorted(set(missing_requirements))),
                "resolved_slot_refs": tuple(sorted(set(resolved_slot_refs))),
                "scope_intent": scope_intent,
                "authorized_scope_grant_ref": grant_ref,
                "resume_token_hash": hash_resume_token(token),
                "status": "open",
                "close_reason": None,
                "created_at": now,
            }
        )
        # model_copy(update=...) is intentionally followed by full validation:
        # Pydantic does not validate update values on its own, while a stored
        # revision must satisfy the same contract as a newly issued snapshot.
        updated = PendingRouteState.model_validate(candidate.model_dump(mode="json"))
        self._store.supersede(
            state,
            updated,
            expected_state_hash=state.state_hash,
        )
        return IssuedPendingRouteState(state=updated, resume_token=token)

    def close(
        self,
        state: PendingRouteState,
        *,
        reason: str,
        now: datetime | None = None,
    ) -> PendingRouteState:
        closed = PendingRouteState.model_validate(
            state.model_copy(update={"status": "closed", "close_reason": reason}).model_dump(
                mode="json"
            )
        )
        self._store.mark_terminal(
            state,
            status="closed",
            expected_state_hash=state.state_hash,
            closed_at=now or datetime.now(state.created_at.tzinfo),
        )
        return closed


def _is_clarification_response(
    packet: ContextPacket,
    missing_requirements: tuple[str, ...],
) -> bool:
    plan = packet.query_plan
    if plan.conversation_action == "continue_topic" or packet.mode == "clarification":
        return True
    query = packet.effective_query.strip()
    if not query:
        return False
    current = clarification_focus(missing_requirements).requirement
    if current in {"timezone", "time_scope", "time_range"} and _TIME_SIGNAL.search(query):
        return True
    if current == "comparison_basis" and _COMPARISON_SIGNAL.search(query):
        return True
    if current == "report_scope" and _REPORT_SCOPE_SIGNAL.search(query):
        return True
    if current in {"business_identifier", "order_identifier"}:
        slots = extract_slots(query)
        if slots.order_number or slots.express_no or slots.brand_number:
            return True
    # Entity answers are not accepted from arbitrary non-empty text.  They
    # must have been linked by the top-level context rewrite, which yields a
    # continuation action above, or be resolved by QR-08 on the new request.
    return False
