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

from app.infrastructure.persistence.db import SessionFactory


class SqliteOutboxStore:
    def __init__(self, session_factory: SessionFactory) -> None:
        self._sessions = session_factory

    def enqueue(self, kind: str, payload: dict[str, Any]) -> int:
        """Insert an OutboxRow (created_at=now ISO, attempts=0) and COMMIT
        before returning. Returns the row id. kind ∈ {audit, release_op,
        trace_export} — new kinds require a dispatch entry in
        application/outbox_worker.py (loud KeyError there, not silent drop)."""
        raise NotImplementedError("P7-1 Codex")

    def pending(self, *, limit: int = 100) -> list[dict[str, Any]]:
        """Undelivered rows oldest-first: [{id, kind, payload, attempts}]."""
        raise NotImplementedError("P7-1 Codex")

    def mark_delivered(self, row_id: int) -> None:
        """Set delivered_at=now ISO."""
        raise NotImplementedError("P7-1 Codex")

    def mark_failed(self, row_id: int, error: str) -> None:
        """attempts += 1, last_error=error; row stays pending (retried on the
        next drain — no max-attempts dead-lettering in the solo phase, a stuck
        row is a signal to fix, not to discard)."""
        raise NotImplementedError("P7-1 Codex")
