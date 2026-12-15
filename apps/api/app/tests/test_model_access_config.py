"""Model administration configuration must be explicit and cannot grant egress."""

import os
from pathlib import Path

import yaml
from dotenv import dotenv_values

from app.core.config import FeatureFlags, Settings
from app.domain.authorization.capabilities import capabilities_for_roles, is_registered_capability
from app.tests._configuration_surface_fixtures import configuration_surface_path


def test_model_flags_are_default_off_and_mirrors_match(monkeypatch):
    for key in os.environ:
        if key.startswith("FF_V2_"):
            monkeypatch.delenv(key)
    names = (
        "model_access_v1",
        "cloud_catalog_metadata_v1",
        "model_environment_sync_v1",
        "network_modes_v1",
        "conversation_model_selection",
        "web_search_v1",
    )
    flags = FeatureFlags(_env_file=None)
    assert all(getattr(flags, name) is False for name in names)
    assert FeatureFlags(_env_file=None, model_access_v1=True).model_access_v1
    root = Path(__file__).resolve().parents[4]
    for suffix, config in ((".example", "example"), ("", "local")):
        environment = configuration_surface_path(root, f".env{suffix}")
        if not environment.exists():
            continue
        values = dotenv_values(environment)
        lines = environment.read_text(encoding="utf-8").splitlines()
        mirror = yaml.safe_load(
            (
                configuration_surface_path(root, f"apps/api/config/application.{config}.yaml")
            ).read_text(encoding="utf-8")
        )
        for name in names:
            key = "FF_V2_" + name.upper()
            assert values[key] in {"true", "false"}
            assert mirror["feature_flags"][name] == (values[key] == "true")
            index = next(i for i, line in enumerate(lines) if line.startswith(key + "="))
            assert lines[index - 1].startswith("#")
            assert any("\u4e00" <= char <= "\u9fff" for char in lines[index - 1])
            if suffix:
                assert values[key] == "false"
        if suffix:
            assert not values["MODEL_ACCESS_ENCRYPTION_KEY"]
            assert values["MODEL_ACCESS_DESTINATIONS"] == "[]"


def test_model_capabilities_do_not_implicitly_grant_existing_roles():
    capabilities = {
        "model_access.read",
        "model_access.manage",
        "model_access.publish",
        "network.external_model.use",
        "network.web_search.use",
        "network.egress_grant.manage",
    }
    assert all(is_registered_capability(key) for key in capabilities)
    for role in ("admin", "super_admin", "user"):
        assert capabilities.isdisjoint(capabilities_for_roles((role,)))
    for role in ("viewer", "analyst"):
        assert capabilities & capabilities_for_roles((role,)) == {"network.external_model.use"}


def test_model_master_key_is_not_in_settings_serialization():
    settings = Settings(_env_file=None, model_access_encryption_key="synthetic-not-a-real-key")
    assert "synthetic-not-a-real-key" not in str(settings)
    assert "model_access_encryption_key" not in settings.model_dump()
