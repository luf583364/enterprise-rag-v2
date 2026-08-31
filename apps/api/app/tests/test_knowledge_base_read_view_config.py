from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from app.core.config import FeatureFlags


def test_knowledge_base_read_view_defaults_off_and_requires_governed_dependencies() -> None:
    assert FeatureFlags(_env_file=None).knowledge_base_read_view is False
    with pytest.raises(ValidationError):
        FeatureFlags(_env_file=None, knowledge_base_read_view=True)

    flags = FeatureFlags(
        _env_file=None,
        knowledge_base_read_view=True,
        resource_authorization_v2=True,
        knowledge_base_release_pipeline=True,
    )
    assert flags.knowledge_base_read_view is True


def test_knowledge_base_read_view_configuration_surfaces_are_synchronized() -> None:
    root = Path(__file__).resolve().parents[4]
    env_example = (root / ".env.example").read_text(encoding="utf-8")
    local = yaml.safe_load(
        (root / "apps/api/config/application.local.yaml").read_text(encoding="utf-8")
    )
    example = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )

    assert "FF_V2_KNOWLEDGE_BASE_READ_VIEW=false" in env_example
    assert local["feature_flags"]["knowledge_base_read_view"] is True
    assert example["feature_flags"]["knowledge_base_read_view"] is False
