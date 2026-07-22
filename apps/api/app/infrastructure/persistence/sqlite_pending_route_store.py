"""SQLite persistence for safe, bounded PendingRouteState snapshots."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.domain.query_routing.pending_state import (
    PendingRouteState,
    PendingRouteStateConflict,
    PendingRouteStateUnavailable,
)
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import PendingRouteStateRow


class SqlitePendingRouteStore:
    def __init__(self, sessions: SessionFactory) -> None:
        self._sessions = sessions

    def create(self, state: PendingRouteState) -> PendingRouteState:
        with self._sessions() as session:
            existing = session.scalar(
                select(PendingRouteStateRow).where(
                    PendingRouteStateRow.actor_id == state.actor_id,
                    PendingRouteStateRow.conversation_session_id == state.conversation_session_id,
                    PendingRouteStateRow.status.in_(("open", "resumed")),
                )
            )
            if existing is not None:
                raise PendingRouteStateConflict("an open pending state already exists")
            session.add(_row(state))
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                raise PendingRouteStateConflict("pending-state create conflict") from exc
        return state

    def find_open(
        self,
        *,
        actor_id: str,
        session_id: str,
        now: datetime,
    ) -> PendingRouteState | None:
        with self._sessions() as session:
            row = session.scalar(
                select(PendingRouteStateRow)
                .where(
                    PendingRouteStateRow.actor_id == actor_id,
                    PendingRouteStateRow.conversation_session_id == session_id,
                    PendingRouteStateRow.status.in_(("open", "resumed")),
                )
                .order_by(PendingRouteStateRow.created_at.desc())
            )
            if row is None:
                return None
            state = _state(row)
            if state.is_expired(now):
                expired = state.model_copy(
                    update={"status": "expired", "close_reason": "PENDING_STATE_EXPIRED"}
                )
                _replace_row(session, row, expired)
                session.commit()
                return None
            return state

    def get_for_resume(
        self,
        *,
        pending_state_id: str,
        actor_id: str,
        session_id: str,
        now: datetime,
    ) -> PendingRouteState:
        with self._sessions() as session:
            row = session.scalar(
                select(PendingRouteStateRow).where(
                    PendingRouteStateRow.pending_state_id == pending_state_id,
                    PendingRouteStateRow.actor_id == actor_id,
                    PendingRouteStateRow.conversation_session_id == session_id,
                    PendingRouteStateRow.status.in_(("open", "resumed")),
                )
            )
            if row is None:
                raise PendingRouteStateUnavailable("pending state unavailable")
            state = _state(row)
            if state.is_expired(now):
                expired = state.model_copy(
                    update={"status": "expired", "close_reason": "PENDING_STATE_EXPIRED"}
                )
                _replace_row(session, row, expired)
                session.commit()
                raise PendingRouteStateUnavailable("pending state unavailable")
            return state

    def replace(
        self,
        state: PendingRouteState,
        *,
        expected_state_hash: str,
    ) -> PendingRouteState:
        with self._sessions() as session:
            result = session.execute(
                update(PendingRouteStateRow)
                .where(
                    PendingRouteStateRow.pending_state_id == state.pending_state_id,
                    PendingRouteStateRow.state_hash == expected_state_hash,
                )
                .values(**_values(state))
            )
            if result.rowcount != 1:
                session.rollback()
                raise PendingRouteStateConflict("pending-state revision conflict")
            session.commit()
        return state


def _row(state: PendingRouteState) -> PendingRouteStateRow:
    return PendingRouteStateRow(
        pending_state_id=state.pending_state_id,
        **_values(state),
    )


def _values(state: PendingRouteState) -> dict:
    return {
        "actor_id": state.actor_id,
        "conversation_session_id": state.conversation_session_id,
        "route_plan_id": state.route_plan_id,
        "route_plan_revision": state.route_plan_revision,
        "attempt": state.attempt,
        "max_attempts": state.max_attempts,
        "status": state.status,
        "state_hash": state.state_hash,
        "resume_token_hash": state.resume_token_hash,
        "state_json": state.model_dump(mode="json"),
        "created_at": state.created_at.isoformat(),
        "expires_at": state.expires_at.isoformat(),
        "closed_at": (
            datetime.now(state.created_at.tzinfo).isoformat()
            if state.status in {"closed", "expired"}
            else None
        ),
    }


def _replace_row(session, row: PendingRouteStateRow, state: PendingRouteState) -> None:
    for key, value in _values(state).items():
        setattr(row, key, value)


def _state(row: PendingRouteStateRow) -> PendingRouteState:
    state = PendingRouteState.model_validate(row.state_json)
    if state.state_hash != row.state_hash or state.resume_token_hash != row.resume_token_hash:
        raise PendingRouteStateUnavailable("pending state integrity check failed")
    return state
