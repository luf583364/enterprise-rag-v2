from pathlib import Path

from fastapi.testclient import TestClient

from app.api.skill_catalog import require_skill_catalog_reader, router
from app.core import config
from app.main import app
from app.tests._configuration_surface_fixtures import (
    local_application_config,
    local_environment_text,
)

API_KEY_HEADERS = {"X-API-Key": "test-key-123456"}


def _catalog_env(monkeypatch, *, enabled: bool) -> None:
    monkeypatch.setenv("FF_V2_SKILL_CATALOG_V1", str(enabled).lower())
    monkeypatch.setenv("API_KEY", "test-key-123456")
    config.get_settings.cache_clear()


def test_catalog_route_is_fail_closed_when_the_component_flag_is_off(monkeypatch) -> None:
    _catalog_env(monkeypatch, enabled=False)

    response = TestClient(app).get("/api/admin/skill-catalog", headers=API_KEY_HEADERS)

    assert response.status_code == 503
    assert "FF_V2_SKILL_CATALOG_V1" in response.text
    assert "entries" not in response.text


def test_catalog_route_returns_safe_fixed_release_metadata_when_enabled(monkeypatch) -> None:
    _catalog_env(monkeypatch, enabled=True)

    response = TestClient(app).get("/api/admin/skill-catalog", headers=API_KEY_HEADERS)

    assert response.status_code == 200
    payload = response.json()
    assert payload["catalogReleaseId"] == "builtin-e0-skill-catalog"
    assert payload["revision"] == 2
    assert len(payload["entries"]) == 1
    entry = payload["entries"][0]
    assert entry["effectClass"] == "E0_READ_ONLY"
    assert entry["inputMetadataStatus"] == "reviewed_metadata_only"
    assert {
        "manifestRef",
        "toolContractRefs",
        "requiredFunctionalPermissionIds",
        "requiredExecutionCapabilityIds",
        "requiredSourceCapabilityIds",
        "scopeGrant",
    }.isdisjoint(entry)


def test_catalog_route_requires_the_registered_runtime_read_capability(monkeypatch) -> None:
    _catalog_env(monkeypatch, enabled=True)
    route = next(
        route for route in router.routes if getattr(route, "path", "") == "/api/admin/skill-catalog"
    )
    dependency_calls = {dependency.call for dependency in route.dependant.dependencies}

    assert require_skill_catalog_reader in dependency_calls
    assert TestClient(app).get("/api/admin/skill-catalog").status_code == 401


def test_skill_catalog_flag_is_mirrored_in_all_configuration_surfaces() -> None:
    repo = Path(__file__).resolve().parents[4]
    assert "FF_V2_SKILL_CATALOG_V1=false" in (repo / ".env.example").read_text(encoding="utf-8")
    assert "skill_catalog_v1: false" in (
        repo / "apps/api/config/application.example.yaml"
    ).read_text(encoding="utf-8")

    runtime = local_environment_text(repo)
    local = local_application_config(repo)
    if runtime is not None:
        assert "FF_V2_SKILL_CATALOG_V1=true" in runtime
    if local is not None:
        assert local["feature_flags"]["skill_catalog_v1"] is True
