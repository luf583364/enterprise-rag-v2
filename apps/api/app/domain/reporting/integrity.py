"""Safe integrity outcomes for immutable report snapshot reads."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal


REPORT_SNAPSHOT_VALIDATOR_VERSION = "report-snapshot-integrity.v1"
ReportSnapshotIntegrityReason = Literal[
    "LEGACY_SCHEMA_MISCLASSIFIED",
    "CANONICALIZATION_VERSION_DRIFT",
    "SERIALIZATION_MISMATCH",
    "IMMUTABLE_FIELD_MUTATED",
    "PAYLOAD_CORRUPTED",
    "REQUEST_ASSOCIATION_BROKEN",
    "REQUEST_ASSOCIATION_CORRUPTED",
    "UNKNOWN_INTEGRITY_FAILURE",
]


@dataclass(frozen=True, slots=True)
class ReportSnapshotMetadata:
    """Payload-free fields used for existence, ownership and list filtering."""

    report_id: str
    report_type: str
    created_at: str
    created_by: str
    schema_version: str | None
    revision: int | None = None
    is_latest: bool = True
    is_archived: bool = False


class ReportSnapshotIntegrityError(ValueError):
    """Typed, non-sensitive failure raised after an authorized snapshot read."""

    def __init__(
        self,
        *,
        report_snapshot_id: str,
        reason_code: ReportSnapshotIntegrityReason,
        schema_version: str | None,
        validator_version: str = REPORT_SNAPSHOT_VALIDATOR_VERSION,
    ) -> None:
        super().__init__("report snapshot integrity validation failed")
        self.report_snapshot_id = report_snapshot_id
        self.reason_code = reason_code
        self.schema_version = schema_version
        self.validator_version = validator_version


@dataclass(frozen=True, slots=True)
class ReportSnapshotReadResult:
    metadata: ReportSnapshotMetadata
    snapshot: Any | None = None
    failure: ReportSnapshotIntegrityError | None = None

    def __post_init__(self) -> None:
        if (self.snapshot is None) == (self.failure is None):
            raise ValueError("report snapshot result requires exactly one outcome")


__all__ = [
    "REPORT_SNAPSHOT_VALIDATOR_VERSION",
    "ReportSnapshotIntegrityError",
    "ReportSnapshotIntegrityReason",
    "ReportSnapshotMetadata",
    "ReportSnapshotReadResult",
]
