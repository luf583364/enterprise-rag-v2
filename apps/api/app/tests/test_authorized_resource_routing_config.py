from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

from app.application.container import Container, validate_query_routing_runtime_dependencies
from app.core.config import FeatureFlags, Settings
from app.tests._configuration_surface_fixtures import (
    environment_surfaces,
    local_application_config,
    local_environment_text,
)

ENV_NAME = "FF_V2_AUTHORIZED_RESOURCE_ROUTING"
FIELD_NAME = "authorized_resource_routing"


def test_authorized_resource_routing_defaults_off(monkeypatch) -> None:
    monkeypatch.delenv(ENV_NAME, raising=False)

    assert FeatureFlags(_env_file=None).authorized_resource_routing is False


def test_authorized_resource_routing_flag_off_removes_runtime_seam() -> None:
    settings = Settings(
        _env_file=None,
        persistence_backend="memory",
        flags=FeatureFlags(_env_file=None, authorized_resource_routing=False),
    )

    with patch("app.application.container.get_settings", return_value=settings):
        container = Container()

    assert container.authorized_resource_routing_service is None


def test_authorized_resource_routing_is_on_locally_and_safe_in_mirrors() -> None:
    root = Path(__file__).resolve().parents[4]
    example = _env_flags(root / ".env.example")
    runtime_text = local_environment_text(root)
    runtime = _env_flags_text(runtime_text) if runtime_text is not None else None
    local_config = local_application_config(root)
    local_yaml = local_config["feature_flags"] if local_config is not None else None
    example_yaml = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )["feature_flags"]

    assert example[ENV_NAME] == "false"
    assert example_yaml[FIELD_NAME] is False
    if runtime is not None:
        assert runtime[ENV_NAME] == "true"
    if local_yaml is not None:
        assert local_yaml[FIELD_NAME] is True
    for path in environment_surfaces(root):
        lines = path.read_text(encoding="utf-8").splitlines()
        index = next(i for i, line in enumerate(lines) if line.startswith(f"{ENV_NAME}="))
        comment = lines[index - 1]
        assert comment.startswith("#")
        assert "关闭" in comment
        assert "数据" in comment


def test_authorized_resource_routing_requires_governed_prerequisites() -> None:
    safe = FeatureFlags(
        _env_file=None,
        authorized_resource_routing=True,
        authorized_scope_grant=True,
        conversation_memory_actions=True,
        dynamic_kb_scope_catalog=True,
        goal_routing_v1=True,
        pending_route_state=True,
        query_envelope_v1=True,
        route_plan_v1=True,
        shared_context_tool=True,
    )
    validate_query_routing_runtime_dependencies(safe, persistence_backend="sqlite")

    for missing in (
        "authorized_scope_grant",
        "dynamic_kb_scope_catalog",
        "goal_routing_v1",
        "query_envelope_v1",
        "route_plan_v1",
    ):
        with pytest.raises(RuntimeError, match="authorized resource routing"):
            validate_query_routing_runtime_dependencies(
                safe.model_copy(update={missing: False}),
                persistence_backend="sqlite",
            )


def _env_flags(path: Path) -> dict[str, str]:
    return _env_flags_text(path.read_text(encoding="utf-8"))


def _env_flags_text(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("FF_V2_") and "=" in line:
            key, value = line.split("=", 1)
            values[key] = value.strip().lower()
    return values
