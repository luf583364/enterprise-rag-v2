"""Contract tests for the payload-free operations snapshot."""

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.domain.observability.operation_snapshot import (
    OPERATION_SNAPSHOT_SCHEMA_VERSION,
    OPERATION_STAGE_LAYERS,
    AuditSummaryV1,
    AvailabilityV1,
    OperationSnapshotV1,
    OperationStageV1,
    RuntimeVersionProjectionV1,
    SafeArtifactRefV1,
    SafeMetricV1,
)

NOW = datetime(2026, 8, 10, 9, 30, tzinfo=timezone.utc)


def _stage(layer: str, **updates: object) -> OperationStageV1:
    values: dict[str, object] = {
        "layer": layer,
        "status": "not_recorded",
        "authority": "none",
        "source_kinds": (),
        "artifact_refs": (),
        "metrics": (),
        "reason_codes": ("SOURCE_NOT_RECORDED",),
    }
    values.update(updates)
    return OperationStageV1.model_validate(values)


def _snapshot(*, stages: tuple[OperationStageV1, ...] | None = None) -> OperationSnapshotV1:
    return OperationSnapshotV1(
        request_id="req-operations-1",
        trace_id="req-operations-1",
        generated_at=NOW,
        overall_status="partial",
        runtime=RuntimeVersionProjectionV1(
            release_id="release-2026-08-10",
            configuration_version="config-v7",
            index_versions=("documents-v12",),
        ),
        stages=stages or tuple(_stage(layer) for layer in OPERATION_STAGE_LAYERS),
        availability=(
            AvailabilityV1(
                source_kind="query_log",
                status="available",
                reason_codes=("QUERY_LOG_AVAILABLE",),
            ),
        ),
        audit_summary=AuditSummaryV1(
            record_count=3,
            allowed_count=2,
            denied_count=1,
            failed_count=0,
            reason_codes=("AUDIT_SUMMARY_READY",),
        ),
    )


def test_snapshot_has_fixed_five_layer_order_and_is_frozen() -> None:
    snapshot = _snapshot()

    assert snapshot.schema_version == OPERATION_SNAPSHOT_SCHEMA_VERSION
    assert tuple(stage.layer for stage in snapshot.stages) == OPERATION_STAGE_LAYERS

    with pytest.raises(ValidationError):
        snapshot.overall_status = "failed"  # type: ignore[misc]


def test_snapshot_rejects_reordered_or_missing_stages_and_mismatched_trace() -> None:
    valid = _snapshot()

    with pytest.raises(ValidationError, match="fixed five-layer order"):
        _snapshot(stages=tuple(reversed(valid.stages)))

    with pytest.raises(ValidationError, match="at least 5 items"):
        _snapshot(stages=valid.stages[:-1])

    with pytest.raises(ValidationError, match="request_id must equal trace_id"):
        valid.model_copy(update={"trace_id": "another-trace"}).model_validate(
            {
                **valid.model_dump(),
                "trace_id": "another-trace",
            }
        )


def test_stage_authority_and_status_are_closed() -> None:
    artifact = SafeArtifactRefV1(
        artifact_type="route_plan",
        artifact_id="route-plan-1",
        artifact_hash="a" * 64,
        revision=1,
    )

    with pytest.raises(ValidationError, match="authority=none"):
        _stage("query_routing", artifact_refs=(artifact,))

    with pytest.raises(ValidationError, match="shadow_only"):
        _stage(
            "analysis",
            status="shadow_only",
            authority="primary",
            source_kinds=("analysis_shadow",),
        )

    with pytest.raises(ValidationError, match="cannot report duration or metrics"):
        _stage("execution", duration_ms=8)

    with pytest.raises(ValidationError, match="cannot report duration or metrics"):
        _stage(
            "evidence",
            metrics=(SafeMetricV1(name="evidence.item_count", value=1, unit="count"),),
        )


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({"name": "execution.sql", "value": 1, "unit": "count"}, "Input should be"),
        ({"name": "execution.node_count", "value": -1, "unit": "count"}, "greater than"),
        (
            {"name": "evidence.covered_requirement_count", "value": 1.1, "unit": "fraction"},
            "fraction",
        ),
    ],
)
def test_metric_values_are_allowlisted_and_bounded(
    payload: dict[str, object], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        SafeMetricV1.model_validate(payload)


def test_reason_hash_and_audit_counts_are_validated() -> None:
    with pytest.raises(ValidationError):
        _stage("delivery", reason_codes=("unsafe reason",))

    with pytest.raises(ValidationError):
        SafeArtifactRefV1(
            artifact_type="answer_view",
            artifact_id="answer-view-1",
            artifact_hash="A" * 64,
        )

    with pytest.raises(ValidationError, match="must be unique"):
        AvailabilityV1(
            source_kind="audit",
            status="available",
            reason_codes=("AUDIT_READY", "AUDIT_READY"),
        )

    with pytest.raises(ValidationError, match="cannot exceed record_count"):
        AuditSummaryV1(
            record_count=1,
            allowed_count=1,
            denied_count=1,
            failed_count=0,
        )


def test_contract_forbids_unknown_and_sensitive_payload_fields() -> None:
    snapshot = _snapshot()
    unsafe = {
        **snapshot.model_dump(),
        "metadata": {"sql": "select * from customer"},
    }

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        OperationSnapshotV1.model_validate(unsafe)

    forbidden = {
        "query",
        "answer",
        "preview_text",
        "sql",
        "prompt",
        "credential",
        "raw_row",
        "connection",
        "metadata",
    }
    contract_models = (
        RuntimeVersionProjectionV1,
        SafeArtifactRefV1,
        SafeMetricV1,
        OperationStageV1,
        AvailabilityV1,
        AuditSummaryV1,
        OperationSnapshotV1,
    )

    for model in contract_models:
        assert forbidden.isdisjoint(model.model_fields)
