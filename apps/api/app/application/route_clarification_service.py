"""Bounded clarification lifecycle for immutable RoutePlan revisions."""

from __future__ import annotations

import re
import secrets
from collections.abc import Callable
from datetime import datetime, timedelta

from pydantic import BaseModel, ConfigDict

from app.domain.agent_run.models import ContextPacket
from app.domain.db.slots import extract_slots
from app.domain.query_routing.pending_state import (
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
        max_attempts: int = 2,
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
        now: datetime,
    ) -> PendingRouteState | None:
        state = self._store.find_open(
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
            now=now,
        )
        if state is None:
            return None
        if _is_clarification_response(packet, state.missing_requirements):
            return state
        self.close(state, reason="NEW_QUESTION_REPLACED_PENDING")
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
        route_plan_revision: int,
        missing_requirements: tuple[str, ...],
        resolved_slot_refs: tuple[str, ...],
        scope_intent: ScopeIntent,
        grant_ref: AuthorizedScopeGrantRef | None,
    ) -> IssuedPendingRouteState:
        if state.attempt >= state.max_attempts:
            raise PendingRouteStateUnavailable("clarification attempts exhausted")
        token = self._token_factory()
        updated = state.model_copy(
            update={
                "route_plan_revision": route_plan_revision,
                "attempt": state.attempt + 1,
                "missing_requirements": tuple(sorted(set(missing_requirements))),
                "resolved_slot_refs": tuple(sorted(set(resolved_slot_refs))),
                "scope_intent": scope_intent,
                "authorized_scope_grant_ref": grant_ref,
                "resume_token_hash": hash_resume_token(token),
                "status": "open",
            }
        )
        self._store.replace(updated, expected_state_hash=state.state_hash)
        return IssuedPendingRouteState(state=updated, resume_token=token)

    def close(self, state: PendingRouteState, *, reason: str) -> PendingRouteState:
        closed = state.model_copy(update={"status": "closed", "close_reason": reason})
        self._store.replace(closed, expected_state_hash=state.state_hash)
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
    missing = set(missing_requirements)
    if any(item in missing for item in ("time_scope", "time_range")) and _TIME_SIGNAL.search(query):
        return True
    if "comparison_basis" in missing and _COMPARISON_SIGNAL.search(query):
        return True
    if "business_identifier" in missing:
        slots = extract_slots(query)
        if slots.order_number or slots.express_no or slots.brand_number:
            return True
    # Entity answers are not accepted from arbitrary non-empty text.  They
    # must have been linked by the top-level context rewrite, which yields a
    # continuation action above, or be resolved by QR-08 on the new request.
    return False
