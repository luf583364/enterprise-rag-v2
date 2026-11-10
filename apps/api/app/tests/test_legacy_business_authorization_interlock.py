"""Unbound compatibility datasets cannot bypass enterprise resource grants."""

import asyncio
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.chat import require_business_analytics, router
from app.application.execution.agent_tools import DescriptiveAnalyticsTool
from app.application.data_services.business_service import BusinessAnalyticsRequest, BusinessService
from app.application.bootstrap.container import get_container
from app.core.flags import require_flag
from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.analytics.query_builder import AnalyticsAccessDenied
from app.schemas.chat import ChatRequest
from app.schemas.events import AnswerDeltaEvent, DoneEvent, TableEvent
from app.tests.test_agent_tools import _context
from app.tests.test_business_analytics_details import _actor, _AuditSink
from scripts.seed_sales_smoke_db import seed_sales_smoke_db


def _service(tmp_path, *, enabled=True, source_profile="smoke"):
    path = tmp_path / "isolated-smoke.db"
    seed_sales_smoke_db(path)
    sink = _AuditSink()
    service = BusinessService(
        database_path=path,
        observability_sink=sink,
        source_profile=source_profile,
        enterprise_resource_authorization_enabled=enabled,
    )
    return service, sink


@pytest.mark.parametrize("source_profile", ["smoke", "validation_snapshot"])
def test_analysis_is_denied_before_planning_sql_enrichment_and_detail_cache(
    tmp_path, source_profile
):
    service, sink = _service(tmp_path, source_profile=source_profile)
    service._planner.decide = Mock(side_effect=AssertionError("planner must not run"))
    service._execute_governed_query = Mock(side_effect=AssertionError("SQL must not run"))
    service._enricher.enrich = Mock(side_effect=AssertionError("enrichment must not run"))
    actor = replace(_actor(), role_keys=("admin", "super_admin"))
    result = asyncio.run(
        service.analyze(BusinessAnalyticsRequest(message="2025年销售额"), actor=actor)
    )
    assert result.result is None and result.detail is None
    assert result.decision.reason == "legacy_business_source_unbound"
    assert result.warnings == ["access_denied"]
    assert "智能对话" in result.narrative
    assert not service._detail_handles and not service._conversation_contexts
    assert sink.audits[-1].outcome == "denied" and sink.audits[-1].row_count == 0
    assert sink.audits[-1].db_slot == source_profile
    assert sink.audits[-1].reason == "legacy_business_source_unbound"


@pytest.mark.parametrize("message", ["查询订单SM202512000001", "2025年销售额"])
def test_compatibility_stream_finishes_without_rows_or_observer_payload(tmp_path, message):
    service, _ = _service(tmp_path)
    observed = Mock(side_effect=AssertionError("no tool payload may escape"))

    async def collect():
        return [
            event
            async for event in service.stream(
                ChatRequest(message=message), role="admin", capability_result_observer=observed
            )
        ]

    events = asyncio.run(collect())
    assert not any(isinstance(event, TableEvent) for event in events)
    assert isinstance(events[-1], DoneEvent)
    assert any(
        isinstance(event, AnswerDeltaEvent) and "当前数据授权" in event.content for event in events
    )
    observed.assert_not_called()


def test_cached_details_and_frozen_export_stop_after_enterprise_enablement(tmp_path):
    service, sink = _service(tmp_path, enabled=False)
    response = asyncio.run(
        service.analyze(BusinessAnalyticsRequest(message="2025年12月销售额"), actor=_actor())
    )
    assert response.detail is not None
    detail_id = response.detail.detail_id
    assert service.get_details(detail_id, actor=_actor()).rows
    service._enterprise_resource_authorization_enabled = True
    with pytest.raises(AnalyticsAccessDenied):
        service.get_details(detail_id, actor=_actor())
    with pytest.raises(AnalyticsAccessDenied):
        service.get_frozen_analysis(detail_id, actor=_actor())
    assert [audit.query_type for audit in sink.audits[-2:]] == [
        "descriptive_analytics_detail",
        "descriptive_analytics_freeze",
    ]
    assert all(audit.outcome == "denied" for audit in sink.audits[-2:])
    service._enterprise_resource_authorization_enabled = False
    assert service.get_frozen_analysis(detail_id, actor=_actor()).detail.rows


def test_low_level_sql_and_enrichment_have_defensive_interlocks(tmp_path):
    service, sink = _service(tmp_path)
    retrieval = Mock()
    service._retrieval_service = retrieval
    with pytest.raises(AnalyticsAccessDenied):
        service._execute_governed_query(None)
    with pytest.raises(AnalyticsAccessDenied):
        service._retrieve_knowledge_citations("product", None, 1)
    retrieval.retrieve.assert_not_called()
    assert {audit.query_type for audit in sink.audits} == {
        "legacy_business_sql",
        "legacy_business_knowledge_enrichment",
    }


def test_old_api_returns_explicit_refusal_and_blocks_detail_and_freeze(tmp_path):
    service, _ = _service(tmp_path)
    reports = Mock()
    actor = replace(_actor(), capability_keys=_actor().capability_keys | {"report.generate"})
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_container] = lambda: SimpleNamespace(
        business_service=service, report_service=reports
    )
    app.dependency_overrides[require_business_analytics] = lambda: actor
    app.dependency_overrides[require_flag("chat_api")] = lambda: None
    with TestClient(app) as client:
        response = client.post("/api/business/analytics", json={"message": "2025年销售额"})
        assert response.status_code == 200 and response.json()["result"] is None
        assert response.json()["decision"]["reason"] == "legacy_business_source_unbound"
        capabilities = client.get("/api/business/analytics/capabilities").json()
        assert capabilities["metric_ids"] == [] and capabilities["dimension_ids"] == []
        assert capabilities["source"]["limitations"]
        assert client.get("/api/business/analytics/previous-handle/details").status_code == 403
        assert (
            client.post("/api/business/analytics/previous-handle/report", json={}).status_code
            == 403
        )
    reports.freeze_analysis.assert_not_called()


def test_legacy_execution_adapter_reports_denial_without_creating_evidence(tmp_path):
    service, _ = _service(tmp_path)
    node = ExecutionNode(
        node_id="analytics", tool_name="descriptive_analytics", requirement_ids=["data"]
    )
    envelope = asyncio.run(DescriptiveAnalyticsTool(service).execute(node, _context()))
    assert envelope.status == "denied" and envelope.error_code == "ACCESS_DENIED"
    assert not envelope.payload


def test_legacy_general_chat_without_data_remains_available(tmp_path):
    service, sink = _service(tmp_path)
    response = asyncio.run(service.chat_response(ChatRequest(message="你好"), role="admin"))
    assert response.answer and response.table is None
    assert sink.audits == []
