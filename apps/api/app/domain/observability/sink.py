"""Observability sink protocol.

The default sink is deliberately inert. P4-A turns on the JSONL implementation
only when `FF_V2_OBSERVABILITY=true`.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.domain.observability.models import AuditRecord, QueryLogRecord


@runtime_checkable
class ObservabilitySink(Protocol):
    def record_query(self, record: QueryLogRecord) -> None: ...

    def record_audit(self, record: AuditRecord) -> None: ...


class NullSink:
    def record_query(self, record: QueryLogRecord) -> None:
        return None

    def record_audit(self, record: AuditRecord) -> None:
        return None
