from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.reporting.delivery_record_v1 import ReportDeliveryRecordV1
from app.domain.reporting.schedule_v1 import (
    REPORT_RECIPIENT_REVISION_V1_SCHEMA_VERSION,
    REPORT_RUN_V1_SCHEMA_VERSION,
)
from app.domain.reporting.snapshot_v4 import REPORT_SNAPSHOT_V4_SCHEMA_VERSION

NOW = datetime(2026, 9, 8, 2, 0, tzinfo=UTC)


def _ref(artifact_id: str, schema: str, revision: int = 1) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=artifact_id,
        artifact_schema_version=schema,
        revision=revision,
        artifact_hash="d" * 64,
    )


def _record(status: str, **updates: object) -> ReportDeliveryRecordV1:
    values = {
        "delivery_record_id": "delivery:1",
        "run_ref": _ref("run:1", REPORT_RUN_V1_SCHEMA_VERSION),
        "report_snapshot_ref": _ref("report:1", REPORT_SNAPSHOT_V4_SCHEMA_VERSION),
        "snapshot_quality": "limited",
        "recipient_revision_ref": _ref("recipients:1", REPORT_RECIPIENT_REVISION_V1_SCHEMA_VERSION),
        "recipient_actor_id": "recipient-1",
        "status": status,
        "queued_at": NOW,
    }
    values.update(updates)
    return ReportDeliveryRecordV1(**values)


def test_generated_quality_delivery_and_open_are_separate_facts() -> None:
    delivered = _record(
        "delivered",
        delivered_at=NOW + timedelta(seconds=1),
        opened_at=NOW + timedelta(minutes=2),
    )

    assert delivered.snapshot_quality == "limited"
    assert delivered.status == "delivered"
    assert delivered.opened_at is not None
    assert "read_acknowledged" not in ReportDeliveryRecordV1.model_fields


@pytest.mark.parametrize("status", ["failed", "skipped"])
def test_failed_or_skipped_delivery_has_reason_and_no_open(status: str) -> None:
    record = _record(status, outcome_reason_code="RECIPIENT_NOT_AUTHORIZED")

    assert record.status == status
    with pytest.raises(ValidationError, match="outcome reason"):
        _record(status)


def test_queued_delivery_cannot_claim_success_or_open() -> None:
    with pytest.raises(ValidationError, match="cannot carry an outcome"):
        _record("queued", opened_at=NOW + timedelta(minutes=1))
