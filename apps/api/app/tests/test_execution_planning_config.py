from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from app.core.config import FeatureFlags
from app.tests._configuration_surface_fixtures import configuration_surface_path

ROOT = Path(__file__).resolve().parents[4]
FLAGS = ("execution_langgraph_v1", "execution_progress_sse_v1")


@pytest.mark.parametrize("flag", FLAGS)
def test_defaults_off_and_requires_governed_cockpit(flag):
    assert getattr(FeatureFlags(_env_file=None), flag) is False
    with pytest.raises(ValidationError, match="requires .*chat primary"):
        FeatureFlags(_env_file=None, **{flag: True})


@pytest.mark.parametrize("flag", FLAGS)
def test_chinese_comments_and_configuration_mirrors(flag):
    for suffix, env in [("local", ".env"), ("example", ".env.example")]:
        lines = (configuration_surface_path(ROOT, env)).read_text(encoding="utf-8").splitlines()
        index = next(
            i for i, line in enumerate(lines) if line.startswith("FF_V2_" + flag.upper() + "=")
        )
        assert lines[index - 1].startswith("# ")
        assert any("\u4e00" <= c <= "\u9fff" for c in lines[index - 1])
        enabled = lines[index].split("=", 1)[1].lower() == "true"
        config = yaml.safe_load(
            (
                configuration_surface_path(ROOT, f"apps/api/config/application.{suffix}.yaml")
            ).read_text(encoding="utf-8")
        )
        assert config["feature_flags"][flag] is enabled
        if suffix == "example":
            assert enabled is False


@pytest.mark.parametrize("enabled", [False, True])
def test_container_selects_one_macro_runtime_for_the_actual_cockpit(monkeypatch, tmp_path, enabled):
    from app.application.bootstrap.container import Container
    from app.application.orchestration.current_five_layer_runtime import CurrentFiveLayerRuntime
    from app.infrastructure.orchestration.langgraph_five_layer_runtime import (
        LangGraphFiveLayerRuntime,
    )

    monkeypatch.setenv("PERSISTENCE_BACKEND", "sqlite")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'state.db').as_posix()}")
    for field in (
        "shared_context_tool",
        "query_envelope_v1",
        "goal_routing_v1",
        "authorized_scope_grant",
        "route_plan_v1",
        "delivery_view_sse_v1",
        "skill_catalog_v1",
        "skill_fixed_e0_compilation_v1",
        "skill_fixed_e0_primary_v1",
        "skill_fixed_e0_chat_primary_v1",
        "analysis_directive_v1",
        "authorized_resource_routing",
        "knowledge_base_snapshot_pinning",
        "delivery_view_model_v1",
        "document_rag_primary_v1",
        "dynamic_kb_scope_catalog",
        "knowledge_base_release_pipeline",
        "conversation_memory_actions",
        "pending_route_state",
    ):
        monkeypatch.setenv("FF_V2_" + field.upper(), "true")
    monkeypatch.setenv("FF_V2_EXECUTION_LANGGRAPH_V1", str(enabled).lower())
    container = Container()
    try:
        primary = container.fixed_e0_chat_primary._runtime
        assert primary._macro_runtime_factory is (
            LangGraphFiveLayerRuntime if enabled else CurrentFiveLayerRuntime
        )
    finally:
        container.state_sessions.kw["bind"].dispose()
