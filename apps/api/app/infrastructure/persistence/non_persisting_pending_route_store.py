"""QR-10 PendingRouteState provider for side-effect-free Shadow planning."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from app.domain.query_routing.pending_state import (
    PendingRouteState,
    PendingRouteStateUnavailable,
)


class NonPersistingPendingRouteStore:
    """Accept one-request snapshots without retaining a resumable state.

    Shadow needs a contract-valid clarification projection, but it must not
    create, resume, close, or expire authoritative QR-09 state.  The issued
    token therefore has no stored digest and cannot be used on another request.
    """

    def create(self, state: PendingRouteState) -> PendingRouteState:
        return state

    def find_open(
        self, *, actor_id: str, session_id: str, now: datetime
    ) -> PendingRouteState | None:
        del actor_id, session_id, now
        return None

    def get_for_resume(
        self,
        *,
        pending_state_id: str,
        actor_id: str,
        session_id: str,
        now: datetime,
    ) -> PendingRouteState:
        del pending_state_id, actor_id, session_id, now
        raise PendingRouteStateUnavailable("shadow pending state is not resumable")

    def rotate_resume_token(self, *args, **kwargs):
        raise PendingRouteStateUnavailable("shadow pending state is not resumable")

    def supersede(
        self,
        previous: PendingRouteState,
        successor: PendingRouteState,
        *,
        expected_state_hash: str,
    ) -> PendingRouteState:
        del previous, successor, expected_state_hash
        raise PendingRouteStateUnavailable("shadow pending state is not resumable")

    def mark_terminal(
        self,
        state: PendingRouteState,
        *,
        status: Literal["closed", "expired"],
        expected_state_hash: str,
        closed_at: datetime,
    ) -> None:
        del state, status, expected_state_hash, closed_at
        raise PendingRouteStateUnavailable("shadow pending state has no lifecycle")
