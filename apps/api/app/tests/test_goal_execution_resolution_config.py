from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from app.core.config import FeatureFlags
from app.tests._configuration_surface_fixtures import configuration_surface_path

ROOT = Path(__file__).resolve().parents[4]
FLAG = "goal_execution_resolution_v1"


def test_resolution_defaults_off_and_requires_all_governed_prerequisites():
    assert getattr(FeatureFlags(_env_file=None), FLAG) is False
    prerequisites = dict(
        query_envelope_v1=True,
        goal_routing_v1=True,
        authorized_scope_grant=True,
        route_plan_v1=True,
    )
    assert getattr(FeatureFlags(_env_file=None, **{FLAG: True}, **prerequisites), FLAG)
    for name in prerequisites:
        with pytest.raises(ValidationError, match="GOAL_EXECUTION_RESOLUTION"):
            FeatureFlags(_env_file=None, **{FLAG: True}, **{**prerequisites, name: False})


def test_resolution_configuration_mirrors_match_explicit_local_intent():
    env_name = "FF_V2_GOAL_EXECUTION_RESOLUTION_V1"

    def value(path):
        return next(
            line.split("=", 1)[1].lower() == "true"
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.startswith(env_name + "=")
        )

    for suffix, env in (("local", ".env"), ("example", ".env.example")):
        config = yaml.safe_load(
            (
                configuration_surface_path(ROOT, f"apps/api/config/application.{suffix}.yaml")
            ).read_text(encoding="utf-8")
        )
        assert config["feature_flags"][FLAG] is value(configuration_surface_path(ROOT, env))
    assert value(ROOT / ".env.example") is False


@pytest.mark.parametrize("enabled", [False, True])
def test_container_switch_controls_real_resolver_wiring(monkeypatch, tmp_path, enabled):
    from app.application.bootstrap.container import Container
    from app.application.execution.goal_execution_resolver import GoalExecutionResolver

    monkeypatch.setenv("PERSISTENCE_BACKEND", "sqlite")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'state.db').as_posix()}")
    for name in (
        "query_envelope_v1",
        "goal_routing_v1",
        "authorized_scope_grant",
        "route_plan_v1",
        "pending_route_state",
        "shared_context_tool",
        "conversation_memory_actions",
    ):
        monkeypatch.setenv(f"FF_V2_{name.upper()}", "true")
    monkeypatch.setenv("FF_V2_GOAL_EXECUTION_RESOLUTION_V1", str(enabled).lower())
    container = Container()
    try:
        assert isinstance(container.goal_execution_resolver, GoalExecutionResolver) is enabled
        assert container.legacy_execution_intent_adapter is not None
        assert container.attachment_primary_dispatcher is None
        assert container.fixed_e0_chat_primary is None
    finally:
        container.state_sessions.kw["bind"].dispose()
