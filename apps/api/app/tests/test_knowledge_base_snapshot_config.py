from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from app.application.container import validate_query_routing_runtime_dependencies
from app.core.config import FeatureFlags
from app.tests._configuration_surface_fixtures import (
    application_config_surfaces,
    environment_surfaces,
    local_application_config,
    local_environment_text,
)


_FIELD = "knowledge_base_snapshot_pinning"
_ENV = "FF_V2_KNOWLEDGE_BASE_SNAPSHOT_PINNING"
_DEPENDENCIES = (
    "knowledge_base_release_pipeline",
    "query_envelope_v1",
    "goal_routing_v1",
    "route_plan_v1",
    "authorized_scope_grant",
    "dynamic_kb_scope_catalog",
    "authorized_resource_routing",
)


def _snapshot_pinning_runtime_values() -> dict[str, bool | str]:
    """Enable only the snapshot path and its declared transitive dependencies.

    This test must not turn on every unrelated rollout boundary.  Doing so
    lets attachment or semantic-routing validation mask the snapshot contract
    that this module is intended to exercise.
    """

    enabled = {
        "analysis_directive_v1",
        "authorized_resource_routing",
        "authorized_scope_grant",
        "conversation_memory_actions",
        "delivery_view_model_v1",
        "document_rag_primary_v1",
        "dynamic_kb_scope_catalog",
        "goal_routing_v1",
        "knowledge_base_release_pipeline",
        "pending_route_state",
        "query_envelope_v1",
        "route_plan_v1",
        "shared_context_tool",
    }
    return {
        name: (
            "legacy"
            if name == "resource_authorization_runtime_mode"
            else name in enabled
        )
        for name in FeatureFlags.model_fields
        if name != _FIELD
    }


def _env_flags_text(text: str) -> dict[str, str]:
    return {
        key.strip(): value.strip().lower()
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("#") and "=" in line
        for key, value in (line.split("=", 1),)
        if key.startswith("FF_V2_")
    }


def test_knowledge_base_snapshot_pinning_defaults_off(monkeypatch) -> None:
    monkeypatch.delenv(_ENV, raising=False)

    assert FeatureFlags(_env_file=None).knowledge_base_snapshot_pinning is False


def test_knowledge_base_snapshot_pinning_is_enabled_locally_and_safe_in_mirrors() -> None:
    root = Path(__file__).resolve().parents[4]
    runtime_text = local_environment_text(root)
    runtime = _env_flags_text(runtime_text) if runtime_text is not None else None
    example = _env_flags_text((root / ".env.example").read_text(encoding="utf-8"))
    local_config = local_application_config(root)
    local_yaml = local_config["feature_flags"] if local_config is not None else None
    example_yaml = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )["feature_flags"]

    # Root .env is the local runtime source of truth. Batch 4 promotes pinned
    # eligibility/targets to the ordinary chat mainline; distributable
    # examples remain safely off.
    assert example[_ENV] == "false"
    assert example_yaml[_FIELD] is False
    if runtime is not None:
        assert runtime[_ENV] == "true"
    if local_yaml is not None:
        assert local_yaml[_FIELD] is True


def test_knowledge_base_snapshot_switch_has_immediate_chinese_control_comment() -> None:
    root = Path(__file__).resolve().parents[4]
    paths_and_tokens = tuple((path, _ENV) for path in environment_surfaces(root)) + tuple(
        (path, f"{_FIELD}:") for path in application_config_surfaces(root)
    )
    for path, token in paths_and_tokens:
        lines = path.read_text(encoding="utf-8").splitlines()
        index = next(index for index, line in enumerate(lines) if line.strip().startswith(token))
        comment = lines[index - 1].strip()
        assert comment.startswith("#")
        assert any("\u4e00" <= character <= "\u9fff" for character in comment)
        assert "\u4f9d\u8d56" in comment
        assert "\u5173\u95ed" in comment


def test_snapshot_pinning_dependencies_accept_complete_sqlite_configuration() -> None:
    flags = FeatureFlags(
        _env_file=None,
        knowledge_base_snapshot_pinning=True,
        **_snapshot_pinning_runtime_values(),
    )

    validate_query_routing_runtime_dependencies(flags, persistence_backend="sqlite")


@pytest.mark.parametrize("missing", _DEPENDENCIES)
def test_snapshot_pinning_missing_dependency_fails_before_runtime_construction(
    missing: str,
) -> None:
    values = _snapshot_pinning_runtime_values()
    values[missing] = False
    flags = FeatureFlags(
        _env_file=None,
        knowledge_base_snapshot_pinning=True,
        **values,
    )

    with pytest.raises(RuntimeError, match="snapshot pinning missing dependencies"):
        validate_query_routing_runtime_dependencies(flags, persistence_backend="sqlite")


def test_snapshot_pinning_requires_sqlite() -> None:
    flags = FeatureFlags(
        _env_file=None,
        knowledge_base_snapshot_pinning=True,
        **_snapshot_pinning_runtime_values(),
    )

    with pytest.raises(RuntimeError, match="requires SQLite persistence"):
        validate_query_routing_runtime_dependencies(flags, persistence_backend="memory")
