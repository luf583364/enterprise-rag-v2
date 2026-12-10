"""CI needs neither a developer's deployment profile nor its secrets."""

from pathlib import Path

import pytest

from app.core import app_config, config
from app.tests._configuration_surface_fixtures import (
    _profile,
    configuration_surface_path,
    local_application_config,
    local_environment_text,
)


def test_enabled_configuration_surface_never_reads_private_runtime_files(monkeypatch):
    root = Path(__file__).resolve().parents[4]
    forbidden = {root / ".env", root / "apps/api/config/application.local.yaml"}
    original_read = Path.read_text

    def guarded_read(path, *args, **kwargs):
        assert path not in forbidden, "a configuration test accessed private deployment data"
        return original_read(path, *args, **kwargs)

    _profile.cache_clear()
    monkeypatch.setattr(Path, "read_text", guarded_read)
    text = local_environment_text(root)
    mirror = local_application_config(root)
    assert "FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE=enforce" in text
    assert mirror["feature_flags"]["resource_authorization_v2"] is True
    assert mirror["feature_flags"]["resource_authorization_runtime_mode"] == "enforce"
    assert mirror["feature_flags"]["multi_goal_execution_v1"] is True
    assert mirror["feature_flags"]["sales_provider_v1"] is True
    assert "FF_V2_SALES_PROVIDER_V1=true" in text
    assert mirror["feature_flags"]["governed_logistics_reports_v1"] is False
    assert configuration_surface_path(root, ".env").parent != root
    assert (
        configuration_surface_path(root, "apps/api/config/application.local.yaml") not in forbidden
    )


def test_runtime_fixture_stays_default_off_and_uses_controlled_configuration():
    root = Path(__file__).resolve().parents[4]
    settings = config.get_settings()
    assert settings.app_env == "test"
    assert settings.persistence_backend == "memory"
    assert settings.flags.multi_goal_execution_v1 is False
    assert settings.flags.sales_provider_v1 is False
    assert settings.flags.resource_authorization_v2 is False
    assert settings.flags.resource_authorization_runtime_mode == "legacy"
    assert Path(config.Settings.model_config["env_file"]) != root / ".env"
    assert Path(config.FeatureFlags.model_config["env_file"]) != root / ".env"
    assert app_config._DOTENV != root / ".env"
    assert app_config._LOCAL_CONFIG != root / "apps/api/config/application.local.yaml"
    assert (
        app_config.get_app_config().feature_flags["resource_authorization_runtime_mode"] == "legacy"
    )


@pytest.mark.parametrize(
    "check_name", ["test_configuration_default_off_and_mirrors", "test_fact_partial_configuration"]
)
def test_subject_configuration_checks_without_private_files(monkeypatch, check_name):
    from app.tests import test_subject_clarification

    root = Path(__file__).resolve().parents[4]
    forbidden = {root / ".env", root / "apps/api/config/application.local.yaml"}
    original_read = Path.read_text

    def guarded_read(path, *args, **kwargs):
        if path in forbidden:
            raise FileNotFoundError("private deployment configuration is unavailable in CI")
        return original_read(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", guarded_read)
    getattr(test_subject_clarification, check_name)(monkeypatch)
