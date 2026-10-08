from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from app.core.config import FeatureFlags
from app.tests._configuration_surface_fixtures import configuration_surface_path


def test_knowledge_base_read_view_defaults_off_and_requires_governed_dependencies() -> None:
    assert FeatureFlags(_env_file=None).knowledge_base_read_view is False
    assert FeatureFlags(_env_file=None).platform_manager_all_published_kb_read is False
    with pytest.raises(ValidationError):
        FeatureFlags(_env_file=None, knowledge_base_read_view=True)

    flags = FeatureFlags(
        _env_file=None,
        knowledge_base_read_view=True,
        resource_authorization_v2=True,
        knowledge_base_release_pipeline=True,
    )
    assert flags.knowledge_base_read_view is True


def test_platform_manager_catalog_view_defaults_off_and_is_configuration_mirrored() -> None:
    with pytest.raises(ValidationError):
        FeatureFlags(_env_file=None, platform_manager_all_published_kb_read=True)

    flags = FeatureFlags(
        _env_file=None,
        resource_authorization_v2=True,
        knowledge_base_release_pipeline=True,
        knowledge_base_read_view=True,
        platform_manager_all_published_kb_read=True,
    )
    assert flags.platform_manager_all_published_kb_read is True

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

    assert "FF_V2_PLATFORM_MANAGER_ALL_PUBLISHED_KB_READ=false" in env_example
    assert local["feature_flags"]["platform_manager_all_published_kb_read"] is True
    assert example["feature_flags"]["platform_manager_all_published_kb_read"] is False


def test_knowledge_base_read_view_configuration_surfaces_are_synchronized() -> None:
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

    assert "FF_V2_KNOWLEDGE_BASE_READ_VIEW=false" in env_example
    assert local["feature_flags"]["knowledge_base_read_view"] is True
    assert example["feature_flags"]["knowledge_base_read_view"] is False
