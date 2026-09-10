from datetime import UTC, date, datetime, time, timedelta

import pytest
from pydantic import ValidationError

from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.reporting.definition_v1 import (
    REPORT_TEMPLATE_V1_SCHEMA_VERSION,
    StandardReportDefinitionRefV1,
)
from app.domain.reporting.request_plan_v1 import ReportingPeriodRequestV1
from app.domain.reporting.schedule_v1 import (
    REPORT_RECIPIENT_REVISION_V1_SCHEMA_VERSION,
    ReportRecurrenceV1,
    ReportRunV1,
    ReportScheduleConfirmationV1,
    ReportScheduleV1,
    latest_due_completed_period,
)
from app.domain.reporting.snapshot_v4 import (
    REPORT_SNAPSHOT_V4_SCHEMA_VERSION,
    EffectiveReportSettingsV4,
)

NOW = datetime(2026, 9, 8, 2, 0, tzinfo=UTC)


def _ref(artifact_id: str, schema: str, revision: int = 1) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=artifact_id,
        artifact_schema_version=schema,
        revision=revision,
        artifact_hash="b" * 64,
    )


def _definition_ref() -> StandardReportDefinitionRefV1:
    return StandardReportDefinitionRefV1(
        artifact_id="definition:sales",
        revision=3,
        artifact_hash="c" * 64,
    )


def _template_ref() -> VersionedArtifactRefV1:
    return _ref("template:sales", REPORT_TEMPLATE_V1_SCHEMA_VERSION, 4)


def _recipient_ref() -> VersionedArtifactRefV1:
    return _ref("recipients:sales", REPORT_RECIPIENT_REVISION_V1_SCHEMA_VERSION, 2)


def _confirmation() -> ReportScheduleConfirmationV1:
    return ReportScheduleConfirmationV1(
        confirmation_id="confirmation-1",
        definition_ref=_definition_ref(),
        template_ref=_template_ref(),
        preview_report_snapshot_ref=_ref("report:preview", REPORT_SNAPSHOT_V4_SCHEMA_VERSION),
        confirmed_by_actor_id="owner-1",
        confirmed_at=NOW,
    )


def _schedule(**updates: object) -> ReportScheduleV1:
    values = {
        "schedule_id": "schedule:sales-daily",
        "organization_id": "org-1",
        "owner_actor_id": "owner-1",
        "definition_ref": _definition_ref(),
        "template_ref": _template_ref(),
        "recipient_revision_ref": _recipient_ref(),
        "timezone": "Asia/Shanghai",
        "recurrence": ReportRecurrenceV1(frequency="daily", local_time=time(hour=8)),
        "readiness_deadline_minutes": 120,
        "status": "active",
        "activation_confirmation": _confirmation(),
        "created_at": NOW,
    }
    values.update(updates)
    return ReportScheduleV1(**values)


def test_recurrence_is_typed_instead_of_raw_cron() -> None:
    assert ReportRecurrenceV1(frequency="weekly", local_time=time(hour=9), weekday=0).weekday == 0
    assert (
        ReportRecurrenceV1(
            frequency="monthly", local_time=time(hour=9), day_of_month=1
        ).day_of_month
        == 1
    )

    with pytest.raises(ValidationError):
        ReportRecurrenceV1.model_validate(
            {"frequency": "daily", "local_time": "08:00:00", "cron": "0 8 * * *"}
        )
    with pytest.raises(ValidationError, match="weekly recurrence"):
        ReportRecurrenceV1(frequency="weekly", local_time=time(hour=9))


@pytest.mark.parametrize(
    ("recurrence", "now", "expected"),
    (
        (
            ReportRecurrenceV1(frequency="daily", local_time=time(hour=8)),
            datetime(2026, 9, 8, 0, tzinfo=UTC),
            ReportingPeriodRequestV1(
                period_type="day",
                period_start=date(2026, 9, 7),
                period_end=date(2026, 9, 7),
            ),
        ),
        (
            ReportRecurrenceV1(frequency="weekly", local_time=time(hour=8), weekday=0),
            datetime(2026, 9, 7, 0, tzinfo=UTC),
            ReportingPeriodRequestV1(
                period_type="week",
                period_start=date(2026, 8, 31),
                period_end=date(2026, 9, 6),
            ),
        ),
        (
            ReportRecurrenceV1(frequency="monthly", local_time=time(hour=8), day_of_month=1),
            datetime(2026, 9, 1, 0, tzinfo=UTC),
            ReportingPeriodRequestV1(
                period_type="month",
                period_start=date(2026, 8, 1),
                period_end=date(2026, 8, 31),
            ),
        ),
    ),
)
def test_latest_due_period_is_server_resolved_from_typed_recurrence(
    recurrence: ReportRecurrenceV1,
    now: datetime,
    expected: ReportingPeriodRequestV1,
) -> None:
    assert (
        latest_due_completed_period(
            recurrence=recurrence,
            timezone="Asia/Shanghai",
            now=now,
            effective_after=now - timedelta(seconds=1),
        )
        == expected
    )


def test_due_period_must_follow_activation_and_recurrence_time() -> None:
    recurrence = ReportRecurrenceV1(frequency="daily", local_time=time(hour=8))
    due_at = datetime(2026, 9, 8, 0, tzinfo=UTC)

    assert (
        latest_due_completed_period(
            recurrence=recurrence,
            timezone="Asia/Shanghai",
            now=due_at - timedelta(seconds=1),
            effective_after=due_at - timedelta(hours=1),
        )
        is None
    )
    assert (
        latest_due_completed_period(
            recurrence=recurrence,
            timezone="Asia/Shanghai",
            now=due_at,
            effective_after=due_at,
        )
        is None
    )


def test_active_schedule_requires_preview_confirmation_for_exact_versions() -> None:
    schedule = _schedule()

    assert schedule.backfill_policy == "latest_only"
    assert schedule.activation_confirmation.definition_ref == schedule.definition_ref

    with pytest.raises(ValidationError, match="preview confirmation"):
        _schedule(activation_confirmation=None)
    mismatched = _confirmation().model_copy(
        update={"template_ref": _ref("template:new", REPORT_TEMPLATE_V1_SCHEMA_VERSION, 5)}
    )
    with pytest.raises(ValidationError, match="preview confirmation"):
        _schedule(activation_confirmation=mismatched)


def test_run_freezes_owner_recipients_settings_and_generated_snapshot() -> None:
    schedule = _schedule()
    run = ReportRunV1(
        run_id="run:2026-09-07",
        schedule_ref=schedule.to_ref(),
        definition_ref=schedule.definition_ref,
        recipient_revision_ref=schedule.recipient_revision_ref,
        organization_id=schedule.organization_id,
        owner_actor_id=schedule.owner_actor_id,
        nominal_period=ReportingPeriodRequestV1(
            period_type="day",
            period_start=date(2026, 9, 7),
            period_end=date(2026, 9, 7),
        ),
        effective_settings=EffectiveReportSettingsV4(
            locale="zh-CN", timezone="Asia/Shanghai", currency="CNY"
        ),
        readiness_deadline_at=NOW + timedelta(hours=2),
        status="generated",
        attempt=1,
        planned_at=NOW,
        started_at=NOW + timedelta(minutes=1),
        finished_at=NOW + timedelta(minutes=2),
        report_snapshot_ref=_ref("report:daily", REPORT_SNAPSHOT_V4_SCHEMA_VERSION),
    )

    assert run.recipient_revision_ref.revision == 2
    assert run.status == "generated"
    with pytest.raises(ValidationError, match="V4 report snapshot"):
        ReportRunV1.model_validate(run.model_dump(exclude={"report_snapshot_ref"}))
