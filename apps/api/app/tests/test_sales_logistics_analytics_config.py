from __future__ import annotations

from pathlib import Path

import yaml

from app.core.config import FeatureFlags
from app.tests._configuration_surface_fixtures import (
    local_application_config,
    local_environment_text,
)

_ENV = "FF_V2_SALES_LOGISTICS_ANALYTICS_V1"
_FIELD = "sales_logistics_analytics_v1"


def test_sales_logistics_analytics_defaults_off_and_env_enables(monkeypatch) -> None:
    monkeypatch.delenv(_ENV, raising=False)
    assert FeatureFlags(_env_file=None).sales_logistics_analytics_v1 is False

    monkeypatch.setenv(_ENV, "true")
    assert FeatureFlags(_env_file=None).sales_logistics_analytics_v1 is True


def test_sales_logistics_analytics_configuration_surfaces_are_auditable() -> None:
    root = Path(__file__).resolve().parents[4]
    example_text = (root / ".env.example").read_text(encoding="utf-8")
    runtime_text = local_environment_text(root)
    local_yaml = local_application_config(root)
    example_yaml = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )

    assert f"{_ENV}=false" in example_text
    assert example_yaml["feature_flags"][_FIELD] is False
    if runtime_text is not None:
        assert f"{_ENV}=true" in runtime_text
    if local_yaml is not None:
        assert local_yaml["feature_flags"][_FIELD] is True

    example_comment = example_text.split(f"{_ENV}=false", 1)[0].splitlines()[-1]
    assert all(
        token in example_comment
        for token in ("QuerySpec", "ScopeGrant", "DataProfile", "关闭", "不跨 Profile")
    )
