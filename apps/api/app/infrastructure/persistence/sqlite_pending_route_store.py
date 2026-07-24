"""SQLite persistence for safe, bounded PendingRouteState snapshots."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select, text, update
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
            _begin_immediate(session)
            existing = session.scalar(
                select(PendingRouteStateRow).where(
                    PendingRouteStateRow.actor_id == state.actor_id,
                    PendingRouteStateRow.conversation_session_id == state.conversation_session_id,
                    PendingRouteStateRow.status == "open",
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
            _begin_immediate(session)
            rows = session.scalars(
                select(PendingRouteStateRow)
                .where(
                    PendingRouteStateRow.actor_id == actor_id,
                    PendingRouteStateRow.conversation_session_id == session_id,
                    PendingRouteStateRow.status == "open",
                )
                .order_by(PendingRouteStateRow.created_at.desc())
            ).all()
            if len(rows) > 1:
                raise PendingRouteStateConflict("multiple open pending states detected")
            if not rows:
                return None
            row = rows[0]
            state = _state(row)
            if state.is_expired(now):
                _mark_row_terminal(row, status="expired", closed_at=now)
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
            _begin_immediate(session)
            row = session.scalar(
                select(PendingRouteStateRow).where(
                    PendingRouteStateRow.pending_state_id == pending_state_id,
                    PendingRouteStateRow.actor_id == actor_id,
                    PendingRouteStateRow.conversation_session_id == session_id,
                    PendingRouteStateRow.status == "open",
                )
            )
            if row is None:
                raise PendingRouteStateUnavailable("pending state unavailable")
            state = _state(row)
            if state.is_expired(now):
                _mark_row_terminal(row, status="expired", closed_at=now)
                session.commit()
                raise PendingRouteStateUnavailable("pending state unavailable")
            return state

    def supersede(
        self,
        previous: PendingRouteState,
        successor: PendingRouteState,
        *,
        expected_state_hash: str,
    ) -> PendingRouteState:
        with self._sessions() as session:
            _begin_immediate(session)
            result = session.execute(
                update(PendingRouteStateRow)
                .where(
                    PendingRouteStateRow.pending_state_id == previous.pending_state_id,
                    PendingRouteStateRow.state_hash == expected_state_hash,
                    PendingRouteStateRow.status == "open",
                )
                .values(
                    status="resumed",
                    closed_at=successor.created_at.isoformat(),
                )
            )
            if result.rowcount != 1:
                session.rollback()
                raise PendingRouteStateConflict("pending-state revision conflict")
            session.add(_row(successor))
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                raise PendingRouteStateConflict("pending-state supersede conflict") from exc
        return successor

    def mark_terminal(
        self,
        state: PendingRouteState,
        *,
        status: str,
        expected_state_hash: str,
        closed_at: datetime,
    ) -> None:
        if status not in {"closed", "expired"}:
            raise ValueError("invalid pending terminal status")
        with self._sessions() as session:
            _begin_immediate(session)
            result = session.execute(
                update(PendingRouteStateRow)
                .where(
                    PendingRouteStateRow.pending_state_id == state.pending_state_id,
                    PendingRouteStateRow.state_hash == expected_state_hash,
                    PendingRouteStateRow.status == "open",
                )
                .values(status=status, closed_at=closed_at.isoformat())
            )
            if result.rowcount != 1:
                session.rollback()
                raise PendingRouteStateConflict("pending-state terminal transition conflict")
            session.commit()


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
        "closed_at": None,
    }


def _begin_immediate(session) -> None:
    """Serialize the SQLite head check and write in one transaction."""

    session.execute(text("BEGIN IMMEDIATE"))


def _mark_row_terminal(
    row: PendingRouteStateRow,
    *,
    status: str,
    closed_at: datetime,
) -> None:
    row.status = status
    row.closed_at = closed_at.isoformat()


def _state(row: PendingRouteStateRow) -> PendingRouteState:
    state = PendingRouteState.model_validate(row.state_json)
    if state.state_hash != row.state_hash or state.resume_token_hash != row.resume_token_hash:
        raise PendingRouteStateUnavailable("pending state integrity check failed")
    return state
