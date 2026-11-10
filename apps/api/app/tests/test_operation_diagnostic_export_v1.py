from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.auth import get_identity_service
from app.api.console import router
from app.application.bootstrap.container import get_container
from app.application.observability.operation_snapshot_service import OperationSnapshotNotFound
from app.core.config import Settings, get_settings
from app.domain.identity.models import UserRole
from app.domain.observability.operation_snapshot import SafeArtifactRefV1
from app.tests.test_operation_snapshot_api_v1 import (
    _IdentityService,
    _principal,
    _snapshot,
    _StubService,
)


def client(monkeypatch, *, role=UserRole.ADMIN, enabled=True, audit_fails=False, missing=False):
    app = FastAPI()
    app.include_router(router)
    snapshot = _snapshot()
    snapshot = snapshot.model_copy(
        update={
            "query": "SECRET_QUERY",
            "answer": "SECRET_ANSWER",
            "stages": (
                snapshot.stages[0].model_copy(
                    update={
                        "artifact_refs": (
                            SafeArtifactRefV1(
                                artifact_type="query_envelope", artifact_id="private-identity"
                            ),
                        ),
                        "attributes": {"prompt": "SECRET_PROMPT"},
                    }
                ),
                *snapshot.stages[1:],
            ),
        }
    )
    service = _StubService(
        snapshot, error=OperationSnapshotNotFound("missing") if missing else None
    )
    audit = []

    def record(**kwargs):
        if audit_fails:
            raise OSError("private-storage-path-and-secret")
        audit.append(kwargs)

    identity = _IdentityService(_principal(role) if role else None)
    identity.store = SimpleNamespace(record_activity=record)
    monkeypatch.setenv("FF_V2_UI", "true")
    monkeypatch.setenv("FF_V2_OPERATION_SNAPSHOT_EXPORT_V1", str(enabled).lower())
    settings = Settings(_env_file=None, api_key="deployment-secret")
    app.dependency_overrides[get_identity_service] = lambda: identity
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_container] = lambda: SimpleNamespace(
        operation_snapshot_service=service
    )
    return TestClient(app), audit, service


PAYLOAD = {"kind": "operation_snapshot", "fmt": "json", "requestId": "req-1"}


def test_export_is_allowlisted_json_and_durably_audited(monkeypatch):
    http, audit, service = client(monkeypatch)
    response = http.post("/api/admin/exports", json=PAYLOAD)
    assert response.status_code == 200
    value = response.json()
    assert value["schema_version"] == "operation-diagnostic-export.v1"
    assert value["runtime"]["configuration_version"] is None
    assert value["stages"][1]["duration_ms"] is None
    assert "SECRET" not in response.text and "private-identity" not in response.text
    assert all(
        set(s) == {"layer", "status", "duration_ms", "metrics", "reason_codes"}
        for s in value["stages"]
    )
    assert "audit_summary" not in value and response.headers["cache-control"] == "no-store"
    assert len(audit) == service.calls == 1 and audit[0]["metadata"]["request_id"] == "req-1"
    assert "SECRET" not in str(audit)


@pytest.mark.parametrize(
    "options,status",
    [
        ({"enabled": False}, 503),
        ({"role": None}, 401),
        ({"role": UserRole.VIEWER}, 403),
        ({"audit_fails": True}, 503),
        ({"missing": True}, 404),
    ],
)
def test_disabled_unauthorized_missing_or_unaudited_exports_fail_closed(
    monkeypatch, options, status
):
    http, audit, _ = client(monkeypatch, **options)
    response = http.post("/api/admin/exports", json=PAYLOAD)
    assert response.status_code == status
    assert "SECRET" not in response.text and "private-storage" not in response.text
    assert not audit


def test_deployment_key_cannot_read_diagnostic_and_unknown_shape_is_rejected(monkeypatch):
    http, audit, service = client(monkeypatch, role=None)
    assert (
        http.post(
            "/api/admin/exports", json=PAYLOAD, headers={"X-API-Key": "deployment-secret"}
        ).status_code
        == 403
    )
    assert service.calls == 0 and not audit
    http, _, _ = client(monkeypatch)
    for payload in (
        {**PAYLOAD, "fmt": "csv"},
        {"kind": "operation_snapshot"},
        {**PAYLOAD, "requestId": "../private"},
        {**PAYLOAD, "query": "private"},
        {**PAYLOAD, "limit": 500},
    ):
        assert http.post("/api/admin/exports", json=payload).status_code == 422
    assert (
        http.post(
            "/api/admin/exports", json=PAYLOAD, headers={"Origin": "https://untrusted.invalid"}
        ).status_code
        == 403
    )
