"""Administrator-only API tests for OperationReview v1."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.auth import get_identity_service
from app.application.access.effective_capability_service import (
    AuthorizationContext,
    CapabilityDenied,
)
from app.api.operations import get_operation_review_service, router
from app.application.observability.operation_snapshot_service import OperationSnapshotNotFound
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.authorization.capabilities import capabilities_for_roles
from app.domain.identity.models import IdentityPrincipal, UserRole, UserStatus
from app.domain.observability.operation_review import OperationReviewV1

NOW = datetime(2026, 8, 21, 10, 0, tzinfo=UTC)


class _IdentityService:
    def __init__(self, principal: IdentityPrincipal | None) -> None:
        self.principal = principal
        self.authorization = _Authorization()

    def authenticate(self, _token: str | None) -> IdentityPrincipal | None:
        return self.principal


class _Authorization:
    def resolve(self, principal: IdentityPrincipal) -> AuthorizationContext:
        role_keys = (principal.role.value,)
        return AuthorizationContext(
            actor_id=principal.user_id,
            actor_username=principal.username,
            user_status=principal.status,
            role_keys=role_keys,
            capability_keys=(
                capabilities_for_roles(role_keys)
                if principal.status is UserStatus.ACTIVE
                else frozenset()
            ),
            authorization_revision=1,
            credential_kind=principal.credential_kind,
        )

    def require(self, context: AuthorizationContext, capability: str) -> AuthorizationContext:
        if context.has_capability(capability):
            return context
        raise CapabilityDenied((capability,))


class _Service:
    def __init__(self, result: OperationReviewV1 | None = None, error: Exception | None = None):
        self.result = result
        self.error = error
        self.calls = 0

    def detail(self, _request_id: str) -> OperationReviewV1:
        self.calls += 1
        if self.error is not None:
            raise self.error
        assert self.result is not None
        return self.result


def _principal(role: UserRole) -> IdentityPrincipal:
    return IdentityPrincipal(
        user_id=f"{role.value}-1",
        username=role.value,
        display_name=role.value.title(),
        email=None,
        department=None,
        role=role,
        must_change_password=False,
        session_id=f"session-{role.value}",
        expires_at=NOW + timedelta(minutes=5),
    )


def _review() -> OperationReviewV1:
    return OperationReviewV1.model_validate(
        {
            "request_id": "req-1",
            "generated_at": NOW,
            "query": {
                "route": "hybrid",
                "query_type": "business_lookup",
                "latency_ms": 12,
                "disposition": "proceed",
                "terminal_stage": "delivery",
                "refused": False,
                "execution_invoked": True,
                "retrieval_invoked": True,
            },
            "comparison": {
                "verdict": "partial",
                "rows": [
                    {
                        "layer": layer,
                        "actual_status": "not_recorded",
                        "actual_authority": "none",
                        "assessment": "missing",
                        "metric_count": 0,
                        "artifact_count": 0,
                    }
                    for layer in ("query_routing", "execution", "evidence", "analysis", "delivery")
                ],
            },
            "quality": {
                "verdict": "review",
                "checks": [
                    {
                        "check_id": check_id,
                        "label": check_id,
                        "status": "warning",
                        "detail": "需要复核",
                    }
                    for check_id in (
                        "answer_available",
                        "evidence_available",
                        "citations_available",
                        "conflict_free",
                        "audit_clean",
                        "five_layer_complete",
                    )
                ],
                "evidence_count": 0,
                "citation_count": 0,
            },
        }
    )


def _client(service: _Service, principal: IdentityPrincipal | None) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_operation_review_service] = lambda: service
    app.dependency_overrides[get_identity_service] = lambda: _IdentityService(principal)
    app.dependency_overrides[get_settings] = lambda: Settings(
        api_key="deployment-secret",
        admin_role="admin",
        _env_file=None,
    )
    app.dependency_overrides[require_flag("ui")] = lambda: None
    app.dependency_overrides[require_flag("observability")] = lambda: None
    return TestClient(app)


def test_admin_receives_typed_operation_review() -> None:
    service = _Service(_review())
    response = _client(service, _principal(UserRole.ADMIN)).get(
        "/api/admin/operations/requests/req-1/review"
    )

    assert response.status_code == 200
    assert response.json()["schema_version"] == "operation-review.v1"
    assert len(response.json()["comparison"]["rows"]) == 5
    assert service.calls == 1


def test_operation_review_requires_real_admin_session() -> None:
    for principal, expected in ((None, 401), (_principal(UserRole.VIEWER), 403)):
        service = _Service(_review())
        response = _client(service, principal).get("/api/admin/operations/requests/req-1/review")
        assert response.status_code == expected
        assert service.calls == 0


def test_unknown_review_returns_safe_404() -> None:
    service = _Service(error=OperationSnapshotNotFound("SECRET_REQUEST"))
    response = _client(service, _principal(UserRole.ADMIN)).get(
        "/api/admin/operations/requests/missing/review"
    )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "operation_review_not_found"
    assert "SECRET_REQUEST" not in response.text


def test_main_registers_operation_review_route() -> None:
    from app.main import create_app

    assert "/api/admin/operations/requests/{request_id}/review" in create_app().openapi()["paths"]
