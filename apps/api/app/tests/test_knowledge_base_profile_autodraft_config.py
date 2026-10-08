from pathlib import Path

import yaml

from app.core.config import FeatureFlags
from app.tests._configuration_surface_fixtures import configuration_surface_path


def test_profile_autodraft_defaults_off_and_accepts_explicit_enable() -> None:
    assert FeatureFlags(_env_file=None).knowledge_base_profile_autodraft is False
    assert (
        FeatureFlags(
            _env_file=None,
            knowledge_base_profile_autodraft=True,
        ).knowledge_base_profile_autodraft
        is True
    )


def test_profile_autodraft_configuration_surfaces_are_synchronized() -> None:
    root = Path(__file__).resolve().parents[4]
    env_example = (root / ".env.example").read_text(encoding="utf-8")
    local = yaml.safe_load(
        (configuration_surface_path(root, "apps/api/config/application.local.yaml")).read_text(
            encoding="utf-8"
        )
    )
    example = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )

    assert "FF_V2_KNOWLEDGE_BASE_PROFILE_AUTODRAFT=false" in env_example
    assert local["feature_flags"]["knowledge_base_profile_autodraft"] is True
    assert example["feature_flags"]["knowledge_base_profile_autodraft"] is False
