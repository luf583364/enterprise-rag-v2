from dataclasses import replace
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, status
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.api.auth import resolve_role
from app.api.chat import resolve_chat_memory_principal
from app.application.data_services.db_service import DbService
from app.application.bootstrap.container import Container, get_container
from app.application.orchestration.document_rag_primary_runtime import DocumentRagPrimaryError
from app.api.citations import citation_items_from_evidence
from app.core.app_config import AppConfig, GovernedQueryConfig, QueryCatalogItemConfig
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.db.catalog import QueryCatalog, build_query_catalog
from app.domain.db.executor import InMemorySqlExecutor
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.domain.identity.models import UserRole
from app.main import app
from app.tests._report_export_fixtures import report_principal
from app.tests.audit_fakes import RecordingAuditSink

client = TestClient(app)

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_CITATION_KEYS = {
    "citation_id",
    "source_type",
    "file_id",
    "file_name",
    "page",
    "table_id",
    "score",
    "source_span",
    "preview_text",
}


@pytest.fixture(autouse=True)
def _authenticated_chat_contract():
    """Keep behavior-focused chat tests behind the governed identity seam."""

    principal = replace(
        report_principal("chat-contract", UserRole.ADMIN),
        credential_kind="legacy_api_key",
    )
    app.dependency_overrides[resolve_role] = lambda: "system"
    app.dependency_overrides[resolve_chat_memory_principal] = lambda: principal
    yield
    app.dependency_overrides.clear()


@pytest.mark.anyio
@pytest.mark.parametrize("field", ["skill_selection", "instruction_skill_selection"])
async def test_retired_skill_selection_never_reaches_chat_execution(field):
    from app.api.chat import chat
    from app.schemas.chat import ChatRequest

    request = ChatRequest(
        message="Retired feature",
        **{
            field: {
                "pin": {
                    "skill_id": "old.skill",
                    "revision": 1,
                    "skill_version": "1.0.0",
                    "content_hash": "a" * 64,
                }
            },
        },
    )
    settings = SimpleNamespace(
        flags=SimpleNamespace(
            bounded_chat_agent_v1=True,
            attachment_shipment_continuation_v1=False,
            query_envelope_v1=False,
        )
    )
    with pytest.raises(HTTPException) as exc:
        await chat(request, role="employee", container=None, settings=settings, principal=None)
    assert exc.value.status_code == 410
    assert exc.value.detail == {"code": "chat_skill_retired"}


class _TestDocumentPrimaryRuntime:
    """API-contract seam; the governed runtime itself has dedicated tests."""

    def run(self, observation, **_kwargs):
        evidence = observation.result
        if not evidence.items:
            raise DocumentRagPrimaryError("DOCUMENT_RAG_PRIMARY_NOT_DELIVERABLE")
        return SimpleNamespace(
            view_model=SimpleNamespace(status="ready"),
            compatibility_text="\n".join(item.text for item in evidence.items),
            citations=tuple(citation_items_from_evidence(evidence.items)),
        )


def test_chat_disabled_returns_503_when_flag_is_off():
    def _disabled() -> None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="feature disabled: FF_V2_CHAT_API",
        )

    app.dependency_overrides[require_flag("chat_api")] = _disabled
    try:
        response = client.post("/api/chat", json={"message": "hello", "stream": False})
        assert response.status_code == 503
    finally:
        app.dependency_overrides.clear()


def test_chat_stream_enabled_returns_sse_events_in_order():
    app.dependency_overrides[require_flag("chat_api")] = lambda: None
    try:
        response = client.post("/api/chat", json={"message": "complete question", "stream": True})
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        body = response.text
        assert body.index("event: start") < body.index("event: done")
        assert "event: answer_delta" in body
    finally:
        app.dependency_overrides.clear()


def test_chat_non_stream_enabled_returns_json_response():
    app.dependency_overrides[require_flag("chat_api")] = lambda: None
    try:
        response = client.post("/api/chat", json={"message": "complete question", "stream": False})
        assert response.status_code == 200
        body = response.json()
        assert body["route"] == "chat"
        assert body["answer"]
    finally:
        app.dependency_overrides.clear()


def test_chat_response_mode_non_stream_overrides_stream_request():
    app.dependency_overrides[require_flag("chat_api")] = lambda: None
    app.dependency_overrides[get_settings] = lambda: Settings(
        chat_response_mode="non_stream", _env_file=None
    )
    try:
        response = client.post("/api/chat", json={"message": "complete question", "stream": True})
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("application/json")
        assert response.json()["route"] == "chat"
    finally:
        app.dependency_overrides.clear()


def test_chat_response_mode_stream_overrides_non_stream_request():
    app.dependency_overrides[require_flag("chat_api")] = lambda: None
    app.dependency_overrides[get_settings] = lambda: Settings(
        chat_response_mode="stream", _env_file=None
    )
    try:
        response = client.post("/api/chat", json={"message": "complete question", "stream": False})
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert "event: answer_delta" in response.text
    finally:
        app.dependency_overrides.clear()


def test_chat_stream_routes_document_question_to_rag_with_safe_citations(
    monkeypatch,
) -> None:
    """Frozen-eval guard for the governed document route and citation projection."""

    from app.tests.test_document_rag_primary_chat import (
        test_document_route_publishes_one_primary_view_and_compatibility_projection,
    )

    test_document_route_publishes_one_primary_view_and_compatibility_projection(monkeypatch)


def test_chat_stream_document_route_does_not_fall_back_without_governed_context(tmp_path):
    container = _container_with_xlsx(tmp_path)
    _enable_chat(container)
    try:
        response = client.post(
            "/api/chat",
            json={
                "message": "新创碳谷生产什么型号的碳纤维？",
                "kb_id": "kb1",
                "stream": True,
            },
        )

        assert response.status_code == 200
        events = _sse_events(response.text)
        assert [event["type"] for event in events[:4]] == [
            "start",
            "context",
            "route",
            "answer_delta",
        ]
        route = next(event for event in events if event["type"] == "route")

        assert route["route"] == "doc"
        error_index = next(i for i, event in enumerate(events) if event["type"] == "error")
        assert events[error_index]["code"] == "document_rag_primary_context_missing"
        assert all(event["type"] == "answer_delta" for event in events[3:error_index])
        assert error_index == len(events) - 2
        assert not any(event["type"] == "citations" for event in events)
        assert events[-1]["type"] == "done"
    finally:
        app.dependency_overrides.clear()


def test_chat_stream_document_question_without_evidence_refuses_with_empty_citations():
    container = Container()
    container.document_rag_primary_runtime = _TestDocumentPrimaryRuntime()
    container.kb_registry.create("kb1", "Carbon KB")
    _enable_chat(container)
    try:
        response = client.post(
            "/api/chat",
            json={"message": "不存在企业生产什么型号？", "kb_id": "kb1", "stream": True},
        )

        assert response.status_code == 200
        events = _sse_events(response.text)
        failure = next(event for event in events if event["type"] == "error")

        assert next(event for event in events if event["type"] == "route")["route"] == "doc"
        assert failure["code"] == "document_rag_primary_context_missing"
        assert not any(event["type"] == "citations" for event in events)
    finally:
        app.dependency_overrides.clear()


def test_chat_stream_routes_order_question_to_db_with_table_and_safe_citations():
    container = _container_with_db()
    _enable_chat(container)
    try:
        response = client.post(
            "/api/chat",
            json={"message": "\u8ba2\u5355 RD0792504250068 \u8be6\u60c5", "stream": True},
        )

        assert response.status_code == 200
        events = _sse_events(response.text)
        route = next(event for event in events if event["type"] == "route")
        table = next(event for event in events if event["type"] == "table")
        citations = next(event for event in events if event["type"] == "citations")
        answer = "".join(event["content"] for event in events if event["type"] == "answer_delta")

        assert route["route"] == "db"
        assert route["flags"]["reason_codes"] == ["DB_ORDER_ID_FOUND"]
        assert table["rows"] == [
            ["RD0792504250068", "PP", "T700", "1000", "客户A", "5", "2026-06-01"]
        ]
        assert "查到 1 条记录" in answer
        assert citations["items"]
        assert all(set(item) == _CITATION_KEYS for item in citations["items"])
        assert citations["items"][0]["source_type"] == "db_row"
        assert "RD0792504250068" in citations["items"][0]["preview_text"]
    finally:
        app.dependency_overrides.clear()


def test_chat_non_stream_db_question_buffers_table_and_citations():
    container = _container_with_db()
    _enable_chat(container)
    try:
        response = client.post(
            "/api/chat",
            json={"message": "\u8ba2\u5355 RD0792504250068 \u8be6\u60c5", "stream": False},
        )

        assert response.status_code == 200
        body = response.json()
        assert body["route"] == "db"
        assert body["table"]["rows"][0][0] == "RD0792504250068"
        assert body["citations"][0]["source_type"] == "db_row"
    finally:
        app.dependency_overrides.clear()


def test_chat_stream_db_intent_without_slot_refuses_without_querying():
    container = Container()
    container.db_service = DbService(
        _ExplodingSqlExecutor(), observability_sink=RecordingAuditSink()
    )
    _enable_chat(container)
    try:
        response = client.post(
            "/api/chat",
            json={"message": "\u8ba2\u5355\u8be6\u60c5", "stream": True},
        )

        assert response.status_code == 200
        events = _sse_events(response.text)
        route = next(event for event in events if event["type"] == "route")
        citations = next(event for event in events if event["type"] == "citations")
        answer = "".join(event["content"] for event in events if event["type"] == "answer_delta")

        assert route["route"] == "db"
        assert route["flags"]["reason_codes"] == ["DB_INTENT_MISSING_SLOT"]
        assert "缺少查询条件" in answer
        assert citations["items"] == []
    finally:
        app.dependency_overrides.clear()


def test_chat_stream_hybrid_runs_doc_and_db_paths(tmp_path):
    container = _container_with_xlsx(tmp_path)
    container.db_service = _db_service_with_order_row()
    _enable_chat(container)
    try:
        response = client.post(
            "/api/chat",
            json={
                "message": "\u8ba2\u5355 RD0792504250068 \u91cc\u65b0\u521b\u78b3\u8c37\u751f\u4ea7\u4ec0\u4e48\u578b\u53f7\uff1f",
                "kb_id": "kb1",
                "stream": True,
            },
        )

        assert response.status_code == 200
        events = _sse_events(response.text)
        route = next(event for event in events if event["type"] == "route")
        citations = next(event for event in events if event["type"] == "citations")

        assert route["route"] == "hybrid"
        assert "HYBRID_DOC_AND_DB" in route["flags"]["reason_codes"]
        assert any(event["type"] == "retrieval" for event in events)
        assert any(event["type"] == "table" for event in events)
        assert {item["source_type"] for item in citations["items"]} >= {"table_fact", "db_row"}
    finally:
        app.dependency_overrides.clear()


def test_chat_non_stream_document_route_does_not_expose_legacy_answer(tmp_path):
    container = _container_with_xlsx(tmp_path)
    _enable_chat(container)
    try:
        response = client.post(
            "/api/chat",
            json={
                "message": "新创碳谷生产什么型号的碳纤维？",
                "kb_id": "kb1",
                "stream": False,
            },
        )

        assert response.status_code == 503
        body = response.json()
        assert body["detail"]["code"] == "document_rag_primary_context_missing"
        assert body["detail"]["request_id"]
        assert "XC-12" not in response.text
    finally:
        app.dependency_overrides.clear()


def _enable_chat(container: Container) -> None:
    app.dependency_overrides[require_flag("chat_api")] = lambda: None
    app.dependency_overrides[get_container] = lambda: container


def _container_with_db() -> Container:
    container = Container()
    container.db_service = _db_service_with_order_row()
    return container


def _db_service_with_order_row() -> DbService:
    return DbService(
        InMemorySqlExecutor(
            {
                (
                    "sales_order",
                    "RD0792504250068",
                ): [["RD0792504250068", "PP", "T700", "1000", "客户A", "5", "2026-06-01"]]
            }
        ),
        catalog=_db_test_catalog(),
        observability_sink=RecordingAuditSink(),
    )


def _db_test_catalog() -> QueryCatalog:
    return build_query_catalog(
        AppConfig(
            governed_query=GovernedQueryConfig(
                catalog=[
                    QueryCatalogItemConfig(
                        id="sales_order_detail",
                        query_type="sales_order",
                        db_slot="sales_db",
                        required_slots=["order_no"],
                        roles=["system"],
                        max_rows=1,
                        sql=(
                            "SELECT ORDERNUM, CATEGORY, PRODUCT_MODEL, PRICE, CUSTOMER_NAME, "
                            "QUANTITY, PICKUP_TIME FROM DISSUSER.OR_ORDER "
                            "WHERE ORDERNUM = :order_no AND ROWNUM <= 1"
                        ),
                        result_fields=[
                            "ORDERNUM",
                            "CATEGORY",
                            "PRODUCT_MODEL",
                            "PRICE",
                            "CUSTOMER_NAME",
                            "QUANTITY",
                            "PICKUP_TIME",
                        ],
                    )
                ]
            )
        )
    )


class _ExplodingSqlExecutor:
    def execute(self, _query):
        raise AssertionError("missing-slot DB query must not execute SQL")


def _container_with_xlsx(tmp_path) -> Container:
    container = Container()
    container.document_rag_primary_runtime = _TestDocumentPrimaryRuntime()
    container.kb_registry.create("kb1", "Carbon KB")
    path = tmp_path / "multi.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Products"
    sheet.append(["company", "model", "spec"])
    sheet.append(["新创碳谷", "XC-12", "12K"])
    sheet.append(["宝武碳业", "BW-24", "24K"])
    workbook.save(path)
    result = container.ingestion_service.ingest(
        IngestionJob(
            job_id="j1",
            kb_id="kb1",
            file_id="f1",
            file_name="multi.xlsx",
            content_type=XLSX_TYPE,
        ),
        str(path),
    )
    assert result.job.status is IngestionStatus.ready
    assert result.fact_count == 2
    return container


def _sse_events(body: str) -> list[dict]:
    import json

    events = []
    for block in body.strip().split("\n\n"):
        data = None
        for line in block.splitlines():
            if line.startswith("data:"):
                data = line.removeprefix("data:").strip()
        if data:
            events.append(json.loads(data))
    return events
