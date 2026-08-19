from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from app.application.container import validate_query_routing_runtime_dependencies
from app.core.config import FeatureFlags
from app.tests._configuration_surface_fixtures import (
    local_application_config,
    local_environment_text,
)

_ENV = "FF_V2_GOVERNED_REPORT_NARRATIVES_V1"
_FIELD = "governed_report_narratives_v1"


def test_governed_report_narratives_defaults_off_and_env_enables(monkeypatch) -> None:
    monkeypatch.delenv(_ENV, raising=False)
    assert FeatureFlags(_env_file=None).governed_report_narratives_v1 is False
    monkeypatch.setenv(_ENV, "true")
    assert FeatureFlags(_env_file=None).governed_report_narratives_v1 is True


def test_governed_report_narratives_requires_delivery_view_model() -> None:
    flags = FeatureFlags(
        _env_file=None,
        governed_report_narratives_v1=True,
        delivery_view_model_v1=False,
    )
    with pytest.raises(RuntimeError, match="delivery_view_model_v1"):
        validate_query_routing_runtime_dependencies(flags, persistence_backend="memory")


def test_governed_report_narratives_configuration_surfaces_are_auditable() -> None:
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
        # The private root .env drives the running local stack and keeps the
        # incomplete report delivery chain disabled.  application.local.yaml
        # remains an audit mirror of the intended verification configuration.
        assert f"{_ENV}=false" in runtime_text
    if local_yaml is not None:
        assert local_yaml["feature_flags"][_FIELD] is True
    comment = example_text.split(f"{_ENV}=false", 1)[0].splitlines()[-1]
    assert all(token in comment for token in ("依赖", "客户数据", "关闭"))
