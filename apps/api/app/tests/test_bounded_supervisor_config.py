from pathlib import Path

from dotenv import dotenv_values
from pydantic import ValidationError
import pytest
import yaml

from app.tests._configuration_surface_fixtures import configuration_surface_path
from app.core.config import FeatureFlags


ROOT = Path(__file__).resolve().parents[4]
REQUIRED_FLAGS = (
    "bounded_chat_agent_v1",
    "multi_goal_execution_v1",
    "knowledge_semantic_analysis_v1",
)
ENABLED_PROFILE = dict.fromkeys(
    (
        *REQUIRED_FLAGS,
        "multi_goal_route_entry_v1",
        "goal_execution_resolution_v1",
        "query_envelope_v1",
        "goal_routing_v1",
        "authorized_scope_grant",
        "route_plan_v1",
        "pending_route_state",
        "knowledge_base_snapshot_pinning",
        "document_rag_primary_v1",
        "analysis_directive_v1",
    ),
    True,
)


@pytest.mark.parametrize("name", ("bounded_supervisor_v1", "bounded_supervisor_stop_v1"))
def test_supervisor_defaults_and_config_mirrors(monkeypatch, name):
    variable = f"FF_V2_{name.upper()}"
    monkeypatch.delenv(variable, raising=False)
    assert getattr(FeatureFlags(_env_file=None), name) is False
    assert dotenv_values(ROOT / ".env.example")[variable] == "false"
    for filename in ("application.local.yaml", "application.example.yaml"):
        config = yaml.safe_load(
            configuration_surface_path(ROOT, f"apps/api/config/{filename}").read_text(
                encoding="utf-8"
            )
        )
        assert config["feature_flags"][name] is (
            filename == "application.local.yaml" and name == "bounded_supervisor_v1"
        )


@pytest.mark.parametrize("missing", REQUIRED_FLAGS)
def test_supervisor_enable_requires_existing_governed_chain(monkeypatch, missing):
    monkeypatch.setenv("FF_V2_BOUNDED_SUPERVISOR_V1", "true")
    assert FeatureFlags(_env_file=None, **ENABLED_PROFILE).bounded_supervisor_v1
    with pytest.raises(ValidationError, match="FF_V2_BOUNDED_SUPERVISOR_V1 requires"):
        FeatureFlags(_env_file=None, **{**ENABLED_PROFILE, missing: False})


def test_emergency_stop_remains_available_after_normal_shutdown(monkeypatch):
    monkeypatch.setenv("FF_V2_BOUNDED_SUPERVISOR_STOP_V1", "true")
    flags = FeatureFlags(_env_file=None)
    assert not flags.bounded_supervisor_v1 and flags.bounded_supervisor_stop_v1
