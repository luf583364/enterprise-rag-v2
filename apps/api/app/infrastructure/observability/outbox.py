"""P7-1 outbox store (skeleton — Codex implements, signatures frozen).

Durable write-before-return for the must-not-lose record class (iron law #9:
db audit / policy deny / release ops / admin ops / external export ONLY).
`enqueue` must commit before it returns — that is the entire reliability
guarantee; delivery to the sink is the drain worker's job and may fail/retry
without losing anything. Undelivered rows are never pruned (retention only
touches delivered ones).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select

from app.domain.observability.models import utc_now_iso
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import OutboxRow

_ALLOWED_KINDS = {"audit", "release_op", "trace_export"}


class SqliteOutboxStore:
    def __init__(self, session_factory: SessionFactory) -> None:
        self._sessions = session_factory

    def enqueue(self, kind: str, payload: dict[str, Any]) -> int:
        """Insert an OutboxRow (created_at=now ISO, attempts=0) and COMMIT
        before returning. Returns the row id. kind ∈ {audit, release_op,
        trace_export} — new kinds require a dispatch entry in
        application/observability/outbox_worker.py (loud KeyError there, not silent drop)."""
        if kind not in _ALLOWED_KINDS:
            raise KeyError(f"unknown outbox kind: {kind}")
        with self._sessions() as session:
            row = OutboxRow(
                kind=kind,
                payload_json=dict(payload),
                created_at=utc_now_iso(),
                attempts=0,
            )
            session.add(row)
            session.commit()
            return int(row.id)

    def latest_pending_id(self) -> int:
        with self._sessions() as session:
            return (
                session.scalar(
                    select(func.max(OutboxRow.id)).where(OutboxRow.delivered_at.is_(None))
                )
                or 0
            )

    def pending(
        self, *, limit: int = 100, after_id: int = 0, least_attempted_first: bool = False
    ) -> list[dict[str, Any]]:
        """Return undelivered rows by ID, or by fewest attempts then ID."""
        order = (OutboxRow.attempts, OutboxRow.id) if least_attempted_first else (OutboxRow.id,)
        with self._sessions() as session:
            rows = session.scalars(
                select(OutboxRow)
                .where(OutboxRow.delivered_at.is_(None), OutboxRow.id > after_id)
                .order_by(*order)
                .limit(limit)
            ).all()
            return [
                {
                    "id": row.id,
                    "kind": row.kind,
                    "payload": row.payload_json,
                    "attempts": row.attempts,
                    "last_error": row.last_error,
                }
                for row in rows
            ]

    def mark_delivered(self, row_id: int) -> None:
        """Set delivered_at=now ISO."""
        with self._sessions() as session:
            row = session.get(OutboxRow, row_id)
            if row is None:
                raise KeyError(f"unknown outbox row: {row_id}")
            row.delivered_at = utc_now_iso()
            session.commit()

    def mark_failed(self, row_id: int, error: str) -> None:
        """attempts += 1, last_error=error; row stays pending (retried on the
        next drain — no max-attempts dead-lettering in the solo phase, a stuck
        row is a signal to fix, not to discard)."""
        with self._sessions() as session:
            row = session.get(OutboxRow, row_id)
            if row is None:
                raise KeyError(f"unknown outbox row: {row_id}")
            row.attempts += 1
            row.last_error = str(error)[:4000]
            session.commit()
