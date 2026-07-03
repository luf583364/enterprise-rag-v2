"""P7-1 outbox drain worker (skeleton — Codex implements).

Single-process delivery loop: no message queue (iron law #6). Trigger points
(both, per the plan doc): once at container init to clear any backlog a crash
left behind, and a small best-effort synchronous drain after each enqueue.
Failures mark the row failed-and-retryable; they never raise into the request
path.
"""

from __future__ import annotations

from typing import Any


def drain(outbox: Any, sink: Any, *, batch: int = 100) -> int:
    """Deliver up to `batch` pending rows. Dispatch by kind:
    - "audit": sink.record_audit(AuditRecord.model_validate(payload))
    - "release_op": sink.record_audit(...) — release transitions are audit
      records with query_type="release_op" (P10-3 enqueues them)
    - "trace_export": adapter emit (P11-3 wires the adapter; until then this
      kind raises KeyError — loud, matching the enqueue-side contract)
    Unknown kind → KeyError (never silently drop a must-not-lose row).
    Per-row try/except: delivery failure → mark_failed, continue with the
    rest. Returns the number of rows successfully delivered."""
    raise NotImplementedError("P7-1 Codex")
