from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.auth import get_identity_service, require_authenticated
from app.api.chat import require_business_analytics
from app.application.data_services.business_service import BusinessAnalyticsRequest, BusinessService
from app.application.bootstrap.container import get_container
from app.application.access.effective_capability_service import (
    AuthorizationContext,
    CapabilityDenied,
)
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.authorization.capabilities import BUSINESS_ANALYTICS_CAPABILITY
from app.domain.identity.models import IdentityPrincipal, UserRole, UserStatus
from app.main import create_app
from scripts.seed_sales_smoke_db import seed_sales_smoke_db


_PROTECTED_CASES = (
    ("post", "/api/chat", {"message": "你好", "stream": False}),
    ("post", "/api/business/analytics", {"message": "本月销售额"}),
    ("get", "/api/business/analytics/capabilities", None),
    ("get", "/api/business/analytics/missing/details", None),
    ("post", "/api/business/analytics/missing/report", {}),
    ("post", "/api/workspace/route", {"message": "本月销售额"}),
    ("get", "/api/observability/queries", None),
    ("get", "/api/observability/audit", None),
    ("get", "/api/observability/router-report", None),
    ("get", "/api/observability/spans/missing", None),
    ("get", "/api/observability/evidence/missing", None),
    ("get", "/api/observability/badcases", None),
    ("post", "/api/observability/badcases/missing/reject", None),
)


@pytest.mark.parametrize(("method", "path", "payload"), _PROTECTED_CASES)
def test_protected_api_boundaries_reject_anonymous_requests(
    method: str,
    path: str,
    payload: dict[str, object] | None,
) -> None:
    app = create_app()
    _enable_target_flags(app)

    with TestClient(app) as client:
        response = client.request(method, path, json=payload)

    assert response.status_code == 401


@pytest.mark.parametrize(("method", "path", "payload"), _PROTECTED_CASES)
def test_protected_api_boundaries_reject_legacy_deployment_key_without_service_identity(
    method: str,
    path: str,
    payload: dict[str, object] | None,
) -> None:
    app = create_app()
    _enable_target_flags(app)
    app.dependency_overrides[get_settings] = lambda: Settings(
        api_key="valid-legacy-key",
        _env_file=None,
    )
    app.dependency_overrides[get_identity_service] = lambda: SimpleNamespace(
        authenticate=lambda _token: None
    )

    with TestClient(app) as client:
        response = client.request(
            method,
            path,
            json=payload,
            headers={"X-API-Key": "valid-legacy-key"},
        )

    assert response.status_code == 401


@pytest.mark.parametrize(("method", "path", "payload"), _PROTECTED_CASES)
def test_protected_api_boundaries_reject_authenticated_actor_without_capability(
    method: str,
    path: str,
    payload: dict[str, object] | None,
) -> None:
    app = create_app()
    _enable_target_flags(app)
    actor = _context()
    authorization = _StaticAuthorization(actor)
    app.dependency_overrides[require_authenticated] = _principal
    app.dependency_overrides[get_identity_service] = lambda: SimpleNamespace(
        authorization=authorization
    )

    with TestClient(app) as client:
        response = client.request(method, path, json=payload)

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "CAPABILITY_DENIED"


def test_business_detail_is_bound_to_actor_and_authorization_revision(tmp_path: Path) -> None:
    database_path = tmp_path / "sales-smoke.db"
    seed_sales_smoke_db(database_path)
    service = BusinessService(database_path=database_path)
    owner = _context(
        actor_id="owner",
        roles=("admin",),
        capabilities=frozenset({BUSINESS_ANALYTICS_CAPABILITY}),
        revision=7,
    )
    response = asyncio.run(
        service.analyze(BusinessAnalyticsRequest(message="本月销售额明细"), actor=owner)
    )
    assert response.detail is not None

    page = service.get_details(response.detail.detail_id, actor=owner)
    assert page.rows

    with pytest.raises(PermissionError, match="different actor"):
        service.get_details(
            response.detail.detail_id,
            actor=_context(
                actor_id="other",
                roles=("admin",),
                capabilities=frozenset({BUSINESS_ANALYTICS_CAPABILITY}),
                revision=7,
            ),
        )
    with pytest.raises(PermissionError, match="authorization has changed"):
        service.get_frozen_analysis(
            response.detail.detail_id,
            actor=_context(
                actor_id="owner",
                roles=("admin",),
                capabilities=frozenset({BUSINESS_ANALYTICS_CAPABILITY}),
                revision=8,
            ),
        )


def test_business_follow_up_context_is_bound_to_actor(tmp_path: Path) -> None:
    database_path = tmp_path / "sales-smoke.db"
    seed_sales_smoke_db(database_path)
    service = BusinessService(
        database_path=database_path,
        source_profile="validation_snapshot",
        source_name="validation",
    )
    owner = _context(
        actor_id="owner",
        roles=("admin",),
        capabilities=frozenset({BUSINESS_ANALYTICS_CAPABILITY}),
        revision=7,
    )
    other = _context(
        actor_id="other",
        roles=("admin",),
        capabilities=frozenset({BUSINESS_ANALYTICS_CAPABILITY}),
        revision=7,
    )

    first = asyncio.run(
        service.analyze(
            BusinessAnalyticsRequest(message="2025年12月销售额", session_id="shared"),
            actor=owner,
        )
    )
    cross_actor_follow_up = asyncio.run(
        service.analyze(
            BusinessAnalyticsRequest(message="订单数呢？", session_id="shared"),
            actor=other,
        )
    )

    assert first.result is not None
    assert cross_actor_follow_up.result is None
    assert cross_actor_follow_up.decision.reason != "context_inherited"
    assert cross_actor_follow_up.clarifications


def test_business_report_requires_report_generate_in_addition_to_analytics() -> None:
    app = create_app()
    _enable_target_flags(app)
    actor = _context(
        actor_id="analyst-without-report",
        roles=("analyst",),
        capabilities=frozenset({BUSINESS_ANALYTICS_CAPABILITY}),
    )
    app.dependency_overrides[require_business_analytics] = lambda: actor
    app.dependency_overrides[get_container] = lambda: SimpleNamespace()

    with TestClient(app) as client:
        response = client.post("/api/business/analytics/missing/report", json={})

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "CAPABILITY_DENIED"
    assert response.json()["detail"]["required_capability"] == "report.generate"


def _enable_target_flags(app) -> None:
    app.dependency_overrides[require_flag("chat_api")] = lambda: None
    app.dependency_overrides[require_flag("observability")] = lambda: None


def _principal() -> IdentityPrincipal:
    return IdentityPrincipal(
        user_id="viewer-1",
        username="viewer-1",
        display_name="Viewer",
        email=None,
        department=None,
        role=UserRole.VIEWER,
        must_change_password=False,
        session_id="session-viewer-1",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )


def _context(
    *,
    actor_id: str = "viewer-1",
    roles: tuple[str, ...] = ("viewer",),
    capabilities: frozenset[str] = frozenset(),
    revision: int = 1,
) -> AuthorizationContext:
    return AuthorizationContext(
        actor_id=actor_id,
        actor_username=actor_id,
        user_status=UserStatus.ACTIVE,
        role_keys=roles,
        capability_keys=capabilities,
        authorization_revision=revision,
    )


class _StaticAuthorization:
    def __init__(self, context: AuthorizationContext) -> None:
        self.context = context

    def resolve(self, _principal: IdentityPrincipal) -> AuthorizationContext:
        return self.context

    def require(
        self,
        context: AuthorizationContext,
        capability: str,
    ) -> AuthorizationContext:
        if capability not in context.capability_keys:
            raise CapabilityDenied((capability,))
        return context

    def require_all(
        self,
        context: AuthorizationContext,
        capabilities: tuple[str, ...],
    ) -> AuthorizationContext:
        if not all(capability in context.capability_keys for capability in capabilities):
            raise CapabilityDenied(capabilities)
        return context
