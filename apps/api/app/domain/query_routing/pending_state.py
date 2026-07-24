"""Actor/session-bound state for bounded RoutePlan clarification.

The persisted contract deliberately excludes raw queries, conversation turns,
credentials and executable inputs.  A bearer resume token is returned once to
the caller; only its SHA-256 digest is stored.
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import datetime
from typing import Literal, Protocol

from pydantic import Field, field_validator, model_validator

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.query_routing.route_plan import AuthorizedScopeGrantRef, ScopeIntent

PENDING_ROUTE_STATE_SCHEMA_VERSION = "pending-route-state.v1"


class PendingRouteResume(ContractModel):
    """One-time client credential for resuming a specific pending snapshot."""

    pending_route_state_id: ContractId
    resume_token: str = Field(min_length=24, max_length=512)


class PendingRouteState(ContractModel):
    """Immutable safe snapshot used to resume one clarification chain."""

    schema_version: Literal[PENDING_ROUTE_STATE_SCHEMA_VERSION] = PENDING_ROUTE_STATE_SCHEMA_VERSION
    pending_state_id: ContractId
    actor_id: ContractId
    conversation_session_id: ContractId
    original_request_id: ContractId
    original_trace_id: ContractId
    route_plan_id: ContractId
    route_plan_revision: int = Field(ge=1)
    previous_pending_state_id: ContractId | None = None
    current_request_id: ContractId | None = None
    current_trace_id: ContractId | None = None
    unresolved_goal_types: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=32)
    resolved_slot_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)
    missing_requirements: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=32)
    scope_intent: ScopeIntent
    authorized_scope_grant_ref: AuthorizedScopeGrantRef | None = None
    attempt: int = Field(ge=1)
    max_attempts: int = Field(ge=1, le=5)
    resume_token_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    status: Literal["open", "resumed", "closed", "expired"] = "open"
    close_reason: NonEmptyStr | None = None
    created_at: datetime
    expires_at: datetime

    @field_validator("created_at", "expires_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("pending-state timestamps must be timezone-aware")
        return value

    @field_validator(
        "unresolved_goal_types",
        "resolved_slot_refs",
        "missing_requirements",
    )
    @classmethod
    def _sets_are_sorted_and_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if tuple(sorted(set(value))) != value:
            raise ValueError("pending-state set fields must be sorted and unique")
        return value

    @model_validator(mode="after")
    def _validate_shape(self) -> "PendingRouteState":
        if self.original_request_id != self.original_trace_id:
            raise ValueError("original request_id must equal trace_id")
        has_current_request = self.current_request_id is not None
        has_current_trace = self.current_trace_id is not None
        if has_current_request != has_current_trace:
            raise ValueError("current request_id and trace_id must be provided together")
        if has_current_request and self.current_request_id != self.current_trace_id:
            raise ValueError("current request_id must equal trace_id")
        if self.expires_at <= self.created_at:
            raise ValueError("pending state must expire after creation")
        if self.attempt > self.max_attempts:
            raise ValueError("pending-state attempt exceeds max_attempts")
        if self.status in {"closed", "expired"} and not self.close_reason:
            raise ValueError("terminal pending state requires a close reason")
        if self.status in {"open", "resumed"} and self.close_reason is not None:
            raise ValueError("non-terminal pending state cannot have a close reason")
        return self

    @property
    def state_hash(self) -> str:
        return canonical_sha256(self)

    def token_matches(self, token: str) -> bool:
        return hmac.compare_digest(self.resume_token_hash, hash_resume_token(token))

    def is_expired(self, now: datetime) -> bool:
        return now >= self.expires_at

    @property
    def causality_trace_id(self) -> str:
        """Trace of this exact revision, with compatibility for pre-fix rows."""

        return self.current_trace_id or self.original_trace_id


class PendingRouteStateConflict(RuntimeError):
    """A concurrent writer changed an immutable pending-state revision."""


class PendingRouteStateUnavailable(LookupError):
    """State is absent, expired, terminal or outside the caller boundary."""


class PendingRouteStateStore(Protocol):
    def create(self, state: PendingRouteState) -> PendingRouteState: ...

    def find_open(
        self, *, actor_id: str, session_id: str, now: datetime
    ) -> PendingRouteState | None: ...

    def get_for_resume(
        self,
        *,
        pending_state_id: str,
        actor_id: str,
        session_id: str,
        now: datetime,
    ) -> PendingRouteState: ...

    def supersede(
        self,
        previous: PendingRouteState,
        successor: PendingRouteState,
        *,
        expected_state_hash: str,
    ) -> PendingRouteState: ...

    def mark_terminal(
        self,
        state: PendingRouteState,
        *,
        status: Literal["closed", "expired"],
        expected_state_hash: str,
        closed_at: datetime,
    ) -> None: ...


def hash_resume_token(token: str) -> str:
    normalized = str(token or "").strip()
    if len(normalized) < 24 or len(normalized) > 512:
        # Return a fixed digest shape so callers never learn whether a state
        # exists from token parsing differences.
        normalized = "invalid-resume-token"
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()
