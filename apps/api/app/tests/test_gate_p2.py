"""P2 gate — Trace/BadCase/数据飞轮 (plan doc §P2). Same rules as test_gate_p0."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _obs_env(monkeypatch: pytest.MonkeyPatch, *, authorized: bool = False) -> None:
    monkeypatch.setenv("FF_V2_OBSERVABILITY", "true")
    from app.core import config

    config.get_settings.cache_clear()
    if authorized:
        from app.api.observability import (
            require_audit_read,
            require_badcase_manage,
            require_badcase_read,
        )
        from app.application.access.effective_capability_service import AuthorizationContext
        from app.domain.authorization.capabilities import (
            AUDIT_READ_CAPABILITY,
            BADCASE_MANAGE_CAPABILITY,
            BADCASE_READ_CAPABILITY,
        )
        from app.domain.identity.models import UserStatus

        actor = AuthorizationContext(
            actor_id="audit-admin",
            actor_username="audit-admin",
            user_status=UserStatus.ACTIVE,
            role_keys=("admin",),
            capability_keys=frozenset(
                {
                    AUDIT_READ_CAPABILITY,
                    BADCASE_READ_CAPABILITY,
                    BADCASE_MANAGE_CAPABILITY,
                }
            ),
            authorization_revision=3,
        )
        app.dependency_overrides[require_audit_read] = lambda: actor
        app.dependency_overrides[require_badcase_read] = lambda: actor
        app.dependency_overrides[require_badcase_manage] = lambda: actor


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
    assert response.status_code == 401


# --- acceptance spec ----------------------------------------------------------


def test_p2_1_query_detail(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Seed a JsonlSink temp dir with one QueryLogRecord + one AuditRecord
    sharing request_id; GET /queries/{request_id} returns {query: {...},
    audit: [...]} and 404s on an unknown id."""
    from app.application.bootstrap.container import Container, get_container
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
    _obs_env(monkeypatch, authorized=True)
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
    from app.application.bootstrap.container import Container, get_container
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
    _obs_env(monkeypatch, authorized=True)
    app.dependency_overrides[get_container] = lambda: container
    try:
        response = client.get("/api/observability/bad-candidates")
        assert response.status_code == 200
        reasons = {item["request_id"]: item["candidate_reason"] for item in response.json()}
        assert reasons == {"refused-1": "refused", "nohits-1": "no_hits", "slow-1": "slow"}
        assert "healthy-1" not in reasons
    finally:
        app.dependency_overrides.clear()


def test_p2_2_bad_candidate_capture_to_queue(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.application.bootstrap.container import Container, get_container
    from app.core.config import Settings, get_settings
    from app.domain.observability.badcase import BadCaseStore
    from app.domain.observability.models import QueryLogRecord
    from app.infrastructure.observability.jsonl_sink import JsonlSink

    sink = JsonlSink(tmp_path)
    sink.record_query(
        QueryLogRecord(
            request_id="candidate-r1",
            route="clarify",
            query_type="chat",
            kb_id="kb1",
            latency_ms=80,
            refused=True,
            reason_codes=["missing_subject"],
            standalone_query="你好啊",
            answer_preview="需要更多信息才能回答",
        )
    )
    sink.record_query(
        QueryLogRecord(
            request_id="healthy-r1",
            route="doc",
            query_type="pdf_text",
            latency_ms=120,
            vector_hits=2,
            standalone_query="碳纤维报告有哪些内容？",
            answer_preview="ok",
        )
    )

    container = Container()
    container.observability_sink = sink
    container.badcase_store = BadCaseStore()
    _obs_env(monkeypatch, authorized=True)
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[get_settings] = lambda: Settings(
        api_key="p2-gate-secret", admin_role="admin", _env_file=None
    )
    headers = {"X-API-Key": "p2-gate-secret"}
    body = {
        "label": "context_resolution",
        "target_module": "context_resolution",
        "expected_answer": "",
        "note": "greeting should not clarify",
    }
    try:
        captured = client.post(
            "/api/observability/bad-candidates/candidate-r1/capture",
            headers=headers,
            json=body,
        )
        assert captured.status_code == 200
        record = captured.json()
        assert record["query"] == "你好啊"
        assert record["label"] == "context_resolution"
        assert record["metadata"]["source_request_id"] == "candidate-r1"
        assert record["metadata"]["candidate_reason"] == "refused"
        assert record["metadata"]["target_module"] == "context_resolution"
        assert record["metadata"]["review_note"] == "greeting should not clarify"

        duplicated = client.post(
            "/api/observability/bad-candidates/candidate-r1/capture",
            headers=headers,
            json=body,
        )
        assert duplicated.status_code == 200
        assert duplicated.json()["case_id"] == record["case_id"]
        assert len(container.badcase_store.list(status="pending")) == 1

        not_candidate = client.post(
            "/api/observability/bad-candidates/healthy-r1/capture",
            headers=headers,
            json=body,
        )
        assert not_candidate.status_code == 409
        assert not_candidate.json()["detail"]["code"] == "not_candidate"

        unknown = client.post(
            "/api/observability/bad-candidates/unknown-r1/capture",
            headers=headers,
            json=body,
        )
        assert unknown.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_p2_2_badcase_review_patch_and_terminal_status(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.application.bootstrap.container import Container, get_container
    from app.core.config import Settings, get_settings
    from app.domain.observability.badcase import BadCaseStore

    store = BadCaseStore()
    case = store.capture_pending("a query never in the frozen eval set", label="unlabeled")
    container = Container()
    container.badcase_store = store
    _obs_env(monkeypatch, authorized=True)
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[get_settings] = lambda: Settings(
        api_key="p2-gate-secret", admin_role="admin", _env_file=None
    )
    headers = {"X-API-Key": "p2-gate-secret"}
    try:
        reviewed = client.patch(
            f"/api/observability/badcases/{case.case_id}/review",
            headers=headers,
            json={
                "label": "retrieval_no_hits",
                "target_module": "retrieval",
                "expected_answer": "应该返回知识库证据",
                "note": "manual review",
            },
        )
        assert reviewed.status_code == 200
        body = reviewed.json()
        assert body["label"] == "retrieval_no_hits"
        assert body["metadata"]["target_module"] == "retrieval"
        assert body["metadata"]["expected_answer"] == "应该返回知识库证据"

        rejected = client.post(
            f"/api/observability/badcases/{case.case_id}/reject", headers=headers
        )
        assert rejected.status_code == 200

        conflict = client.patch(
            f"/api/observability/badcases/{case.case_id}/review",
            headers=headers,
            json={"note": "too late"},
        )
        assert conflict.status_code == 409
        assert conflict.json()["detail"]["code"] == "not_pending"
    finally:
        app.dependency_overrides.clear()


def test_legacy_badcase_list_redacts_governed_review_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from datetime import UTC, datetime

    from app.application.bootstrap.container import Container, get_container
    from app.domain.observability.badcase import BadCaseStore
    from app.domain.observability.badcase_review_link import (
        BADCASE_REVIEW_METADATA_KEY,
        BadCaseReviewLinkV1,
    )

    store = BadCaseStore()
    case = store.capture_pending(
        "受治理复核不应泄漏 reviewer",
        metadata={"source_request_id": "request-legacy-redaction"},
    )
    now = datetime(2026, 8, 11, 8, 0, tzinfo=UTC)
    store.save_governed_review(
        case.case_id,
        review=BadCaseReviewLinkV1(
            case_id=case.case_id,
            request_id="request-legacy-redaction",
            revision=1,
            label="reviewed",
            target_module="retrieval",
            reviewer_actor_id="private-admin-actor",
            created_at=now,
            updated_at=now,
        ),
        expected_revision=None,
    )
    container = Container()
    container.badcase_store = store
    _obs_env(monkeypatch, authorized=True)
    app.dependency_overrides[get_container] = lambda: container
    try:
        response = client.get("/api/observability/badcases?status=pending")

        assert response.status_code == 200
        body = next(item for item in response.json() if item["case_id"] == case.case_id)
        assert BADCASE_REVIEW_METADATA_KEY not in body["metadata"]
        assert "private-admin-actor" not in str(body)
        assert body["metadata"]["target_module"] == "retrieval"
    finally:
        app.dependency_overrides.clear()


def test_p2_4_reject_badcase(monkeypatch: pytest.MonkeyPatch) -> None:
    """capture → POST /badcases/{id}/reject (with key) → status=rejected,
    excluded from status=pending listing; promote on a rejected case 409s.
    Contract change checklist (domain model + web types + mock) done."""
    from app.application.bootstrap.container import Container, get_container
    from app.core.config import Settings, get_settings
    from app.domain.observability.badcase import BadCaseStore

    store = BadCaseStore()
    case = store.capture_pending("a query never in the frozen eval set", label="owner_review")

    container = Container()
    container.badcase_store = store
    _obs_env(monkeypatch, authorized=True)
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
