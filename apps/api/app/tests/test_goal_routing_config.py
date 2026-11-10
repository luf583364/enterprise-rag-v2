from pathlib import Path

import pytest
import yaml

from app.application.bootstrap.container import validate_query_routing_runtime_dependencies
from app.core.config import FeatureFlags
from app.tests._configuration_surface_fixtures import (
    environment_surfaces,
    local_application_config,
    local_environment_text,
)

_FLAGS = {
    "FF_V2_SEMANTIC_TASK_CONTEXT_V1": "semantic_task_context_v1",
    "FF_V2_RECORD_RANGE_LOOKUP_V1": "record_range_lookup_v1",
    "FF_V2_KNOWLEDGE_UNDATED_CONTENT_V1": "knowledge_undated_content_v1",
    "FF_V2_KNOWLEDGE_CONTENT_TOPIC_MATCH_V1": "knowledge_content_topic_match_v1",
    "FF_V2_KNOWLEDGE_BASE_RELEASE_PIPELINE": "knowledge_base_release_pipeline",
    "FF_V2_GOAL_ROUTING_V1": "goal_routing_v1",
    "FF_V2_QUERY_UNDERSTANDING_BRAIN_V1": "query_understanding_brain_v1",
    "FF_V2_ENTITY_REGISTRY_V1": "entity_registry_v1",
    "FF_V2_UNIFIED_CHAT_INGRESS_V1": "unified_chat_ingress_v1",
    "FF_V2_AUTHORIZED_SCOPE_GRANT": "authorized_scope_grant",
    "FF_V2_DYNAMIC_KB_SCOPE_CATALOG": "dynamic_kb_scope_catalog",
    "FF_V2_PENDING_ROUTE_STATE": "pending_route_state",
    "FF_V2_ROUTE_PLAN_V1": "route_plan_v1",
}


def test_query_routing_flags_default_off(monkeypatch) -> None:
    for env_name in _FLAGS:
        monkeypatch.delenv(env_name, raising=False)

    flags = FeatureFlags(_env_file=None)

    assert flags.knowledge_base_release_pipeline is False
    assert flags.goal_routing_v1 is False
    assert flags.query_understanding_brain_v1 is False
    assert flags.entity_registry_v1 is False
    assert flags.unified_chat_ingress_v1 is False
    assert flags.authorized_scope_grant is False
    assert flags.dynamic_kb_scope_catalog is False
    assert flags.pending_route_state is False
    assert flags.route_plan_v1 is False
    assert flags.record_range_lookup_v1 is False
    assert flags.semantic_task_context_v1 is False


def test_query_routing_flags_are_on_locally_and_safe_in_every_mirror() -> None:
    root = Path(__file__).resolve().parents[4]
    example = _env_flags(root / ".env.example")
    runtime_text = local_environment_text(root)
    runtime = _env_flags_text(runtime_text) if runtime_text is not None else None
    local_config = local_application_config(root)
    local_yaml = local_config["feature_flags"] if local_config is not None else None
    example_yaml = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )["feature_flags"]

    for env_name, field_name in _FLAGS.items():
        assert example[env_name] == "false"
        assert example_yaml[field_name] is False
        assert runtime[env_name] == "true"
        assert local_yaml[field_name] is True
        for path in environment_surfaces(root):
            lines = path.read_text(encoding="utf-8").splitlines()
            index = next(i for i, line in enumerate(lines) if line.startswith(f"{env_name}="))
            comment = lines[index - 1]
            assert comment.startswith("#")
            assert "关闭" in comment
            assert "客户" in comment or "数据" in comment


def test_knowledge_base_release_pipeline_requires_sqlite() -> None:
    flags = FeatureFlags(_env_file=None, knowledge_base_release_pipeline=True)

    with pytest.raises(RuntimeError, match="requires SQLite persistence"):
        validate_query_routing_runtime_dependencies(flags, persistence_backend="memory")


def test_record_ranges_require_existing_routing_execution_and_pending_boundaries():
    flags = FeatureFlags(_env_file=None, record_range_lookup_v1=True)
    with pytest.raises(RuntimeError, match="record range lookup missing dependencies"):
        validate_query_routing_runtime_dependencies(flags, persistence_backend="sqlite")


def test_semantic_tasks_require_existing_routing_authority_and_pending_boundaries():
    flags = FeatureFlags(_env_file=None, semantic_task_context_v1=True)
    with pytest.raises(RuntimeError, match="semantic task context missing dependencies"):
        validate_query_routing_runtime_dependencies(flags, persistence_backend="sqlite")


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
