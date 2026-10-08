"""Explicit audit capture for isolated service tests (never a runtime provider)."""

from app.domain.observability.models import AuditRecord
from app.domain.observability.sink import NullSink


class RecordingAuditSink(NullSink):
    def __init__(self) -> None:
        self.records: list[AuditRecord] = []

    def record_audit(self, record: AuditRecord) -> None:
        self.records.append(record.model_copy(deep=True))
