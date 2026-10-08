"""P7-1 outbox drain worker (skeleton — Codex implements).

Single-process delivery loop: no message queue (iron law #6). Trigger points
(both, per the plan doc): once at container init to clear any backlog a crash
left behind, and a small best-effort synchronous drain after each enqueue.
Failures mark the row failed-and-retryable; they never raise into the request
path.
"""

from __future__ import annotations

import logging
from typing import Any

from app.domain.observability.models import AuditRecord
from app.domain.observability.sink import require_audit_sink

logger = logging.getLogger(__name__)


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
    delivered = 0
    for row in outbox.pending(limit=batch):
        row_id = int(row["id"])
        try:
            _deliver(row["kind"], row["payload"], sink)
        except Exception as exc:
            # Sink errors can include connection strings or raw payloads. Store
            # only the exception class; the durable row already identifies work.
            error_type = type(exc).__name__
            logger.warning(
                "Outbox delivery deferred; record retained row_id=%s kind=%s error_type=%s",
                row_id,
                row["kind"],
                error_type,
            )
            outbox.mark_failed(row_id, error_type)
            continue
        outbox.mark_delivered(row_id)
        delivered += 1
    return delivered


def _deliver(kind: str, payload: dict[str, Any], sink: Any) -> None:
    if kind in {"audit", "release_op"}:
        require_audit_sink(sink)
        sink.record_audit(AuditRecord.model_validate(payload))
        return
    if kind == "trace_export":
        raise KeyError("trace_export adapter is not wired until P11")
    raise KeyError(f"unknown outbox kind: {kind}")
