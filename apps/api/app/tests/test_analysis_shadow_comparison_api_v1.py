from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.analysis_shadow_comparison import get_analysis_shadow_service, router
from app.api.auth import require_admin
from app.application.analysis_shadow_comparison_service import (
    AnalysisShadowComparisonService,
)
from app.core.flags import require_flag
from app.domain.identity.models import IdentityPrincipal, UserRole
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_analysis_shadow_store import (
    SqliteAnalysisShadowComparisonStore,
)


def test_admin_api_exposes_real_empty_summary_page_detail_and_purge(
    tmp_path: Path,
) -> None:
    engine = make_engine(f"sqlite:///{(tmp_path / 'analysis-api.db').as_posix()}")
    init_db(engine)
    service = AnalysisShadowComparisonService(
        SqliteAnalysisShadowComparisonStore(make_session_factory(engine))
    )
    client = _client(service, enabled=True)

    summary = client.get("/api/admin/analysis-shadow-comparisons/summary")
    page = client.get(
        "/api/admin/analysis-shadow-comparisons",
        params={"page": 1, "page_size": 20},
    )
    missing = client.get("/api/admin/analysis-shadow-comparisons/missing")
    purge = client.post(
        "/api/admin/analysis-shadow-comparisons/maintenance/purge-expired"
    )

    assert summary.status_code == 200
    assert summary.json()["total"] == 0
    assert page.status_code == 200
    assert page.json()["items"] == []
    assert missing.status_code == 404
    assert purge.status_code == 200
    assert purge.json()["deleted"] == 0


def test_disabled_flag_returns_503_without_touching_analysis_store() -> None:
    client = _client(_ExplodingReadService(), enabled=False)

    response = client.get("/api/admin/analysis-shadow-comparisons/summary")

    assert response.status_code == 503
    assert "FF_V2_ANALYSIS_SHADOW_V1" in response.json()["detail"]


def _client(service: object, *, enabled: bool) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_admin] = _admin
    app.dependency_overrides[get_analysis_shadow_service] = lambda: service
    if enabled:
        app.dependency_overrides[require_flag("analysis_shadow_v1")] = lambda: None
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


class _ExplodingReadService:
    def summary(self) -> None:
        raise AssertionError("disabled API touched Analysis Shadow service")
