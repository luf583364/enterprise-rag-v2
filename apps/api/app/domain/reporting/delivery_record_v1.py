"""Immutable in-app report delivery record."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.reporting.schedule_v1 import (
    REPORT_RECIPIENT_REVISION_V1_SCHEMA_VERSION,
    REPORT_RUN_V1_SCHEMA_VERSION,
)
from app.domain.reporting.snapshot_v4 import REPORT_SNAPSHOT_V4_SCHEMA_VERSION, ReportQualityV4

REPORT_DELIVERY_RECORD_V1_SCHEMA_VERSION = "report-delivery-record.v1"
ReportDeliveryStatusV1 = Literal["queued", "delivered", "failed", "skipped"]


class ReportDeliveryRecordV1(ContractModel):
    """One recipient/channel/revision effect; generated remains a run state."""

    schema_version: Literal[REPORT_DELIVERY_RECORD_V1_SCHEMA_VERSION] = (
        REPORT_DELIVERY_RECORD_V1_SCHEMA_VERSION
    )
    delivery_record_id: ContractId
    revision: int = Field(default=1, ge=1)
    run_ref: VersionedArtifactRefV1
    report_snapshot_ref: VersionedArtifactRefV1
    snapshot_quality: ReportQualityV4
    recipient_revision_ref: VersionedArtifactRefV1
    recipient_actor_id: ContractId
    channel: Literal["in_app"] = "in_app"
    status: ReportDeliveryStatusV1
    queued_at: datetime
    delivered_at: datetime | None = None
    opened_at: datetime | None = None
    outcome_reason_code: NonEmptyStr | None = None

    @field_validator("queued_at", "delivered_at", "opened_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("delivery timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _delivery_state_is_closed(self) -> "ReportDeliveryRecordV1":
        if self.run_ref.artifact_schema_version != REPORT_RUN_V1_SCHEMA_VERSION:
            raise ValueError("delivery requires a report run ref")
        if self.report_snapshot_ref.artifact_schema_version != REPORT_SNAPSHOT_V4_SCHEMA_VERSION:
            raise ValueError("delivery requires a V4 report snapshot")
        if (
            self.recipient_revision_ref.artifact_schema_version
            != REPORT_RECIPIENT_REVISION_V1_SCHEMA_VERSION
        ):
            raise ValueError("delivery requires the effective recipient revision")
        if self.status == "queued":
            if (
                self.delivered_at is not None
                or self.opened_at is not None
                or self.outcome_reason_code
            ):
                raise ValueError("queued delivery cannot carry an outcome")
        elif self.status == "delivered":
            if self.delivered_at is None or self.outcome_reason_code:
                raise ValueError("delivered state requires delivered_at without failure")
            if self.delivered_at < self.queued_at:
                raise ValueError("delivery cannot precede queue time")
            if self.opened_at is not None and self.opened_at < self.delivered_at:
                raise ValueError("open time cannot precede delivery")
        elif (
            self.delivered_at is not None
            or self.opened_at is not None
            or self.outcome_reason_code is None
        ):
            raise ValueError("failed/skipped delivery requires only an outcome reason")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.delivery_record_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=canonical_sha256(self),
        )


__all__ = [
    "REPORT_DELIVERY_RECORD_V1_SCHEMA_VERSION",
    "ReportDeliveryRecordV1",
    "ReportDeliveryStatusV1",
]
