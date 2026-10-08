"""Observability sink protocol.

The default sink is deliberately inert. P4-A turns on the JSONL implementation
only when `FF_V2_OBSERVABILITY=true`.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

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


class AuditPersistenceError(RuntimeError):
    """Mandatory audit could not be retained; no business result may be released."""

    code = "audit_persistence_unavailable"

    def __init__(self) -> None:
        super().__init__(self.code)


def require_audit_sink(sink: ObservabilitySink) -> None:
    """Optional telemetry's no-op sink cannot acknowledge mandatory audit."""
    if getattr(sink.record_audit, "__func__", None) is NullSink.record_audit:
        raise AuditPersistenceError()
