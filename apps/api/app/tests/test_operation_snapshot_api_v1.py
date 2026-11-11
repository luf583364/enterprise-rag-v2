"""Administrator-only API tests for OperationSnapshot v1."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.auth import get_identity_service
from app.application.access.effective_capability_service import (
    AuthorizationContext,
    CapabilityDenied,
)
from app.api.operations import get_operation_snapshot_service, router
from app.application.bootstrap.container import Container
from app.application.observability.operation_snapshot_service import (
    OperationSnapshotNotFound,
    OperationSnapshotService,
)
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.authorization.capabilities import capabilities_for_roles
from app.domain.identity.models import IdentityPrincipal, UserRole, UserStatus
from app.domain.observability.operation_snapshot import (
    AuditSummaryV1,
    AvailabilityV1,
    OperationSnapshotV1,
    OperationStageV1,
    RuntimeVersionProjectionV1,
)

NOW = datetime(2026, 8, 10, 11, 0, tzinfo=UTC)
API_KEY = "deployment-secret"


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


class _StubService:
    def __init__(
        self,
        result: OperationSnapshotV1 | None = None,
        error: Exception | None = None,
    ) -> None:
        self.result = result
        self.error = error
        self.calls = 0

    def detail(self, _request_id: str) -> OperationSnapshotV1:
        self.calls += 1
        if self.error is not None:
            raise self.error
        assert self.result is not None
        return self.result


def _snapshot(*, optional_unavailable: bool = False) -> OperationSnapshotV1:
    stages = tuple(
        OperationStageV1(
            layer=layer,
            status=("succeeded" if layer == "query_routing" else "not_recorded"),
            authority=("legacy" if layer == "query_routing" else "none"),
            source_kinds=(("query_log",) if layer == "query_routing" else ()),
            reason_codes=(
                "LEGACY_QUERY_LOG_ANCHOR" if layer == "query_routing" else "SOURCE_NOT_RECORDED",
            ),
        )
        for layer in ("query_routing", "execution", "evidence", "analysis", "delivery")
    )
    return OperationSnapshotV1(
        request_id="req-1",
        trace_id="req-1",
        generated_at=NOW,
        overall_status=("partial" if optional_unavailable else "legacy_only"),
        runtime=RuntimeVersionProjectionV1(release_id="rel-1"),
        stages=stages,
        availability=(
            AvailabilityV1(
                source_kind="query_log",
                status="available",
                reason_codes=("QUERY_LOG_AVAILABLE",),
            ),
            AvailabilityV1(
                source_kind="evidence_store",
                status=("unavailable" if optional_unavailable else "not_recorded"),
                reason_codes=(
                    "EVIDENCE_STORE_UNAVAILABLE"
                    if optional_unavailable
                    else "EVIDENCE_STORE_NOT_RECORDED",
                ),
            ),
        ),
        audit_summary=AuditSummaryV1(
            record_count=0,
            allowed_count=0,
            denied_count=0,
            failed_count=0,
            reason_codes=("AUDIT_NOT_RECORDED",),
        ),
    )


def _client(
    service: object,
    *,
    principal: IdentityPrincipal | None,
    ui_enabled: bool = True,
    observability_enabled: bool = True,
) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_operation_snapshot_service] = lambda: service
    app.dependency_overrides[get_identity_service] = lambda: _IdentityService(principal)
    app.dependency_overrides[get_settings] = lambda: Settings(
        api_key=API_KEY,
        admin_role="admin",
        _env_file=None,
    )
    if ui_enabled:
        app.dependency_overrides[require_flag("ui")] = lambda: None
    if observability_enabled:
        app.dependency_overrides[require_flag("observability")] = lambda: None
    return TestClient(app)


def test_authenticated_admin_receives_typed_snapshot() -> None:
    service = _StubService(_snapshot())
    client = _client(service, principal=_principal(UserRole.ADMIN))

    response = client.get("/api/admin/operations/requests/req-1")

    assert response.status_code == 200
    assert response.json()["schema_version"] == "operation-snapshot.v1"
    assert response.json()["request_id"] == "req-1"
    assert service.calls == 1


def test_anonymous_request_is_rejected_before_service_read() -> None:
    service = _StubService(_snapshot())
    client = _client(service, principal=None)

    response = client.get("/api/admin/operations/requests/req-1")

    assert response.status_code == 401
    assert service.calls == 0


def test_authenticated_non_admin_is_forbidden_before_service_read() -> None:
    service = _StubService(_snapshot())
    client = _client(service, principal=_principal(UserRole.VIEWER))

    response = client.get("/api/admin/operations/requests/req-1")

    assert response.status_code == 403
    assert service.calls == 0


def test_deployment_api_key_cannot_replace_admin_session() -> None:
    service = _StubService(_snapshot())
    client = _client(service, principal=None)

    response = client.get(
        "/api/admin/operations/requests/req-1",
        headers={"X-API-Key": API_KEY},
    )

    assert response.status_code == 401
    assert service.calls == 0


def test_unknown_request_returns_non_enumerating_safe_404() -> None:
    service = _StubService(error=OperationSnapshotNotFound("SECRET_REQUEST_ID"))
    client = _client(service, principal=_principal(UserRole.ADMIN))

    response = client.get("/api/admin/operations/requests/missing-request")

    assert response.status_code == 404
    assert response.json() == {
        "detail": {
            "code": "operation_snapshot_not_found",
            "message": "Operation snapshot is unavailable.",
        }
    }
    assert "SECRET_REQUEST_ID" not in response.text


def test_disabled_ui_or_observability_never_touches_service() -> None:
    for ui_enabled, observability_enabled, flag_name in (
        (False, True, "FF_V2_UI"),
        (True, False, "FF_V2_OBSERVABILITY"),
    ):
        service = _StubService(error=AssertionError("disabled route touched service"))
        client = _client(
            service,
            principal=_principal(UserRole.ADMIN),
            ui_enabled=ui_enabled,
            observability_enabled=observability_enabled,
        )

        response = client.get("/api/admin/operations/requests/req-1")

        assert response.status_code == 503
        assert flag_name in response.json()["detail"]
        assert service.calls == 0


def test_invalid_request_id_is_rejected_before_service_read() -> None:
    service = _StubService(_snapshot())
    client = _client(service, principal=_principal(UserRole.ADMIN))

    response = client.get("/api/admin/operations/requests/bad$request")

    assert response.status_code == 422
    assert service.calls == 0


def test_optional_source_absence_returns_partial_snapshot() -> None:
    service = _StubService(_snapshot(optional_unavailable=True))
    client = _client(service, principal=_principal(UserRole.ADMIN))

    response = client.get("/api/admin/operations/requests/req-1")

    assert response.status_code == 200
    assert response.json()["overall_status"] == "partial"
    assert response.json()["availability"][1]["status"] == "unavailable"


def test_main_registers_operation_snapshot_route() -> None:
    from app.main import create_app

    paths = set(create_app().openapi()["paths"])

    assert "/api/admin/operations/requests/{request_id}" in paths


def test_container_wires_read_only_operation_snapshot_service() -> None:
    container = Container()
    service = container.operation_snapshot_service

    assert isinstance(service, OperationSnapshotService)
    assert service._query_reader is container.observability_sink
    assert not any(
        hasattr(service, name)
        for name in ("answer_service", "db_service", "generator", "retrieval_service")
    )
