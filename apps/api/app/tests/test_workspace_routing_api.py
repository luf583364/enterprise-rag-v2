from __future__ import annotations

from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.application.container import get_container
from app.application.workspace_routing_service import WorkspaceRoutingService
from app.core.flags import require_flag
from app.domain.workspace.intent_router import WorkspaceIntentRouter
from app.main import app

client = TestClient(app)


def test_workspace_route_api_returns_backend_owned_decision_and_trace():
    sink = _Sink()
    service = WorkspaceRoutingService(
        WorkspaceIntentRouter(), observability_sink=sink, release_id="release-api"
    )
    app.dependency_overrides[require_flag("chat_api")] = lambda: None
    app.dependency_overrides[get_container] = lambda: SimpleNamespace(
        workspace_routing_service=service
    )
    try:
        response = client.post(
            "/api/workspace/route",
            json={
                "message": "按月分析2020年销售额趋势",
                "session_id": "s1",
                "routing_preference": "auto",
            },
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["decision"]["route"] == "analytics"
    assert body["decision"]["decision_source"] == "rule"
    assert body["trace_id"]
    assert len(sink.queries) == 1
    assert sink.queries[0].request_id == body["trace_id"]


def test_workspace_route_api_honors_manual_preference():
    service = WorkspaceRoutingService(WorkspaceIntentRouter())
    app.dependency_overrides[require_flag("chat_api")] = lambda: None
    app.dependency_overrides[get_container] = lambda: SimpleNamespace(
        workspace_routing_service=service
    )
    try:
        response = client.post(
            "/api/workspace/route",
            json={
                "message": "分析2020年销售额",
                "routing_preference": "knowledge",
            },
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["decision"]["route"] == "knowledge"
    assert response.json()["decision"]["reason_codes"] == ["USER_KNOWLEDGE_OVERRIDE"]


class _Sink:
    def __init__(self) -> None:
        self.queries = []
        self.spans = []

    def record_query(self, record) -> None:
        self.queries.append(record)

    def record_span(self, record) -> None:
        self.spans.append(record)

    def record_audit(self, record) -> None:
        del record
