from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.auth import require_admin
from app.api.execution_evidence_comparison import (
    get_comparison_query_records,
    get_execution_evidence_comparison_service,
    router,
)
from app.application.execution_evidence_comparison_service import (
    ExecutionEvidenceComparisonService,
)
from app.application.replay_service import ReplayAccessService
from app.core.flags import require_flag
from app.domain.identity.models import IdentityPrincipal, UserRole
from app.domain.observability.replay import (
    ExecutionEvidenceReplayControl,
    ReplayAuthorizedScopeProjection,
    ReplayCaptureInput,
    ReplayProjectionPolicy,
    ReplayProjector,
    ReplaySufficiencyDecisionRef,
    ReplayWriteRequest,
)
from app.domain.observability.models import QueryLogRecord
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_execution_evidence_comparison_store import (
    SqliteExecutionEvidenceComparisonStore,
)
from app.infrastructure.persistence.sqlite_replay_store import SqliteReplayStore
from app.infrastructure.persistence.tables import RestrictedReplayAccessAuditRow
from app.tests._evidence_ingress_fixtures import NOW, refs
from app.tests._execution_evidence_comparison_fixtures import (
    comparison_input,
    graph_view,
)


def test_admin_api_reads_real_summary_page_detail_and_graph(tmp_path: Path) -> None:
    sessions = _sessions(tmp_path)
    service = ExecutionEvidenceComparisonService(
        SqliteExecutionEvidenceComparisonStore(sessions, clock=lambda: NOW)
    )
    graph = graph_view()
    record = service.record(comparison_input(graph=graph), graph=graph)
    client = _client(service, enabled=True)

    summary = client.get("/api/admin/execution-evidence-comparisons/summary")
    page = client.get(
        "/api/admin/execution-evidence-comparisons",
        params={"page": 1, "page_size": 10},
    )
    detail = client.get(
        f"/api/admin/execution-evidence-comparisons/{record.comparison_id}"
    )
    graph_response = client.get(
        f"/api/admin/execution-evidence-comparisons/{record.comparison_id}/graph"
    )

    assert summary.status_code == 200
    assert summary.json()["total"] == 1
    assert page.status_code == 200
    assert page.json()["items"][0]["comparison_id"] == record.comparison_id
    assert detail.status_code == 200
    assert detail.json()["verdict"] == record.verdict
    assert graph_response.status_code == 200
    assert graph_response.json()["graph_id"] == graph.graph_id


def test_coverage_reports_real_terminal_and_comparison_funnel(tmp_path: Path) -> None:
    sessions = _sessions(tmp_path)
    service = ExecutionEvidenceComparisonService(
        SqliteExecutionEvidenceComparisonStore(sessions, clock=lambda: NOW)
    )
    service.record(comparison_input())
    records = [
        QueryLogRecord(
            request_id="req-1",
            route="doc",
            query_type="knowledge",
            latency_ms=20,
            authorization_outcome="full",
            execution_invoked=True,
            retrieval_invoked=True,
        ),
        QueryLogRecord(
            request_id="req-routing-failed",
            route="route_guard",
            query_type="route_terminal",
            latency_ms=1,
            refused=True,
            disposition="reject",
            terminal_stage="routing",
            authorization_outcome="unavailable",
            execution_invoked=False,
            retrieval_invoked=False,
        ),
        QueryLogRecord(
            request_id="req-rejected",
            route="route_guard",
            query_type="route_terminal",
            latency_ms=3,
            refused=True,
            disposition="reject",
            terminal_stage="authorization",
            authorization_outcome="denied",
            execution_invoked=False,
            retrieval_invoked=False,
        ),
    ]
    client = _client(service, enabled=True, query_records=records)

    response = client.get("/api/admin/execution-evidence-comparisons/coverage")

    assert response.status_code == 200
    payload = response.json()
    assert {item["code"]: item["count"] for item in payload["stages"]} == {
        "received": 3,
        "routed": 2,
        "authorized": 1,
        "executed": 1,
        "retrieved": 1,
        "compared": 1,
    }
    assert payload["terminal_dispositions"] == {
        "proceed": 1,
        "clarify": 0,
        "reject": 2,
    }


def test_disabled_flag_returns_503_without_touching_store(tmp_path: Path) -> None:
    service = _ExplodingReadService()
    client = _client(service, enabled=False)

    response = client.get("/api/admin/execution-evidence-comparisons/summary")

    assert response.status_code == 503
    assert "FF_V2_EXECUTION_EVIDENCE_COMPARISON" in response.json()["detail"]


def test_restricted_view_returns_only_control_after_durable_access_audit(
    tmp_path: Path,
) -> None:
    sessions = _sessions(tmp_path)
    replay_store = SqliteReplayStore(
        sessions,
        _Secrets(base64.b64encode(b"e" * 32).decode("ascii")),
        clock=lambda: NOW,
    )
    replay = replay_store.write(
        ReplayWriteRequest(
            request_id="req-1",
            trace_id="req-1",
            actor_id="owner-1",
            workspace_id="hybrid",
            payload=ReplayProjector.project(
                ReplayCaptureInput(
                    effective_query="customer secret raw query",
                    execution_evidence_control=_replay_control(),
                ),
                policy=ReplayProjectionPolicy(
                    visible_fields={"execution_evidence_control"}
                ),
            ),
        )
    )
    service = ExecutionEvidenceComparisonService(
        SqliteExecutionEvidenceComparisonStore(sessions, clock=lambda: NOW),
        replay_access=ReplayAccessService(replay_store),
    )
    record = service.record(
        comparison_input(restricted_replay_ref=replay.snapshot_ref)
    )
    client = _client(service, enabled=True)

    response = client.get(
        f"/api/admin/execution-evidence-comparisons/{record.comparison_id}/restricted-view",
        params={"purpose": "audit_review"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {"comparison_id", "control"}
    assert "effective_query" not in payload
    assert "customer secret raw query" not in response.text
    with sessions() as session:
        audit = session.scalar(select(RestrictedReplayAccessAuditRow))
    assert audit is not None
    assert (audit.actor_id, audit.purpose, audit.outcome) == (
        "admin-1",
        "audit_review",
        "allowed",
    )


def _client(
    service,
    *,
    enabled: bool,
    query_records: list[QueryLogRecord] | None = None,
) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_admin] = _admin
    app.dependency_overrides[get_execution_evidence_comparison_service] = (
        lambda: service
    )
    app.dependency_overrides[get_comparison_query_records] = (
        lambda: list(query_records or [])
    )
    if enabled:
        app.dependency_overrides[
            require_flag("execution_evidence_comparison")
        ] = lambda: None
    return TestClient(app)


def _admin() -> IdentityPrincipal:
    return IdentityPrincipal(
        user_id="admin-1",
        username="admin",
        display_name="Admin",
        email=None,
        department=None,
        role=UserRole.ADMIN,
        must_change_password=False,
        session_id="session-admin",
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )


def _sessions(tmp_path: Path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'api.db').as_posix()}")
    init_db(engine)
    return make_session_factory(engine)


def _replay_control() -> ExecutionEvidenceReplayControl:
    request, plan, grant, runtime = refs()
    return ExecutionEvidenceReplayControl(
        request_ref=request,
        plan_refs=(plan,),
        scope_grant_ref=grant,
        runtime_ref=runtime,
        authorized_scope=ReplayAuthorizedScopeProjection(
            role="analyst",
            authorized_capability_ids=("descriptive_analytics",),
            authorized_source_ids=("sales_smoke",),
            row_policy_refs=("row-v1",),
            field_policy_refs=("field-v1",),
        ),
        execution_batch_refs=(),
        evidence_bundle_refs=(),
        sufficiency_decisions=(
            ReplaySufficiencyDecisionRef(
                decision_id="decision-1",
                decision_hash="d" * 64,
                outcome="sufficient",
                reason_codes=("EVIDENCE_SUFFICIENT",),
            ),
        ),
    )


class _Secrets:
    def __init__(self, value: str) -> None:
        self._value = value

    def get(self, name: str) -> str | None:
        assert name == "REPLAY_ENCRYPTION_KEY"
        return self._value


class _ExplodingReadService:
    def summary(self):
        raise AssertionError("disabled API touched comparison service")
