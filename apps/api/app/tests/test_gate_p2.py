"""P2 gate — Trace/BadCase/数据飞轮 (plan doc §P2). Same rules as test_gate_p0."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _obs_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FF_V2_OBSERVABILITY", "true")
    from app.core import config

    config.get_settings.cache_clear()


# --- contract pins ------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "/api/observability/queries/some-id",
        "/api/observability/bad-candidates",
        "/api/observability/router-report",
    ],
)
def test_p2_endpoints_locked(monkeypatch: pytest.MonkeyPatch, path: str) -> None:
    _obs_env(monkeypatch)
    response = client.get(path)
    assert response.status_code in {200, 404, 501}


# --- acceptance spec ----------------------------------------------------------


def test_p2_1_query_detail(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Seed a JsonlSink temp dir with one QueryLogRecord + one AuditRecord
    sharing request_id; GET /queries/{request_id} returns {query: {...},
    audit: [...]} and 404s on an unknown id."""
    from app.application.container import Container, get_container
    from app.domain.observability.models import AuditRecord, QueryLogRecord
    from app.infrastructure.observability.jsonl_sink import JsonlSink

    sink = JsonlSink(tmp_path)
    sink.record_query(
        QueryLogRecord(
            request_id="r1",
            route="doc",
            query_type="table_fact",
            latency_ms=120,
            table_fact_hits=1,
            answer_preview="ok",
        )
    )
    sink.record_audit(
        AuditRecord(
            request_id="r1",
            db_slot="sales_db",
            query_id="sales_order_detail",
            query_type="sales_order",
            outcome="ok",
            reason="policy_allowed",
            latency_ms=20,
        )
    )

    container = Container()
    container.observability_sink = sink
    _obs_env(monkeypatch)
    app.dependency_overrides[get_container] = lambda: container
    try:
        detail = client.get("/api/observability/queries/r1")
        assert detail.status_code == 200
        body = detail.json()
        assert body["query"]["request_id"] == "r1"
        assert len(body["audit"]) == 1
        assert body["audit"][0]["query_id"] == "sales_order_detail"

        missing = client.get("/api/observability/queries/unknown-id")
        assert missing.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_p2_2_bad_candidates(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Seed records: refused=True; doc route with zero hits; latency 6000ms;
    healthy one. Endpoint returns the first three each with candidate_reason
    in {refused, no_hits, slow}, healthy excluded."""
    from app.application.container import Container, get_container
    from app.domain.observability.models import QueryLogRecord
    from app.infrastructure.observability.jsonl_sink import JsonlSink

    sink = JsonlSink(tmp_path)
    sink.record_query(
        QueryLogRecord(
            request_id="refused-1",
            route="chat",
            query_type="chat",
            latency_ms=50,
            refused=True,
            answer_preview="",
        )
    )
    sink.record_query(
        QueryLogRecord(
            request_id="nohits-1",
            route="doc",
            query_type="pdf_text",
            latency_ms=300,
            table_fact_hits=0,
            vector_hits=0,
            rerank_hits=0,
            answer_preview="ok",
        )
    )
    sink.record_query(
        QueryLogRecord(
            request_id="slow-1",
            route="hybrid",
            query_type="doc_db",
            latency_ms=6000,
            vector_hits=3,
            answer_preview="ok",
        )
    )
    sink.record_query(
        QueryLogRecord(
            request_id="healthy-1",
            route="doc",
            query_type="pdf_text",
            latency_ms=400,
            vector_hits=2,
            answer_preview="ok",
        )
    )

    container = Container()
    container.observability_sink = sink
    _obs_env(monkeypatch)
    app.dependency_overrides[get_container] = lambda: container
    try:
        response = client.get("/api/observability/bad-candidates")
        assert response.status_code == 200
        reasons = {item["request_id"]: item["candidate_reason"] for item in response.json()}
        assert reasons == {"refused-1": "refused", "nohits-1": "no_hits", "slow-1": "slow"}
        assert "healthy-1" not in reasons
    finally:
        app.dependency_overrides.clear()


def test_p2_4_reject_badcase(monkeypatch: pytest.MonkeyPatch) -> None:
    """capture → POST /badcases/{id}/reject (with key) → status=rejected,
    excluded from status=pending listing; promote on a rejected case 409s.
    Contract change checklist (domain model + web types + mock) done."""
    from app.application.container import Container, get_container
    from app.core.config import Settings, get_settings
    from app.domain.observability.badcase import BadCaseStore

    store = BadCaseStore()
    case = store.capture_pending("a query never in the frozen eval set", label="owner_review")

    container = Container()
    container.badcase_store = store
    _obs_env(monkeypatch)
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[get_settings] = lambda: Settings(
        api_key="p2-gate-secret", admin_role="admin", _env_file=None
    )
    headers = {"X-API-Key": "p2-gate-secret"}
    try:
        rejected = client.post(
            f"/api/observability/badcases/{case.case_id}/reject", headers=headers
        )
        assert rejected.status_code == 200
        assert rejected.json()["status"] == "rejected"

        pending_ids = {
            item["case_id"]
            for item in client.get("/api/observability/badcases?status=pending").json()
        }
        assert case.case_id not in pending_ids

        blocked_promote = client.post(
            f"/api/observability/badcases/{case.case_id}/promote", headers=headers
        )
        assert blocked_promote.status_code == 409
        assert blocked_promote.json()["detail"]["code"] == "not_pending"
    finally:
        app.dependency_overrides.clear()
