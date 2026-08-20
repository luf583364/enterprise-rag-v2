from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.main import app
from app.schemas.chat import ChatRequest


def test_chat_contract_rejects_removed_business_workspace() -> None:
    with pytest.raises(ValidationError):
        ChatRequest(message="query an order", workspace_mode="business")


def test_removed_business_workspace_and_report_generation_routes_are_absent() -> None:
    methods_by_path = {
        route.path: set(getattr(route, "methods", set()) or set()) for route in app.routes
    }

    assert "/api/workspace/route" not in methods_by_path
    assert "/api/business/analytics" not in methods_by_path
    assert "/api/business/analytics/capabilities" not in methods_by_path
    assert "/api/business/analytics/{detail_id}/details" not in methods_by_path
    assert "/api/business/analytics/{detail_id}/report" not in methods_by_path
    assert "POST" not in methods_by_path.get("/api/reports/generate", set())


def test_report_delivery_routes_remain_available() -> None:
    methods_by_path = {
        route.path: set(getattr(route, "methods", set()) or set()) for route in app.routes
    }

    assert "GET" in methods_by_path["/api/reports/{report_id}"]
    assert "GET" in methods_by_path["/api/reports/{report_id}/preview"]
    assert "POST" in methods_by_path["/api/reports/{report_id}/export"]
