from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from app.application.access.effective_capability_service import AuthorizationContext
from app.application.access.report_artifact_scope_authorizer import ReportArtifactScopeAuthorizer
from app.application.delivery.report_in_app_delivery import ReportInAppDeliveryService
from app.application.reporting.report_version_service import (
    ReportRenderIdentityV4,
    ReportVersionService,
)
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.identity.models import UserStatus
from app.domain.reporting.definition_v1 import (
    REPORT_TEMPLATE_V1_SCHEMA_VERSION,
    StandardReportDefinitionV1,
)
from app.domain.reporting.request_plan_v1 import ReportingPeriodRequestV1
from app.domain.reporting.schedule_v1 import (
    ReportRecipientRevisionV1,
    ReportRunV1,
    ReportScheduleRefV1,
)
from app.domain.reporting.snapshot_v4 import EffectiveReportSettingsV4, ReportSnapshotV4
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_report_schedule_store import SqliteReportScheduleStore
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore
from app.infrastructure.persistence.tables import (
    ReportControlAuditEventRow,
    ReportSnapshotV4Row,
)
from app.tests.test_report_snapshot_v4_projection import _v4

NOW = datetime(2026, 9, 8, 2, 0, tzinfo=UTC)
RENDER = ReportRenderIdentityV4(
    template_id="sales-analysis-v1",
    template_version="1",
    renderer_version="renderer-v1",
)


class _AuthorizationResolver:
    def __init__(self, allowed: set[str]) -> None:
        self.allowed = allowed
        self.failures: set[str] = set()

    def resolve_current(self, actor_id: str) -> AuthorizationContext | None:
        if actor_id in self.failures:
            raise RuntimeError("private recipient provider failure")
        if actor_id not in self.allowed:
            return None
        return _actor(actor_id)


class _Scope:
    def __init__(self, allowed: set[str]) -> None:
        self.allowed = allowed

    def is_currently_authorized(self, *, actor, snapshot, action) -> bool:
        assert isinstance(snapshot, ReportSnapshotV4)
        assert action.startswith("report.")
        return actor.actor_id in self.allowed


def test_delivery_is_per_recipient_minimal_and_open_reauthorizes(tmp_path: Path) -> None:
    fixture = _fixture(tmp_path, recipients=("recipient-1", "recipient-2"))
    fixture.authorization.allowed.update({"recipient-1", "recipient-2"})
    fixture.scope.allowed.add("recipient-1")

    batch = fixture.service.deliver_generated(run_id=fixture.run.run_id, delivered_at=NOW)

    assert [item.status for item in batch.deliveries] == ["delivered", "skipped"]
    assert batch.deliveries[0].snapshot_quality == fixture.snapshot.quality
    assert batch.deliveries[1].outcome_reason_code == "recipient_access_denied"
    listed = fixture.service.list_notifications(actor=_actor("recipient-1"))
    assert listed.unread_count == 1
    body = listed.items[0].body.model_dump()
    assert set(body) == {
        "report_name",
        "period",
        "data_as_of",
        "status",
        "material_limitations",
        "secure_link",
    }
    assert body["report_name"] == "销售经营月报"
    assert body["period"] == fixture.snapshot.reporting_period.period_label
    assert body["status"] == "limited"
    assert body["material_limitations"]
    assert body["secure_link"].startswith("/api/report-notifications/")

    opened = fixture.service.open_notification(
        delivery_record_id=listed.items[0].delivery_record_id,
        actor=_actor("recipient-1"),
        opened_at=NOW + timedelta(minutes=1),
    )
    assert opened.notification.opened_at == NOW + timedelta(minutes=1)
    assert opened.secure_report_path == body["secure_link"]
    with fixture.sessions() as session:
        audits = session.query(ReportControlAuditEventRow).filter_by(
            resource_type="report_delivery"
        )
        by_action = {item.action: item for item in audits.all()}
    assert {
        action: (event.request_id, event.trace_id, event.outcome)
        for action, event in by_action.items()
    } == {
        "delivery_queued": (
            fixture.snapshot.request_ref.request_id,
            fixture.snapshot.request_ref.trace_id,
            "submitted",
        ),
        "delivery_delivered": (
            fixture.snapshot.request_ref.request_id,
            fixture.snapshot.request_ref.trace_id,
            "succeeded",
        ),
        "delivery_skipped": (
            fixture.snapshot.request_ref.request_id,
            fixture.snapshot.request_ref.trace_id,
            "skipped",
        ),
        "delivery_opened": (
            fixture.snapshot.request_ref.request_id,
            fixture.snapshot.request_ref.trace_id,
            "succeeded",
        ),
    }

    fixture.scope.allowed.clear()
    try:
        fixture.service.open_notification(
            delivery_record_id=listed.items[0].delivery_record_id,
            actor=_actor("recipient-1"),
            opened_at=NOW + timedelta(minutes=2),
        )
    except PermissionError:
        pass
    else:
        raise AssertionError("open must fail after current report scope is revoked")


def test_logistics_generated_run_delivers_and_secure_open_reauthorizes(
    tmp_path: Path,
) -> None:
    fixture = _fixture(
        tmp_path,
        recipients=("recipient-1",),
        report_family="logistics_standard_v1",
    )
    fixture.authorization.allowed.add("recipient-1")
    fixture.scope.allowed.add("recipient-1")

    batch = fixture.service.deliver_generated(
        run_id=fixture.run.run_id,
        delivered_at=NOW,
    )
    listed = fixture.service.list_notifications(actor=_actor("recipient-1"))
    opened, content = fixture.service.open_notification_content(
        delivery_record_id=listed.items[0].delivery_record_id,
        actor=_actor("recipient-1"),
        opened_at=NOW + timedelta(minutes=1),
    )

    assert fixture.snapshot.report_family == "logistics_standard_v1"
    assert [item.status for item in batch.deliveries] == ["delivered"]
    assert listed.items[0].body.report_name == "物流经营报告"
    assert opened.report_snapshot_id == fixture.snapshot.report_snapshot_id
    assert content == b"<html>canonical</html>"

    fixture.scope.allowed.clear()
    with pytest.raises(PermissionError):
        fixture.service.open_notification_content(
            delivery_record_id=listed.items[0].delivery_record_id,
            actor=_actor("recipient-1"),
            opened_at=NOW + timedelta(minutes=2),
        )


def test_correction_uses_original_recipients_and_deduplicates_revision(
    tmp_path: Path,
) -> None:
    fixture = _fixture(tmp_path, recipients=("recipient-1", "recipient-2"))
    fixture.authorization.allowed.update({"recipient-1", "recipient-2"})
    fixture.scope.allowed.update({"recipient-1", "recipient-2"})
    first = fixture.service.deliver_generated(run_id=fixture.run.run_id, delivered_at=NOW)
    assert {item.status for item in first.deliveries} == {"delivered"}

    fixture.scope.allowed.remove("recipient-2")
    changed = fixture.snapshot.model_dump(
        mode="json",
        exclude={"schema_version", "content_hash", "revision", "supersedes"},
        round_trip=True,
    )
    changed["data_as_of"] = fixture.snapshot.data_as_of + timedelta(days=1)
    changed["request_ref"] = fixture.snapshot.request_ref.model_copy(
        update={
            "request_id": "request-correction",
            "trace_id": "request-correction",
            "agent_run_id": "agent-run-correction",
            "query_envelope_hash": "c" * 64,
            "context_packet_id": "context-correction",
        }
    )
    correction = fixture.versions.persist_generated(
        ReportSnapshotV4.freeze(**changed),
        canonical_html=b"<html>corrected</html>",
        render_identity=RENDER,
    ).snapshot
    assert correction.revision == 2 and correction.supersedes == fixture.snapshot.to_ref()
    run = _run(
        snapshot=correction,
        definition=fixture.definition,
        recipients=fixture.recipient_revision,
        run_id="run-correction",
        schedule_revision=2,
    )
    fixture.control.create_run(run)

    corrected = fixture.service.deliver_generated(run_id=run.run_id, delivered_at=NOW)
    retried = fixture.service.deliver_generated(run_id=run.run_id, delivered_at=NOW)

    duplicate_run = _run(
        snapshot=correction,
        definition=fixture.definition,
        recipients=fixture.recipient_revision,
        run_id="run-correction-retry",
        schedule_revision=3,
    )
    fixture.control.create_run(duplicate_run)
    duplicate_worker = fixture.service.deliver_generated(
        run_id=duplicate_run.run_id,
        delivered_at=NOW,
    )

    assert [(item.recipient_actor_id, item.status) for item in corrected.deliveries] == [
        ("recipient-1", "delivered"),
        ("recipient-2", "skipped"),
    ]
    assert retried.deliveries == corrected.deliveries
    assert duplicate_worker.deliveries == corrected.deliveries
    notice = fixture.service.list_notifications(actor=_actor("recipient-1")).items[0]
    assert notice.body.status == "corrected_limited"
    assert (
        len(
            fixture.control.list_latest_deliveries_for_snapshot(
                report_snapshot_id=correction.report_snapshot_id,
                report_snapshot_revision=correction.revision,
            )
        )
        == 2
    )


def test_delivery_requires_exact_durable_canonical_html(tmp_path: Path) -> None:
    fixture = _fixture(tmp_path, recipients=("recipient-1",))
    fixture.authorization.allowed.add("recipient-1")
    fixture.scope.allowed.add("recipient-1")
    with fixture.sessions.begin() as session:
        row = session.get(
            ReportSnapshotV4Row,
            (fixture.snapshot.report_snapshot_id, fixture.snapshot.revision),
        )
        assert row is not None
        row.canonical_html = b""

    with pytest.raises(ValueError):
        fixture.service.deliver_generated(run_id=fixture.run.run_id, delivered_at=NOW)
    assert fixture.control.list_latest_deliveries_for_recipient("recipient-1") == ()


def test_one_recipient_infrastructure_failure_is_recorded_and_does_not_stop_batch(
    tmp_path: Path,
) -> None:
    fixture = _fixture(tmp_path, recipients=("recipient-1", "recipient-2"))
    fixture.authorization.failures.add("recipient-1")
    fixture.authorization.allowed.add("recipient-2")
    fixture.scope.allowed.add("recipient-2")

    batch = fixture.service.deliver_generated(run_id=fixture.run.run_id, delivered_at=NOW)

    assert [(item.recipient_actor_id, item.status) for item in batch.deliveries] == [
        ("recipient-1", "failed"),
        ("recipient-2", "delivered"),
    ]
    assert batch.deliveries[0].outcome_reason_code == "delivery_effect_failed"


class _Fixture:
    def __init__(
        self,
        tmp_path: Path,
        recipients: tuple[str, ...],
        report_family: str,
    ) -> None:
        engine = make_engine(f"sqlite:///{(tmp_path / 'delivery.db').as_posix()}")
        init_db(engine)
        sessions = make_session_factory(engine)
        self.sessions = sessions
        self.reports = SqliteReportStore(sessions)
        self.control = SqliteReportScheduleStore(sessions)
        self.versions = ReportVersionService(self.reports)
        candidate, *_ = _v4()
        render = RENDER
        if report_family == "logistics_standard_v1":
            payload = candidate.model_dump(
                mode="json",
                exclude={"schema_version", "content_hash", "revision", "supersedes"},
                round_trip=True,
            )
            payload.update(
                {
                    "report_snapshot_id": "report:logistics:2022-06",
                    "report_family": report_family,
                    "report_profile_ref": VersionedArtifactRefV1(
                        artifact_id="profile:logistics-standard",
                        artifact_schema_version="report-profile.v1",
                        revision=1,
                        artifact_hash="c" * 64,
                    ),
                }
            )
            candidate = ReportSnapshotV4.freeze(**payload)
            render = ReportRenderIdentityV4(
                template_id="logistics_operations_v1",
                template_version="1.0.0",
                renderer_version="renderer-v1",
            )
        self.snapshot = self.versions.persist_generated(
            candidate,
            canonical_html=b"<html>canonical</html>",
            render_identity=render,
        ).snapshot
        self.definition = _definition(self.snapshot, render=render)
        self.control.save_definition(self.definition, expected_previous_revision=0)
        self.recipient_revision = _recipients(recipients)
        self.control.save_recipient_revision(
            self.recipient_revision,
            expected_previous_revision=0,
        )
        self.run = _run(
            snapshot=self.snapshot,
            definition=self.definition,
            recipients=self.recipient_revision,
        )
        self.control.create_run(self.run)
        self.authorization = _AuthorizationResolver(set())
        self.scope = _Scope(set())
        self.service = ReportInAppDeliveryService(
            control_store=self.control,
            report_store=self.reports,
            authorization_resolver=self.authorization,
            scope_authorizer=ReportArtifactScopeAuthorizer(self.scope),
        )


def _fixture(
    tmp_path: Path,
    *,
    recipients: tuple[str, ...],
    report_family: str = "sales_standard_v1",
) -> _Fixture:
    return _Fixture(tmp_path, recipients, report_family)


def _actor(
    actor_id: str,
    *,
    capabilities: frozenset[str] = frozenset({"report.read"}),
) -> AuthorizationContext:
    return AuthorizationContext(
        actor_id=actor_id,
        actor_username=actor_id,
        user_status=UserStatus.ACTIVE,
        role_keys=("analyst",),
        capability_keys=capabilities,
        authorization_revision=1,
    )


def _definition(
    snapshot: ReportSnapshotV4,
    *,
    render: ReportRenderIdentityV4 = RENDER,
) -> StandardReportDefinitionV1:
    return StandardReportDefinitionV1(
        definition_id="definition-1",
        organization_id="org-1",
        display_name=(
            "物流经营报告" if snapshot.report_family == "logistics_standard_v1" else "销售经营月报"
        ),
        report_family_id=snapshot.report_family,
        report_profile_ref=snapshot.report_profile_ref,
        template_ref=VersionedArtifactRefV1(
            artifact_id=render.template_id,
            artifact_schema_version=REPORT_TEMPLATE_V1_SCHEMA_VERSION,
            revision=1,
            artifact_hash="b" * 64,
        ),
        status="published",
        locale="zh-CN",
        timezone="Asia/Shanghai",
        currency="CNY",
        created_by_actor_id=snapshot.creator_provenance.actor_ref,
        created_at=NOW,
        published_at=NOW,
    )


def _recipients(actor_ids: tuple[str, ...]) -> ReportRecipientRevisionV1:
    return ReportRecipientRevisionV1(
        recipient_revision_id="recipients-1",
        organization_id="org-1",
        recipient_actor_ids=actor_ids,
        created_by_actor_id="owner",
        created_at=NOW,
    )


def _run(
    *,
    snapshot: ReportSnapshotV4,
    definition: StandardReportDefinitionV1,
    recipients: ReportRecipientRevisionV1,
    run_id: str = "run-1",
    schedule_revision: int = 1,
) -> ReportRunV1:
    return ReportRunV1(
        run_id=run_id,
        schedule_ref=ReportScheduleRefV1(
            artifact_id="schedule-1",
            revision=schedule_revision,
            artifact_hash="c" * 64,
        ),
        definition_ref=definition.to_ref(),
        recipient_revision_ref=recipients.to_ref(),
        organization_id="org-1",
        owner_actor_id=snapshot.creator_provenance.actor_ref,
        nominal_period=ReportingPeriodRequestV1(
            period_type="month",
            period_start=date(2022, 6, 1),
            period_end=date(2022, 6, 30),
        ),
        effective_settings=EffectiveReportSettingsV4(
            locale="zh-CN",
            timezone="Asia/Shanghai",
            currency="CNY",
        ),
        readiness_deadline_at=NOW + timedelta(hours=1),
        status="generated",
        attempt=1,
        planned_at=NOW - timedelta(minutes=2),
        started_at=NOW - timedelta(minutes=1),
        finished_at=NOW,
        report_snapshot_ref=snapshot.to_ref(),
    )
