from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from app.core.config import FeatureFlags
from app.core.app_config import load_app_config
from app.tests._configuration_surface_fixtures import configuration_surface_path


def test_resource_authorization_runtime_mode_accepts_all_declared_modes() -> None:
    for mode in ("legacy", "shadow", "enforce"):
        flags = FeatureFlags(
            _env_file=None,
            resource_authorization_v2=True,
            resource_authorization_runtime_mode=mode,
        )
        assert flags.resource_authorization_runtime_mode == mode


def test_resource_authorization_runtime_mode_rejects_unknown_mode() -> None:
    with pytest.raises(ValidationError, match="resource_authorization_runtime_mode"):
        FeatureFlags(
            _env_file=None,
            resource_authorization_v2=True,
            resource_authorization_runtime_mode="automatic",
        )


@pytest.mark.parametrize("mode", ("shadow", "enforce"))
def test_nonlegacy_resource_authorization_mode_requires_v2_control_plane(mode: str) -> None:
    with pytest.raises(ValidationError, match="requires FF_V2_RESOURCE_AUTHORIZATION_V2=true"):
        FeatureFlags(
            _env_file=None,
            resource_authorization_v2=False,
            resource_authorization_runtime_mode=mode,
        )


def test_runtime_mode_configuration_surfaces_are_safe_and_synchronized() -> None:
    root = Path(__file__).resolve().parents[4]
    example_env = (root / ".env.example").read_text(encoding="utf-8")
    local_env = (configuration_surface_path(root, ".env")).read_text(encoding="utf-8")
    example_yaml = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )
    local_yaml = yaml.safe_load(
        (configuration_surface_path(root, "apps/api/config/application.local.yaml")).read_text(
            encoding="utf-8"
        )
    )

    assert "FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE=legacy" in example_env
    assert "FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE=enforce" in local_env
    assert example_yaml["resource_authorization_runtime"]["mode"] == "legacy"
    assert local_yaml["resource_authorization_runtime"]["mode"] == "enforce"
    assert example_yaml["feature_flags"]["resource_authorization_runtime_mode"] == "legacy"
    assert local_yaml["feature_flags"]["resource_authorization_runtime_mode"] == "enforce"


def test_application_yaml_accepts_the_runtime_mode_audit_mirror() -> None:
    root = Path(__file__).resolve().parents[4]
    config = load_app_config(
        configuration_surface_path(root, "apps/api/config/application.local.yaml")
    )

    assert config.feature_flags["resource_authorization_runtime_mode"] == "enforce"
