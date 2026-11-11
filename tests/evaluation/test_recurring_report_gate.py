"""Focused recurring-report gate; targeted rollout approval remains Owner-pending."""

from __future__ import annotations

from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

from app.application.access.report_artifact_scope_authorizer import ReportArtifactScopeDenied
from app.application.reporting.report_schedule_coordinator import (
    ReportScheduleCoordinator,
    ScheduledReportGenerationResultV1,
)
from app.application.reporting.report_version_service import ReportVersionService
from app.domain.reporting.definition_v1 import StandardReportDefinitionV1
from app.domain.reporting.request_plan_v1 import ReportingPeriodRequestV1
from app.domain.reporting.schedule_v1 import (
    ReportRecipientRevisionV1,
    ReportScheduleConfirmationV1,
    ReportScheduleV1,
)
from app.domain.reporting.snapshot_v4 import ReportSnapshotV4
from app.tests.test_report_in_app_delivery import (
    NOW,
    RENDER,
    _actor,
    _fixture as delivery_fixture,
    _run as delivery_run,
)
from app.tests.test_report_schedule_coordinator import (
    _Clock as ScheduleClock,
    _Fixture as ScheduleHarness,
    _fixture as schedule_fixture,
    _schedule as schedule_record,
)


@pytest.mark.parametrize(
    "period",
    (
        ReportingPeriodRequestV1(
            period_type="day",
            period_start=date(2026, 9, 7),
            period_end=date(2026, 9, 7),
        ),
        ReportingPeriodRequestV1(
            period_type="week",
            period_start=date(2026, 8, 31),
            period_end=date(2026, 9, 6),
        ),
        ReportingPeriodRequestV1(
            period_type="month",
            period_start=date(2026, 8, 1),
            period_end=date(2026, 8, 31),
        ),
    ),
    ids=("completed-day", "completed-week", "completed-month"),
)
def test_completed_periods_use_injected_clock_and_same_coordinator(
    tmp_path: Path,
    period: ReportingPeriodRequestV1,
) -> None:
    fixture = schedule_fixture(tmp_path=tmp_path / period.period_type)
    fixture.readiness_statuses.append("ready")

    result = fixture.coordinator.advance(
        schedule_id="schedule-1", nominal_period=period
    )

    assert result.status == "generated"
    assert result.run is not None
    assert result.run.nominal_period == period
    assert result.run.period_mode == "completed"
    assert result.run.planned_at == fixture.clock.value
    assert fixture.routed_periods == [period]
    assert fixture.calls == [
        "authorize",
        "readiness",
        "routing",
        "five_layer",
        "delivery",
    ]


def test_not_ready_restart_duplicate_lease_then_ready(tmp_path: Path) -> None:
    fixture = schedule_fixture(tmp_path=tmp_path, max_attempts=3)
    period = _day(7)
    fixture.readiness_statuses.append("not_ready")
    waiting = fixture.coordinator.advance(
        schedule_id="schedule-1", nominal_period=period
    )
    assert waiting.status == "waiting_for_data" and waiting.run is not None

    fixture.store.claim_run_lease(
        run_id=waiting.run.run_id,
        expected_row_version=waiting.run.revision,
        worker_id="duplicate-worker",
        now=NOW + timedelta(seconds=60),
        lease_expires_at=NOW + timedelta(seconds=120),
    )
    fixture.clock.value = NOW + timedelta(seconds=60)
    restarted = ScheduleHarness(
        store=fixture.store,
        clock=fixture.clock,
        enabled=True,
        authorization_denial=None,
        runtime_failure=None,
    )
    restarted.readiness_statuses.append("ready")
    busy = restarted.coordinator.advance(
        schedule_id="schedule-1", nominal_period=period
    )
    assert busy.status == "lease_busy"

    fixture.clock.value = NOW + timedelta(seconds=121)
    recovered = restarted.coordinator.advance(
        schedule_id="schedule-1", nominal_period=period
    )
    assert recovered.status == "generated"
    assert recovered.run is not None and recovered.run.attempt == 2


def test_deadline_and_latest_only_backfill_are_durable(tmp_path: Path) -> None:
    deadline = schedule_fixture(tmp_path=tmp_path / "deadline", max_attempts=3)
    schedule = deadline.store.get_schedule("schedule-1")
    assert schedule is not None
    shorter_deadline = _revise_schedule(schedule, readiness_deadline_minutes=30)
    deadline.store.save_schedule(shorter_deadline, expected_previous_revision=1)
    deadline.readiness_statuses.append("not_ready")
    first = deadline.coordinator.advance(
        schedule_id="schedule-1", nominal_period=_day(7)
    )
    assert first.status == "waiting_for_data"
    deadline.clock.value = NOW + timedelta(minutes=30)
    delayed = deadline.coordinator.advance(
        schedule_id="schedule-1", nominal_period=_day(7)
    )
    assert delayed.status == "delayed"
    assert delayed.reason_code == "DATA_READINESS_DEADLINE_EXCEEDED"

    backfill = schedule_fixture(tmp_path=tmp_path / "backfill")
    backfill.clock.value = NOW + timedelta(days=2)
    backfill.readiness_statuses.append("ready")
    latest = backfill.coordinator.advance_latest(schedule_id="schedule-1")
    assert latest.status == "generated"
    assert backfill.routed_periods == [_day(9)]


@pytest.mark.parametrize("reason", ("OWNER_INACTIVE", "REPORT_SCOPE_DENIED"))
def test_owner_or_grant_loss_suspends_before_data_access(
    tmp_path: Path,
    reason: str,
) -> None:
    fixture = schedule_fixture(tmp_path=tmp_path / reason, authorization_denial=reason)

    result = fixture.coordinator.advance(
        schedule_id="schedule-1", nominal_period=_day(7)
    )

    assert result.status == "suspended"
    assert result.reason_code == reason
    assert fixture.calls == ["authorize"]
    assert fixture.store.get_schedule("schedule-1").status == "suspended"


def test_recipient_revision_template_retirement_and_flag_rollback(
    tmp_path: Path,
) -> None:
    fixture = schedule_fixture(tmp_path=tmp_path / "lifecycle")
    schedule = fixture.store.get_schedule("schedule-1")
    assert schedule is not None
    recipients = fixture.store.get_recipient_revision(
        schedule.recipient_revision_ref.artifact_id,
        schedule.recipient_revision_ref.revision,
    )
    assert recipients is not None
    revised_recipients = ReportRecipientRevisionV1.model_validate(
        {
            **recipients.model_dump(mode="json"),
            "revision": 2,
            "recipient_actor_ids": ("recipient-2",),
            "created_at": (NOW + timedelta(seconds=1)).isoformat(),
        }
    )
    fixture.store.save_recipient_revision(
        revised_recipients, expected_previous_revision=1
    )
    revised_schedule = _revise_schedule(
        schedule,
        recipient_revision_ref=revised_recipients.to_ref(),
        created_at=NOW + timedelta(seconds=1),
    )
    fixture.store.save_schedule(revised_schedule, expected_previous_revision=1)
    fixture.readiness_statuses.append("ready")
    generated = fixture.coordinator.advance(
        schedule_id="schedule-1", nominal_period=_day(7)
    )
    assert generated.status == "generated"
    assert generated.run is not None
    assert generated.run.recipient_revision_ref == revised_recipients.to_ref()

    recipient_delivery_path = tmp_path / "recipient-delivery"
    recipient_delivery_path.mkdir()
    recipient_delivery = delivery_fixture(
        recipient_delivery_path,
        recipients=("recipient-2",),
    )
    recipient_delivery.authorization.allowed.add("recipient-2")
    recipient_delivery.scope.allowed.add("recipient-2")
    delivery_batch = recipient_delivery.service.deliver_generated(
        run_id=recipient_delivery.run.run_id,
        delivered_at=NOW,
    )
    assert (
        recipient_delivery.control.list_latest_deliveries_for_recipient("recipient-1")
        == ()
    )
    assert [item.recipient_actor_id for item in delivery_batch.deliveries] == [
        "recipient-2"
    ]

    definition = fixture.store.get_definition(
        revised_schedule.definition_ref.artifact_id,
        revised_schedule.definition_ref.revision,
    )
    assert definition is not None
    retired = _retire_definition(definition)
    fixture.store.save_definition(retired, expected_previous_revision=1)
    confirmation = ReportScheduleConfirmationV1.model_validate(
        {
            **revised_schedule.activation_confirmation.model_dump(mode="json"),
            "confirmation_id": "confirmation-retired-template",
            "definition_ref": retired.to_ref().model_dump(mode="json"),
            "confirmed_at": (NOW + timedelta(seconds=2)).isoformat(),
        }
    )
    retired_schedule = _revise_schedule(
        revised_schedule,
        definition_ref=retired.to_ref(),
        activation_confirmation=confirmation,
        created_at=NOW + timedelta(seconds=2),
    )
    fixture.store.save_schedule(retired_schedule, expected_previous_revision=2)
    suspended = fixture.coordinator.advance(
        schedule_id="schedule-1", nominal_period=_day(8)
    )
    assert suspended.status == "suspended"
    assert suspended.reason_code == "SCHEDULE_GOVERNED_BINDING_INVALID"

    rollback = schedule_fixture(tmp_path=tmp_path / "rollback", enabled=False)
    disabled = rollback.coordinator.advance(
        schedule_id="schedule-1", nominal_period=_day(7)
    )
    assert disabled.status == "flag_disabled"
    assert rollback.calls == []
    assert rollback.store.list_latest_deliveries_for_recipient("recipient-1") == ()


def test_limited_snapshot_auto_delivers_but_core_failure_does_not(
    tmp_path: Path,
) -> None:
    delivery_path = tmp_path / "limited"
    delivery_path.mkdir()
    delivery = delivery_fixture(delivery_path, recipients=("recipient-1",))
    delivery.authorization.allowed.add("recipient-1")
    delivery.scope.allowed.add("recipient-1")
    delivery.control.save_schedule(
        schedule_record(
            definition=delivery.definition,
            recipients=delivery.recipient_revision,
            max_attempts=1,
        ),
        expected_previous_revision=0,
    )
    harness = ScheduleHarness(
        store=delivery.control,
        clock=ScheduleClock(),
        enabled=True,
        authorization_denial=None,
        runtime_failure=None,
    )

    def generated_snapshot(**_kwargs) -> ScheduledReportGenerationResultV1:
        harness.calls.append("five_layer")
        return ScheduledReportGenerationResultV1(
            report_snapshot_ref=delivery.snapshot.to_ref(),
            canonical_html_sha256=sha256(b"<html>canonical</html>").hexdigest(),
        )

    harness.generate_scheduled = generated_snapshot
    harness.readiness_statuses.append("ready")
    coordinator = ReportScheduleCoordinator(
        enabled=True,
        store=delivery.control,
        authorization=harness,
        routing=harness,
        readiness=harness,
        runtime=harness,
        delivery=delivery.service,
        status_notices=harness,
        worker_id="limited-delivery-worker",
        clock=harness.clock,
    )

    result = coordinator.advance(schedule_id="schedule-1", nominal_period=_day(7))

    assert result.status == "generated"
    deliveries = delivery.control.list_latest_deliveries_for_recipient("recipient-1")
    assert len(deliveries) == 1
    assert deliveries[0].status == "delivered"
    assert deliveries[0].snapshot_quality == "limited"
    assert deliveries[0].run_ref.artifact_id == result.run.run_id
    assert (
        delivery.service.list_notifications(actor=_actor("recipient-1"))
        .items[0]
        .body.status
        == "limited"
    )

    failed = schedule_fixture(
        tmp_path=tmp_path / "core-failure",
        runtime_failure="CORE_EVIDENCE_MISSING",
    )
    failed.readiness_statuses.append("ready")
    result = failed.coordinator.advance(
        schedule_id="schedule-1", nominal_period=_day(7)
    )
    assert result.status == "failed"
    assert result.reason_code == "CORE_EVIDENCE_MISSING"
    assert result.run is not None and result.run.report_snapshot_ref is None
    assert failed.store.list_latest_deliveries_for_recipient("recipient-1") == ()


def test_correction_notifies_current_original_recipient_and_open_reauthorizes(
    tmp_path: Path,
) -> None:
    fixture = delivery_fixture(tmp_path, recipients=("recipient-1", "recipient-2"))
    fixture.authorization.allowed.update({"recipient-1", "recipient-2"})
    fixture.scope.allowed.update({"recipient-1", "recipient-2"})
    fixture.service.deliver_generated(run_id=fixture.run.run_id, delivered_at=NOW)

    fixture.scope.allowed.remove("recipient-2")
    changed = fixture.snapshot.model_dump(
        mode="json",
        exclude={"schema_version", "content_hash", "revision", "supersedes"},
        round_trip=True,
    )
    changed["data_as_of"] = fixture.snapshot.data_as_of + timedelta(days=1)
    changed["request_ref"] = fixture.snapshot.request_ref.model_copy(
        update={
            "request_id": "request-correction-gate",
            "trace_id": "request-correction-gate",
            "agent_run_id": "agent-run-correction-gate",
            "query_envelope_hash": "c" * 64,
            "context_packet_id": "context-correction-gate",
        }
    )
    correction = (
        ReportVersionService(fixture.reports)
        .persist_generated(
            ReportSnapshotV4.freeze(**changed),
            canonical_html=b"<html>corrected</html>",
            render_identity=RENDER,
        )
        .snapshot
    )
    correction_run = delivery_run(
        snapshot=correction,
        definition=fixture.definition,
        recipients=fixture.recipient_revision,
        run_id="run-correction-gate",
        schedule_revision=2,
    )
    fixture.control.create_run(correction_run)

    batch = fixture.service.deliver_generated(
        run_id=correction_run.run_id,
        delivered_at=NOW,
    )
    assert [(item.recipient_actor_id, item.status) for item in batch.deliveries] == [
        ("recipient-1", "delivered"),
        ("recipient-2", "skipped"),
    ]
    notice = fixture.service.list_notifications(actor=_actor("recipient-1")).items[0]
    assert notice.body.status == "corrected_limited"
    fixture.service.open_notification(
        delivery_record_id=notice.delivery_record_id,
        actor=_actor("recipient-1"),
        opened_at=NOW + timedelta(minutes=1),
    )
    fixture.scope.allowed.clear()
    with pytest.raises(ReportArtifactScopeDenied):
        fixture.service.open_notification(
            delivery_record_id=notice.delivery_record_id,
            actor=_actor("recipient-1"),
            opened_at=NOW + timedelta(minutes=2),
        )


def _day(day: int) -> ReportingPeriodRequestV1:
    value = date(2026, 9, day)
    return ReportingPeriodRequestV1(
        period_type="day",
        period_start=value,
        period_end=value,
    )


def _revise_schedule(schedule: ReportScheduleV1, **updates: object) -> ReportScheduleV1:
    return ReportScheduleV1.model_validate(
        {
            **schedule.model_dump(mode="json"),
            "revision": schedule.revision + 1,
            "supersedes": schedule.to_ref().model_dump(mode="json"),
            **updates,
        }
    )


def _retire_definition(
    definition: StandardReportDefinitionV1,
) -> StandardReportDefinitionV1:
    return StandardReportDefinitionV1.model_validate(
        {
            **definition.model_dump(mode="json"),
            "revision": definition.revision + 1,
            "status": "retired",
            "retired_at": (NOW + timedelta(seconds=2)).isoformat(),
            "supersedes": definition.to_ref().model_dump(mode="json"),
        }
    )
