"""Observability sink protocol.

The default sink is deliberately inert. P4-A turns on the JSONL implementation
only when `FF_V2_OBSERVABILITY=true`.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
import time

from app.domain.observability.models import AuditRecord, QueryLogRecord
from app.domain.observability.span import SpanRecord


@runtime_checkable
class ObservabilitySink(Protocol):
    def record_query(self, record: QueryLogRecord) -> None: ...

    def record_audit(self, record: AuditRecord) -> None: ...

    def record_span(self, record: SpanRecord) -> None: ...


class NullSink:
    def record_query(self, record: QueryLogRecord) -> None:
        return None

    def record_audit(self, record: AuditRecord) -> None:
        return None

    def record_span(self, record: SpanRecord) -> None:
        return None


# The observer is request-local, like the existing model/progress scopes. It
# travels with AnyIO/copy_context workers and is removed before yielding SSE.
_observation: ContextVar[tuple[ObservabilitySink, str, str | None] | None] = ContextVar(
    "request_observation", default=None
)


@contextmanager
def observation_scope(sink: ObservabilitySink, trace_id: str | None, release_id: str | None):
    token = _observation.set((sink, trace_id, release_id) if trace_id else None)
    try:
        yield
    finally:
        _observation.reset(token)


@contextmanager
def observe_stage(name: str, **attributes: str | int | bool):
    """Time actual work; callers supply aggregate metadata only, never text.

    Also usable as a decorator on synchronous stage functions. Nested spans
    overlap and must not be summed as request wall time.
    """
    binding = _observation.get()
    if binding is None:
        yield attributes
        return
    started_at, started = datetime.now(UTC), time.monotonic()
    status = "ok"
    try:
        yield attributes
    except BaseException:
        status = "error"
        raise
    finally:
        sink, trace_id, release_id = binding
        try:
            sink.record_span(
                SpanRecord(
                    trace_id=trace_id,
                    release_id=release_id,
                    name=name,
                    start_ts=started_at.isoformat(),
                    end_ts=datetime.now(UTC).isoformat(),
                    duration_ms=max(0, int((time.monotonic() - started) * 1000)),
                    status=status,
                    attributes=attributes,
                )
            )
        except Exception:
            # Optional observation cannot affect authorization or the result.
            pass


class AuditPersistenceError(RuntimeError):
    """Mandatory audit could not be retained; no business result may be released."""

    code = "audit_persistence_unavailable"

    def __init__(self) -> None:
        super().__init__(self.code)


def require_audit_sink(sink: ObservabilitySink) -> None:
    """Optional telemetry's no-op sink cannot acknowledge mandatory audit."""
    if getattr(sink.record_audit, "__func__", None) is NullSink.record_audit:
        raise AuditPersistenceError()
