from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from app.application.bootstrap.container import validate_query_routing_runtime_dependencies
from app.core.config import FeatureFlags
from app.tests._configuration_surface_fixtures import (
    application_config_surfaces,
    environment_surfaces,
    local_application_config,
    local_environment_text,
)


_FIELD = "knowledge_base_semantic_routing_v1"
_ENV = "FF_V2_KNOWLEDGE_BASE_SEMANTIC_ROUTING_V1"
_DEPENDENCIES = (
    "knowledge_base_release_pipeline",
    "knowledge_base_snapshot_pinning",
    "authorized_resource_routing",
)


def test_semantic_routing_defaults_off(monkeypatch) -> None:
    monkeypatch.delenv(_ENV, raising=False)

    assert FeatureFlags(_env_file=None).knowledge_base_semantic_routing_v1 is False


def test_semantic_routing_is_primary_in_runtime_and_disabled_in_safe_templates() -> None:
    root = Path(__file__).resolve().parents[4]
    runtime_text = local_environment_text(root)
    runtime = _env_flags(runtime_text) if runtime_text is not None else None
    example = _env_flags((root / ".env.example").read_text(encoding="utf-8"))
    local_config = local_application_config(root)
    local_yaml = local_config["feature_flags"] if local_config is not None else None
    example_yaml = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )["feature_flags"]

    assert example[_ENV] == "false"
    assert example_yaml[_FIELD] is False
    assert runtime[_ENV] == "true"
    assert local_yaml[_FIELD] is True


def test_semantic_routing_requires_release_snapshot_and_authorized_routing() -> None:
    values = {
        # An all-enabled fixture includes enterprise resource authorization,
        # which correctly requires the enforcing permission authority.
        name: ("enforce" if name == "resource_authorization_runtime_mode" else True)
        for name in FeatureFlags.model_fields
    }
    flags = FeatureFlags(_env_file=None, **values)
    validate_query_routing_runtime_dependencies(flags, persistence_backend="sqlite")

    for missing in _DEPENDENCIES:
        with pytest.raises(RuntimeError, match="semantic routing missing dependencies"):
            validate_query_routing_runtime_dependencies(
                flags.model_copy(update={missing: False}),
                persistence_backend="sqlite",
            )


def test_semantic_routing_switch_has_immediate_chinese_control_comment() -> None:
    root = Path(__file__).resolve().parents[4]
    surfaces = tuple((path, _ENV) for path in environment_surfaces(root)) + tuple(
        (path, f"{_FIELD}:") for path in application_config_surfaces(root)
    )
    for path, token in surfaces:
        lines = path.read_text(encoding="utf-8").splitlines()
        index = next(i for i, line in enumerate(lines) if line.strip().startswith(token))
        comment = lines[index - 1].strip()
        assert comment.startswith("#")
        assert "依赖" in comment
        assert "授权" in comment
        assert "关闭" in comment


def _env_flags(text: str) -> dict[str, str]:
    return {
        key.strip(): value.strip().lower()
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("#") and "=" in line
        for key, value in (line.split("=", 1),)
        if key.startswith("FF_V2_")
    }
