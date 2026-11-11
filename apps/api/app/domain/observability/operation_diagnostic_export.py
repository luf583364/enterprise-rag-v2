"""Explicit export projection: identifiers and measurements, never source payloads."""

from datetime import datetime
from typing import Literal

from pydantic import Field

from app.domain.query_routing.query_envelope import ContractModel
from app.domain.observability.operation_snapshot import (
    AvailabilityV1,
    OperationLayer,
    OperationSnapshotV1,
    OverallStatus,
    RuntimeVersionProjectionV1,
    SafeIdentifier,
    SafeMetricV1,
    SafeReasonCode,
    StageStatus,
)


class DiagnosticStageV1(ContractModel):
    layer: OperationLayer
    status: StageStatus
    duration_ms: int | None = Field(default=None, ge=0)
    reason_codes: tuple[SafeReasonCode, ...]
    metrics: tuple[SafeMetricV1, ...]


class OperationDiagnosticExportV1(ContractModel):
    schema_version: Literal["operation-diagnostic-export.v1"] = "operation-diagnostic-export.v1"
    request_id: SafeIdentifier
    trace_id: SafeIdentifier
    generated_at: datetime
    overall_status: OverallStatus
    runtime: RuntimeVersionProjectionV1
    stages: tuple[DiagnosticStageV1, ...] = Field(min_length=5, max_length=5)
    availability: tuple[AvailabilityV1, ...]

    @classmethod
    def from_snapshot(cls, snapshot: OperationSnapshotV1):
        return cls(
            request_id=snapshot.request_id,
            trace_id=snapshot.trace_id,
            generated_at=snapshot.generated_at,
            overall_status=snapshot.overall_status,
            runtime=RuntimeVersionProjectionV1.model_validate(
                snapshot.runtime.model_dump(
                    include={
                        "release_id",
                        "configuration_version",
                        "capability_registry_version",
                        "data_profile_version",
                        "source_binding_version",
                        "policy_snapshot_version",
                        "index_versions",
                    }
                )
            ),
            stages=tuple(
                DiagnosticStageV1(
                    layer=s.layer,
                    status=s.status,
                    duration_ms=s.duration_ms,
                    reason_codes=s.reason_codes,
                    metrics=tuple(
                        SafeMetricV1.model_validate(m.model_dump(include={"name", "value", "unit"}))
                        for m in s.metrics
                    ),
                )
                for s in snapshot.stages
            ),
            availability=tuple(
                AvailabilityV1.model_validate(
                    a.model_dump(
                        include={
                            "source_kind",
                            "status",
                            "reason_codes",
                        }
                    )
                )
                for a in snapshot.availability
            ),
        )
