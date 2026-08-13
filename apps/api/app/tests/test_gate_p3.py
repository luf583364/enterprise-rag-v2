"""P3 gate — read-only release listing after evaluation retirement."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
API_KEY_HEADERS = {"X-API-Key": "test-key-123456"}


def _admin_env(monkeypatch) -> None:
    monkeypatch.setenv("FF_V2_UI", "true")
    monkeypatch.setenv("API_KEY", "test-key-123456")
    from app.core import config

    config.get_settings.cache_clear()


def test_retired_evaluation_endpoints_are_not_registered(monkeypatch) -> None:
    _admin_env(monkeypatch)
    for path in ("/api/admin/model-experiments", "/api/admin/retrieval-analysis"):
        assert client.get(path, headers=API_KEY_HEADERS).status_code == 404


def test_p3_releases_readonly(tmp_path: Path, monkeypatch) -> None:
    _admin_env(monkeypatch)
    snapshot = _load_snapshot_module()
    manifest = snapshot.build_manifest(notes="gate test")
    snapshot.write_manifest(manifest, tmp_path)

    from app.core.config import Settings, get_settings

    app.dependency_overrides[get_settings] = lambda: Settings(
        api_key="test-key-123456",
        admin_role="admin",
        release_manifest_dir=str(tmp_path),
        _env_file=None,
    )
    try:
        response = client.get("/api/admin/releases", headers=API_KEY_HEADERS)
        assert response.status_code == 200
        assert response.json()[0]["releaseId"] == manifest["release_id"]
        assert client.post("/api/admin/releases", headers=API_KEY_HEADERS).status_code in {404, 405}
    finally:
        app.dependency_overrides.clear()


def _load_snapshot_module():
    path = Path(__file__).resolve().parents[4] / "scripts" / "release" / "snapshot.py"
    spec = importlib.util.spec_from_file_location("release_snapshot_gate", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
