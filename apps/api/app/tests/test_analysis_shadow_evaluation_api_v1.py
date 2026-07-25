from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.analysis_shadow_evaluation import (
    get_analysis_shadow_evaluation_service,
    get_analysis_shadow_review_audit_sink,
    router,
)
from app.api.auth import require_admin
from app.application.analysis_shadow_evaluation_service import (
    AnalysisShadowEvaluationService,
)
from app.core.flags import require_flag
from app.domain.identity.models import IdentityPrincipal, UserRole
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_analysis_shadow_review_store import (
    SqliteAnalysisShadowReviewStore,
)
from app.infrastructure.persistence.sqlite_analysis_shadow_store import (
    SqliteAnalysisShadowComparisonStore,
)
from app.tests.test_analysis_shadow_evaluation_v1 import _record


class _AuditSink:
    def __init__(self) -> None:
        self.audits = []

    def record_audit(self, record) -> None:
        self.audits.append(record)

    def record_query(self, record) -> None:
        del record

    def record_span(self, record) -> None:
        del record


def test_admin_can_read_evaluation_and_save_revisioned_review(tmp_path) -> None:
    now = datetime(2026, 7, 25, 8, tzinfo=UTC)
    engine = make_engine(f"sqlite:///{(tmp_path / 'review-api.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    comparison_store = SqliteAnalysisShadowComparisonStore(
        sessions,
        clock=lambda: now,
    )
    comparison = _record().model_copy(
        update={
            "created_at": now - timedelta(minutes=1),
            "expires_at": now + timedelta(days=30),
        }
    )
    comparison_store.append(comparison)
    service = AnalysisShadowEvaluationService(
        comparison_store,
        SqliteAnalysisShadowReviewStore(sessions),
        clock=lambda: now,
    )
    audit = _AuditSink()
    client = _client(service, audit=audit, enabled=True)

    summary = client.get("/api/admin/analysis-shadow-evaluations/summary")
    detail = client.get(
        f"/api/admin/analysis-shadow-evaluations/{comparison.comparison_id}"
    )
    review = client.put(
        f"/api/admin/analysis-shadow-evaluations/{comparison.comparison_id}/review",
        json={
            "judgement": "worse",
            "fault_layers": ["analysis", "delivery"],
            "note": "truncated output",
            "expected_revision": None,
        },
    )

    assert summary.status_code == 200
    assert summary.json()["pending_review"] == 1
    assert detail.status_code == 200
    assert detail.json()["review_status"] == "pending"
    assert review.status_code == 200
    assert review.json()["revision"] == 1
    assert review.json()["reviewer_actor_id"] == "admin-1"
    assert len(audit.audits) == 1
    assert audit.audits[0].reason == "analysis_shadow_review_attempt"


def test_review_revision_conflict_returns_409(tmp_path) -> None:
    now = datetime(2026, 7, 25, 8, tzinfo=UTC)
    engine = make_engine(f"sqlite:///{(tmp_path / 'conflict.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    comparison_store = SqliteAnalysisShadowComparisonStore(
        sessions,
        clock=lambda: now,
    )
    comparison = _record().model_copy(
        update={
            "created_at": now - timedelta(minutes=1),
            "expires_at": now + timedelta(days=30),
        }
    )
    comparison_store.append(comparison)
    service = AnalysisShadowEvaluationService(
        comparison_store,
        SqliteAnalysisShadowReviewStore(sessions),
        clock=lambda: now,
    )
    client = _client(service, audit=_AuditSink(), enabled=True)
    path = f"/api/admin/analysis-shadow-evaluations/{comparison.comparison_id}/review"
    first = client.put(
        path,
        json={"judgement": "better", "fault_layers": [], "note": ""},
    )
    conflict = client.put(
        path,
        json={
            "judgement": "equivalent",
            "fault_layers": [],
            "note": "",
            "expected_revision": 9,
        },
    )

    assert first.status_code == 200
    assert conflict.status_code == 409


def test_disabled_review_flag_fails_before_service_access() -> None:
    client = _client(_ExplodingService(), audit=_AuditSink(), enabled=False)

    response = client.get("/api/admin/analysis-shadow-evaluations/summary")

    assert response.status_code == 503
    assert "FF_V2_ANALYSIS_SHADOW_REVIEW_V1" in response.json()["detail"]


def _client(service: object, *, audit: _AuditSink, enabled: bool) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_admin] = _admin
    app.dependency_overrides[get_analysis_shadow_evaluation_service] = lambda: service
    app.dependency_overrides[get_analysis_shadow_review_audit_sink] = lambda: audit
    if enabled:
        app.dependency_overrides[
            require_flag("analysis_shadow_review_v1")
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


class _ExplodingService:
    def summary(self) -> None:
        raise AssertionError("disabled review API touched service")
