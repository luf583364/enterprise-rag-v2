from fastapi.testclient import TestClient

from app.application.container import Container, get_container
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.main import app

client = TestClient(app)

_SECRET = "admin-secret"


def test_admin_requires_flag_then_api_key():
    # flag off → 503 (feature disabled), regardless of key.
    assert client.get("/api/admin/kb").status_code == 503

    container = Container()
    _enable_admin(container, api_key=_SECRET)
    try:
        assert client.get("/api/admin/kb").status_code == 401  # flag on, no key
        assert client.get("/api/admin/kb", headers={"X-API-Key": "wrong"}).status_code == 401
        ok = client.get("/api/admin/kb", headers={"X-API-Key": _SECRET})
        assert ok.status_code == 200
        assert ok.json() == []
    finally:
        app.dependency_overrides.clear()


def test_admin_kb_create_list_and_files_roundtrip():
    container = Container()
    _enable_admin(container, api_key=_SECRET)
    headers = {"X-API-Key": _SECRET}
    try:
        created = client.post(
            "/api/admin/kb", json={"kb_id": "kb1", "name": "KB One"}, headers=headers
        )
        assert created.status_code == 201
        assert created.json()["kb_id"] == "kb1"

        kbs = client.get("/api/admin/kb", headers=headers).json()
        assert [kb["kb_id"] for kb in kbs] == ["kb1"]

        files = client.get("/api/admin/kb/kb1/files", headers=headers)
        assert files.status_code == 200
        assert files.json() == []

        assert client.get("/api/admin/kb/missing/files", headers=headers).status_code == 404

        summary = client.get("/api/admin/summary", headers=headers).json()
        assert summary["kb_count"] == 1
    finally:
        app.dependency_overrides.clear()


def test_admin_unimplemented_mutations_return_501():
    container = Container()
    _enable_admin(container, api_key=_SECRET)
    headers = {"X-API-Key": _SECRET}
    try:
        assert client.delete("/api/admin/kb/kb1", headers=headers).status_code == 501
        assert client.post("/api/admin/files/f1/reprocess", headers=headers).status_code == 501
        assert client.post("/api/admin/vector/clear", headers=headers).status_code == 501
    finally:
        app.dependency_overrides.clear()


def _enable_admin(container: Container, *, api_key: str) -> None:
    app.dependency_overrides[require_flag("ui")] = lambda: None
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[get_settings] = lambda: Settings(
        api_key=api_key, admin_role="admin", _env_file=None
    )
