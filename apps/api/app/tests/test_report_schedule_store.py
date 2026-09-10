from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.reporting.definition_v1 import (
    REPORT_TEMPLATE_V1_SCHEMA_VERSION,
    StandardReportDefinitionRefV1,
    StandardReportDefinitionV1,
)
from app.domain.reporting.delivery_record_v1 import ReportDeliveryRecordV1
from app.domain.reporting.request_plan_v1 import (
    REPORT_PROFILE_V1_SCHEMA_VERSION,
    ReportingPeriodRequestV1,
)
from app.domain.reporting.schedule_v1 import (
    REPORT_RECIPIENT_REVISION_V1_SCHEMA_VERSION,
    REPORT_RUN_V1_SCHEMA_VERSION,
    ReportRecipientRevisionV1,
    ReportRecurrenceV1,
    ReportRunV1,
    ReportScheduleRefV1,
    ReportScheduleV1,
)
from app.domain.reporting.snapshot_v4 import (
    REPORT_SNAPSHOT_V4_SCHEMA_VERSION,
    EffectiveReportSettingsV4,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_report_schedule_store import (
    ConcurrentReportRevisionError,
    ReportRunLeaseUnavailable,
    SqliteReportScheduleStore,
)
from app.infrastructure.persistence.tables import ReportControlAuditEventRow, ReportRunRow

NOW = datetime(2026, 9, 8, 2, 0, tzinfo=UTC)


def test_store_round_trips_immutable_revisions_and_rejects_stale_writers(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    first = _definition()
    store.save_definition(first, expected_previous_revision=0)
    second = _definition(
        revision=2,
        supersedes=StandardReportDefinitionRefV1.model_validate(first.to_ref().model_dump()),
    )
    store.save_definition(second, expected_previous_revision=1)
    assert store.get_definition(first.definition_id, 1) == first
    assert store.get_definition(first.definition_id, 2) == second
    with pytest.raises(ConcurrentReportRevisionError):
        store.save_definition(second, expected_previous_revision=1)

    recipients = _recipients()
    store.save_recipient_revision(recipients, expected_previous_revision=0)
    schedule = _schedule(first.to_ref(), recipients.to_ref())
    store.save_schedule(schedule, expected_previous_revision=0)
    assert store.get_schedule(schedule.schedule_id) == schedule
    assert store.list_current_schedules(
        organization_id=schedule.organization_id,
        status="paused",
    ) == (schedule,)


def test_schedule_compare_and_swap_allows_only_one_competing_revision(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    recipients = _recipients()
    store.save_recipient_revision(recipients, expected_previous_revision=0)
    first = _schedule(_definition().to_ref(), recipients.to_ref())
    store.save_schedule(first, expected_previous_revision=0)
    next_schedule = first.model_copy(
        update={
            "revision": 2,
            "supersedes": first.to_ref(),
            "created_at": NOW + timedelta(seconds=1),
        }
    )

    def save() -> bool:
        try:
            store.save_schedule(next_schedule, expected_previous_revision=1)
        except ConcurrentReportRevisionError:
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = tuple(pool.map(lambda _index: save(), range(2)))

    assert sorted(results) == [False, True]
    assert store.get_schedule(first.schedule_id) == next_schedule


def test_nominal_run_and_worker_lease_are_deduplicated(tmp_path: Path) -> None:
    store = _store(tmp_path)
    run = _run()
    store.create_run(run)
    with pytest.raises(ConcurrentReportRevisionError):
        store.create_run(run.model_copy(update={"run_id": "another-run"}))

    store.claim_run_lease(
        run_id=run.run_id,
        expected_row_version=run.revision,
        worker_id="worker-1",
        now=NOW,
        lease_expires_at=NOW + timedelta(minutes=5),
    )
    with pytest.raises(ReportRunLeaseUnavailable):
        store.claim_run_lease(
            run_id=run.run_id,
            expected_row_version=run.revision,
            worker_id="worker-2",
            now=NOW + timedelta(minutes=1),
            lease_expires_at=NOW + timedelta(minutes=6),
        )
    store.claim_run_lease(
        run_id=run.run_id,
        expected_row_version=run.revision,
        worker_id="worker-2",
        now=NOW + timedelta(minutes=6),
        lease_expires_at=NOW + timedelta(minutes=7),
    )


def test_running_transition_keeps_worker_lease_until_terminal_state(tmp_path: Path) -> None:
    store = _store(tmp_path)
    run = _run()
    store.create_run(run)
    store.claim_run_lease(
        run_id=run.run_id,
        expected_row_version=run.revision,
        worker_id="worker-1",
        now=NOW,
        lease_expires_at=NOW + timedelta(minutes=5),
    )
    running = run.model_copy(update={"revision": 2, "status": "running", "started_at": NOW})
    store.replace_run(
        running,
        expected_row_version=run.revision,
        worker_id="worker-1",
        updated_at=NOW,
    )

    with pytest.raises(ReportRunLeaseUnavailable):
        store.claim_run_lease(
            run_id=run.run_id,
            expected_row_version=running.revision,
            worker_id="worker-2",
            now=NOW + timedelta(minutes=1),
            lease_expires_at=NOW + timedelta(minutes=6),
        )
    with pytest.raises(ConcurrentReportRevisionError):
        store.replace_run(
            running.model_copy(
                update={
                    "revision": 3,
                    "status": "failed",
                    "finished_at": NOW + timedelta(minutes=1),
                    "outcome_reason_code": "STALE_WORKER",
                }
            ),
            expected_row_version=running.revision,
            worker_id="worker-2",
            updated_at=NOW + timedelta(minutes=1),
        )

    failed = running.model_copy(
        update={
            "revision": 3,
            "status": "failed",
            "finished_at": NOW + timedelta(minutes=1),
            "outcome_reason_code": "EXPECTED_FAILURE",
        }
    )
    store.replace_run(
        failed,
        expected_row_version=running.revision,
        worker_id="worker-1",
        updated_at=NOW + timedelta(minutes=1),
    )
    with store._sessions() as session:
        row = session.get(ReportRunRow, run.run_id)
        assert row is not None
        assert row.lease_owner is None and row.lease_expires_at is None
    with pytest.raises(ReportRunLeaseUnavailable):
        store.claim_run_lease(
            run_id=run.run_id,
            expected_row_version=failed.revision,
            worker_id="worker-2",
            now=NOW + timedelta(minutes=1),
            lease_expires_at=NOW + timedelta(minutes=2),
        )


def test_delivery_dedup_and_audit_actions(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'schedule-audit-store.db'}")
    init_db(engine)
    sessions = make_session_factory(engine)
    store = SqliteReportScheduleStore(sessions)
    delivery = _delivery()
    store.save_delivery(delivery)
    assert store.get_delivery(delivery.delivery_record_id, 1) == delivery
    with pytest.raises(ConcurrentReportRevisionError):
        store.save_delivery(delivery)

    event_id = store.append_audit(
        organization_id="org-1",
        actor_id="owner-1",
        action="activate",
        resource_type="report_schedule",
        resource_id="schedule-1",
        resource_revision=1,
        reason_code="PREVIEW_CONFIRMED",
        occurred_at=NOW,
        request_id="request-1",
        trace_id="trace-1",
        outcome="succeeded",
    )
    assert event_id.startswith("report-audit:")
    with sessions() as session:
        event = session.scalar(
            select(ReportControlAuditEventRow).where(
                ReportControlAuditEventRow.audit_event_id == event_id
            )
        )
        assert event is not None
        assert (event.request_id, event.trace_id, event.outcome) == (
            "request-1",
            "trace-1",
            "succeeded",
        )
    with pytest.raises(ValueError, match="unsupported"):
        store.append_audit(
            organization_id="org-1",
            actor_id="owner-1",
            action="arbitrary",
            resource_type="report_schedule",
            resource_id="schedule-1",
            resource_revision=1,
            reason_code="NO",
            occurred_at=NOW,
        )


def _store(tmp_path: Path) -> SqliteReportScheduleStore:
    engine = make_engine(f"sqlite:///{tmp_path / 'schedule-store.db'}")
    init_db(engine)
    return SqliteReportScheduleStore(make_session_factory(engine))


def _ref(artifact_id: str, schema: str, revision: int = 1) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=artifact_id,
        artifact_schema_version=schema,
        revision=revision,
        artifact_hash="a" * 64,
    )


def _definition(**updates: object) -> StandardReportDefinitionV1:
    values: dict[str, object] = {
        "definition_id": "definition-1",
        "organization_id": "org-1",
        "display_name": "销售日报",
        "report_family_id": "sales_standard_v1",
        "report_profile_ref": _ref("profile-1", REPORT_PROFILE_V1_SCHEMA_VERSION),
        "template_ref": _ref("template-1", REPORT_TEMPLATE_V1_SCHEMA_VERSION),
        "status": "published",
        "locale": "zh-CN",
        "timezone": "Asia/Shanghai",
        "currency": "CNY",
        "created_by_actor_id": "owner-1",
        "created_at": NOW,
        "published_at": NOW,
    }
    values.update(updates)
    return StandardReportDefinitionV1(**values)


def _recipients() -> ReportRecipientRevisionV1:
    return ReportRecipientRevisionV1(
        recipient_revision_id="recipients-1",
        organization_id="org-1",
        recipient_actor_ids=("recipient-1",),
        created_by_actor_id="owner-1",
        created_at=NOW,
    )


def _schedule(
    definition_ref: StandardReportDefinitionRefV1,
    recipient_ref: VersionedArtifactRefV1,
) -> ReportScheduleV1:
    return ReportScheduleV1(
        schedule_id="schedule-1",
        organization_id="org-1",
        owner_actor_id="owner-1",
        definition_ref=definition_ref,
        template_ref=_ref("template-1", REPORT_TEMPLATE_V1_SCHEMA_VERSION),
        recipient_revision_ref=recipient_ref,
        timezone="Asia/Shanghai",
        recurrence=ReportRecurrenceV1(frequency="daily", local_time=time(hour=8)),
        readiness_deadline_minutes=120,
        status="paused",
        created_at=NOW,
    )


def _run() -> ReportRunV1:
    return ReportRunV1(
        run_id="run-1",
        schedule_ref=ReportScheduleRefV1(
            artifact_id="schedule-1",
            revision=1,
            artifact_hash="b" * 64,
        ),
        definition_ref=StandardReportDefinitionRefV1(
            artifact_id="definition-1",
            revision=1,
            artifact_hash="c" * 64,
        ),
        recipient_revision_ref=_ref("recipients-1", REPORT_RECIPIENT_REVISION_V1_SCHEMA_VERSION),
        organization_id="org-1",
        owner_actor_id="owner-1",
        nominal_period=ReportingPeriodRequestV1(
            period_type="day",
            period_start=date(2026, 9, 7),
            period_end=date(2026, 9, 7),
        ),
        effective_settings=EffectiveReportSettingsV4(
            locale="zh-CN", timezone="Asia/Shanghai", currency="CNY"
        ),
        readiness_deadline_at=NOW + timedelta(hours=2),
        status="planned",
        planned_at=NOW,
    )


def _delivery() -> ReportDeliveryRecordV1:
    return ReportDeliveryRecordV1(
        delivery_record_id="delivery-1",
        run_ref=_ref("run-1", REPORT_RUN_V1_SCHEMA_VERSION),
        report_snapshot_ref=_ref("report-1", REPORT_SNAPSHOT_V4_SCHEMA_VERSION),
        snapshot_quality="complete",
        recipient_revision_ref=_ref("recipients-1", REPORT_RECIPIENT_REVISION_V1_SCHEMA_VERSION),
        recipient_actor_id="recipient-1",
        status="queued",
        queued_at=NOW,
    )
