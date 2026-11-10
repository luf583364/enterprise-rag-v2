from datetime import UTC, datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.report_schedules import (
    get_report_schedule_service,
    require_report_schedule_manage,
    router,
)
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.access.report_artifact_scope_authorizer import (
    ReportArtifactScopeAuthorizer,
)
from app.application.reporting.report_schedule_management import ReportScheduleManagementService
from app.application.reporting.report_schedule_coordinator import ReportScheduleAdvanceResult
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.identity.models import UserStatus
from app.domain.reporting.definition_v1 import (
    REPORT_TEMPLATE_V1_SCHEMA_VERSION,
    StandardReportDefinitionV1,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_report_schedule_store import (
    SqliteReportScheduleStore,
)
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore
from app.infrastructure.persistence.tables import ReportControlAuditEventRow
from app.tests.test_report_snapshot_v4_projection import _v4

NOW = datetime(2026, 9, 8, 8, tzinfo=UTC)


class _ServerDueCoordinator:
    def __init__(self) -> None:
        self.schedule_ids: list[str] = []

    def advance_latest(self, *, schedule_id: str) -> ReportScheduleAdvanceResult:
        self.schedule_ids.append(schedule_id)
        return ReportScheduleAdvanceResult(
            status="inactive",
            reason_code="NO_DUE_NOMINAL_PERIOD",
        )


class _Scope:
    def is_currently_authorized(self, *, actor, snapshot, action: str) -> bool:
        return actor.actor_id == snapshot.creator_provenance.actor_ref


def _actor(*, allowed: bool = True) -> AuthorizationContext:
    return AuthorizationContext(
        actor_id="owner-1",
        actor_username="owner-1",
        user_status=UserStatus.ACTIVE,
        role_keys=("report-owner",),
        capability_keys=frozenset({"report.schedule.manage"} if allowed else ()),
        authorization_revision=1,
    )


def _fixture(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'state.db'}")
    sessions = make_session_factory(engine)
    init_db(engine)
    control = SqliteReportScheduleStore(sessions)
    reports = SqliteReportStore(sessions)
    snapshot, *_ = _v4()
    reports.save_snapshot_v4(
        snapshot,
        series_key="a" * 64,
        idempotency_key="b" * 64,
        canonical_html=b"<html>preview</html>",
        template_id="template:sales",
        template_version="1",
        renderer_version="renderer-1",
    )
    template_ref = VersionedArtifactRefV1(
        artifact_id="template:sales",
        artifact_schema_version=REPORT_TEMPLATE_V1_SCHEMA_VERSION,
        revision=1,
        artifact_hash="f" * 64,
    )
    definition = StandardReportDefinitionV1(
        definition_id="definition:sales-daily",
        organization_id="org-1",
        display_name="销售日报",
        report_family_id="sales_standard_v1",
        report_profile_ref=snapshot.report_profile_ref,
        template_ref=template_ref,
        status="published",
        locale="zh-CN",
        timezone="Asia/Shanghai",
        currency="CNY",
        created_by_actor_id="owner-1",
        created_at=NOW,
        published_at=NOW,
    )
    control.save_definition(definition, expected_previous_revision=0)
    coordinator = _ServerDueCoordinator()
    service = ReportScheduleManagementService(
        organization_id="org-1",
        control_store=control,
        report_store=reports,
        scope_authorizer=ReportArtifactScopeAuthorizer(_Scope()),
        coordinator=coordinator,
        clock=lambda: NOW,
    )
    app = FastAPI()
    app.state.server_due_coordinator = coordinator
    app.include_router(router)
    app.dependency_overrides[get_report_schedule_service] = lambda: service
    app.dependency_overrides[require_report_schedule_manage] = _actor
    return app, control, definition, snapshot


def test_schedule_api_requires_preview_and_persists_immutable_edits(tmp_path) -> None:
    app, control, definition, snapshot = _fixture(tmp_path)
    create = {
        "definition_ref": definition.to_ref().model_dump(mode="json"),
        "recurrence": {"frequency": "daily", "local_time": "08:00:00"},
        "timezone": "Asia/Shanghai",
        "readiness_deadline_minutes": 120,
        "retry_policy": {"max_attempts": 2, "retry_delay_seconds": 60},
        "recipient_actor_ids": ["recipient-1"],
    }
    with TestClient(app) as client:
        drafted = client.post("/api/report-schedules", json=create)
        schedule_id = drafted.json()["schedule"]["schedule_id"]
        resume_before_confirmation = client.post(
            f"/api/report-schedules/{schedule_id}/resume",
            json={"expected_revision": 1},
        )
        preview_body = {
            "expected_revision": 1,
            "preview_report_snapshot_id": snapshot.report_snapshot_id,
            "preview_report_snapshot_revision": snapshot.revision,
        }
        previewed = client.post(
            f"/api/report-schedules/{schedule_id}/preview",
            json=preview_body,
        )
        activated = client.post(
            f"/api/report-schedules/{schedule_id}/activate",
            json=preview_body,
        )
        edited = client.post(
            f"/api/report-schedules/{schedule_id}/edit",
            json={
                "expected_revision": 2,
                "recurrence": {"frequency": "weekly", "local_time": "09:00:00", "weekday": 0},
                "timezone": "Asia/Shanghai",
                "readiness_deadline_minutes": 180,
                "retry_policy": {"max_attempts": 3, "retry_delay_seconds": 120},
            },
        )
        listed = client.get("/api/report-schedules")
        runs = client.get(f"/api/report-schedules/{schedule_id}/runs")

    assert drafted.status_code == 200
    assert drafted.json()["schedule"]["status"] == "draft"
    assert resume_before_confirmation.status_code == 409
    assert previewed.status_code == 200
    assert previewed.json()["template_ref"]["revision"] == 1
    assert previewed.json()["authorized_scope_ref"]["grant_id"]
    assert activated.json()["schedule"]["status"] == "active"
    assert edited.json()["schedule"]["revision"] == 3
    assert edited.json()["schedule"]["status"] == "draft"
    assert edited.json()["schedule"]["activation_confirmation"] is None
    assert listed.json()["items"][0]["version_count"] == 3
    assert runs.json() == {"items": []}
    assert len(control.list_schedule_revisions(schedule_id)) == 3


def test_schedule_api_denies_actor_without_manage_capability(tmp_path) -> None:
    app, _, _, _ = _fixture(tmp_path)
    app.dependency_overrides[require_report_schedule_manage] = lambda: _actor(allowed=False)

    with TestClient(app) as client:
        response = client.get("/api/report-schedules")

    assert response.status_code == 403


def test_flag_off_keeps_schedule_history_readable_and_blocks_mutation(tmp_path) -> None:
    app, control, definition, _ = _fixture(tmp_path)
    service = app.dependency_overrides[get_report_schedule_service]()
    service._enabled = False
    existing = _actor()
    with TestClient(app) as client:
        listed = client.get("/api/report-schedules")
        blocked = client.post(
            "/api/report-schedules",
            json={
                "definition_ref": definition.to_ref().model_dump(mode="json"),
                "recurrence": {"frequency": "daily", "local_time": "08:00:00"},
                "timezone": "Asia/Shanghai",
                "readiness_deadline_minutes": 120,
                "retry_policy": {"max_attempts": 2, "retry_delay_seconds": 60},
                "recipient_actor_ids": [existing.actor_id],
            },
        )

    assert listed.status_code == 200
    assert listed.json() == {"items": []}
    assert blocked.status_code == 409
    assert control.list_current_schedules(organization_id="org-1") == ()


def test_schedule_preview_rejects_snapshot_rendered_with_another_template(tmp_path) -> None:
    app, _, definition, snapshot = _fixture(tmp_path)
    create = {
        "definition_ref": definition.to_ref().model_dump(mode="json"),
        "recurrence": {"frequency": "daily", "local_time": "08:00:00"},
        "timezone": "Asia/Shanghai",
        "readiness_deadline_minutes": 120,
        "retry_policy": {"max_attempts": 2, "retry_delay_seconds": 60},
        "recipient_actor_ids": ["recipient-1"],
    }
    with TestClient(app) as client:
        schedule_id = client.post("/api/report-schedules", json=create).json()["schedule"][
            "schedule_id"
        ]
        with app.dependency_overrides[
            get_report_schedule_service
        ]()._reports._sessions.begin() as session:
            from app.infrastructure.persistence.tables import ReportSnapshotV4Row

            row = session.get(
                ReportSnapshotV4Row,
                (snapshot.report_snapshot_id, snapshot.revision),
            )
            assert row is not None
            row.template_id = "template:other"
        response = client.post(
            f"/api/report-schedules/{schedule_id}/preview",
            json={
                "expected_revision": 1,
                "preview_report_snapshot_id": snapshot.report_snapshot_id,
                "preview_report_snapshot_revision": snapshot.revision,
            },
        )

    assert response.status_code == 409


def test_schedule_preview_rejects_snapshot_from_another_report_family(tmp_path) -> None:
    app, _, definition, snapshot = _fixture(tmp_path)
    service = app.dependency_overrides[get_report_schedule_service]()
    payload = snapshot.model_dump(
        mode="json",
        exclude={"schema_version", "content_hash", "revision", "supersedes"},
        round_trip=True,
    )
    payload.update(
        {
            "report_snapshot_id": "report:logistics-cross-family",
            "report_family": "logistics_standard_v1",
        }
    )
    other_family = type(snapshot).freeze(**payload)
    service._reports.save_snapshot_v4(
        other_family,
        series_key="c" * 64,
        idempotency_key="d" * 64,
        canonical_html=b"<html>wrong family</html>",
        template_id=definition.template_ref.artifact_id,
        template_version=str(definition.template_ref.revision),
        renderer_version="renderer-1",
    )
    create = {
        "definition_ref": definition.to_ref().model_dump(mode="json"),
        "recurrence": {"frequency": "daily", "local_time": "08:00:00"},
        "timezone": "Asia/Shanghai",
        "readiness_deadline_minutes": 120,
        "retry_policy": {"max_attempts": 2, "retry_delay_seconds": 60},
        "recipient_actor_ids": ["recipient-1"],
    }
    with TestClient(app) as client:
        schedule_id = client.post("/api/report-schedules", json=create).json()["schedule"][
            "schedule_id"
        ]
        response = client.post(
            f"/api/report-schedules/{schedule_id}/preview",
            json={
                "expected_revision": 1,
                "preview_report_snapshot_id": other_family.report_snapshot_id,
                "preview_report_snapshot_revision": other_family.revision,
            },
        )

    assert response.status_code == 409


def test_backfill_accepts_only_revision_and_cannot_inject_future_period(
    tmp_path,
) -> None:
    app, control, definition, snapshot = _fixture(tmp_path)
    create = {
        "definition_ref": definition.to_ref().model_dump(mode="json"),
        "recurrence": {"frequency": "daily", "local_time": "08:00:00"},
        "timezone": "Asia/Shanghai",
        "readiness_deadline_minutes": 120,
        "retry_policy": {"max_attempts": 2, "retry_delay_seconds": 60},
        "recipient_actor_ids": ["recipient-1"],
    }
    with TestClient(app) as client:
        drafted = client.post("/api/report-schedules", json=create).json()["schedule"]
        schedule_id = drafted["schedule_id"]
        activated = client.post(
            f"/api/report-schedules/{schedule_id}/activate",
            json={
                "expected_revision": 1,
                "preview_report_snapshot_id": snapshot.report_snapshot_id,
                "preview_report_snapshot_revision": snapshot.revision,
            },
        ).json()["schedule"]
        accepted = client.post(
            f"/api/report-schedules/{schedule_id}/retry-latest-backfill",
            json={"expected_revision": activated["revision"]},
        )
        rejected = client.post(
            f"/api/report-schedules/{schedule_id}/retry-latest-backfill",
            json={
                "expected_revision": activated["revision"],
                "missing_periods": [
                    {
                        "period_type": "day",
                        "period_start": "2099-01-01",
                        "period_end": "2099-01-01",
                    }
                ],
            },
        )

    assert accepted.status_code == 200
    assert accepted.json()["reason_code"] == "NO_DUE_NOMINAL_PERIOD"
    assert rejected.status_code == 422
    assert app.state.server_due_coordinator.schedule_ids == [schedule_id]
    with control._sessions() as session:
        audit = session.query(ReportControlAuditEventRow).filter_by(action="backfill").one()
    assert audit.resource_id == schedule_id
    assert audit.reason_code == "NO_DUE_NOMINAL_PERIOD"
    assert audit.details_json == {"policy": "latest_only", "run_id": None}
