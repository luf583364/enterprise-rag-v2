from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.reports import router, require_report_read
from app.application.bootstrap.container import get_container
from app.application.access.report_artifact_scope_authorizer import ReportArtifactScopeAuthorizer
from app.domain.agent_run.budget import ExecutionCancellation
from app.tests._report_export_fixtures import export_context, report_authorization, report_principal


def test_report_task_api_is_owner_scoped_payload_free_cancellable_and_switchable(tmp_path):
    container, _, _, outbox = export_context(tmp_path)
    container.sales_report_interaction_v1_enabled = True
    token = ExecutionCancellation()
    container.report_service.start_interaction_task(
        request_id="request-1", actor_id="owner", session_id="session-1", cancellation=token
    )
    app = FastAPI()
    app.include_router(router)
    actor = report_authorization(report_principal())
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[require_report_read] = lambda: actor
    with TestClient(app) as client:
        response = client.get("/api/reports/tasks/by-request/request-1")
        assert response.status_code == 200
        assert set(response.json()) == {
            "schema_version",
            "request_id",
            "state",
            "analysis_ready",
            "updated_at",
            "summary_view",
        }
        assert response.json()["summary_view"] is None
        assert len(client.get("/api/reports/tasks?session_id=session-1").json()) == 1
        actor = report_authorization(report_principal("other"))
        assert client.get("/api/reports/tasks/by-request/request-1").status_code == 404
        assert client.post("/api/reports/tasks/by-request/request-1/cancel").status_code == 404
        assert not token.is_cancelled
        actor = report_authorization(report_principal())
        assert (
            client.post("/api/reports/tasks/by-request/request-1/cancel").json()["state"]
            == "cancelled"
        )
        assert token.is_cancelled
        container.sales_report_interaction_v1_enabled = False
        assert client.get("/api/reports/tasks/by-request/request-1").status_code == 404
    assert outbox.pending()[-1]["payload"]["query_type"] == "report.task_cancel"


def test_restored_summary_rechecks_current_source_permission_before_exposing_values(tmp_path):
    from app.tests.test_report_snapshot_v4_projection import _v4
    from app.tests.test_governed_sales_delivery import _deliver
    from app.application.delivery.governed_sales_delivery import build_report_answer_view

    snapshot, output, catalog, plan = _v4()
    _, answer, _ = _deliver(output, catalog=catalog)
    view = build_report_answer_view(
        answer=answer,
        delivery_plan=plan,
        analysis_output=output,
        citation_catalog=catalog,
        report=snapshot,
        artifact_status="pending",
    )
    container, _, _, _ = export_context(tmp_path)
    container.sales_report_interaction_v1_enabled = True
    container.report_service.start_interaction_task(
        request_id=view.request_id,
        actor_id=output.request_ref.actor_id,
        session_id="session-1",
        cancellation=ExecutionCancellation(),
    )
    container.report_service.update_interaction_task(
        view.request_id,
        actor_id=output.request_ref.actor_id,
        state="rendering",
        analysis_ready=True,
    )
    container.governed_standard_report_coordinator = SimpleNamespace(
        pending_artifact_snapshot=lambda *args, **kwargs: snapshot,
        pending_artifact_view=lambda *args, **kwargs: view,
    )
    permission = SimpleNamespace(allowed=True)
    checks = []

    class Revalidator:
        def is_currently_authorized(self, **kwargs):
            checks.append(kwargs["action"])
            return permission.allowed

    container.report_artifact_scope_authorizer = ReportArtifactScopeAuthorizer(Revalidator())
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_container] = lambda: container
    actor = report_authorization(report_principal(output.request_ref.actor_id))
    app.dependency_overrides[require_report_read] = lambda: actor
    with TestClient(app) as client:
        response = client.get(f"/api/reports/tasks/by-request/{view.request_id}")
        assert response.status_code == 200
        assert response.json()["summary_view"]["content_hash"] == view.content_hash
        permission.allowed = False
        denied = client.get(f"/api/reports/tasks/by-request/{view.request_id}")
        assert denied.status_code == 403
        assert "summary_view" not in denied.json()
    assert checks == ["report.summary_recover", "report.summary_recover"]
