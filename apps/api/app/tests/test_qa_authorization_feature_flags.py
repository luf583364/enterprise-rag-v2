"""Rollout dependencies and safe mirror configuration for the repaired paths."""

import os
from pathlib import Path

import pytest
import yaml
from dotenv import dotenv_values
from pydantic import ValidationError

from app.core.config import FeatureFlags
from app.tests._configuration_surface_fixtures import configuration_surface_path

NAMES = (
    "enterprise_resource_authorization_v1",
    "knowledge_semantic_analysis_v1",
    "governed_record_lookup_v1",
    "governed_knowledge_record_composite_v1",
)
REQUIRED = dict(
    resource_authorization_v2=True,
    resource_authorization_runtime_mode="enforce",
    enterprise_resource_authorization_v1=True,
    query_envelope_v1=True,
    route_plan_v1=True,
    analysis_directive_v1=True,
    document_rag_primary_v1=True,
    delivery_view_model_v1=True,
)


@pytest.fixture(autouse=True)
def isolate_flags(monkeypatch):
    for key in os.environ:
        if key.startswith("FF_V2_"):
            monkeypatch.delenv(key)


def test_repair_flags_default_off_and_valid_enabled_combination():
    flags = FeatureFlags(_env_file=None)
    assert all(not getattr(flags, name) for name in NAMES)
    flags = FeatureFlags(
        _env_file=None,
        **REQUIRED,
        knowledge_semantic_analysis_v1=True,
        governed_record_lookup_v1=True,
        governed_knowledge_record_composite_v1=True,
        goal_execution_resolution_v1=True,
        authorized_resource_routing=True,
        knowledge_base_snapshot_pinning=True,
        goal_routing_v1=True,
        authorized_scope_grant=True,
    )
    assert all(getattr(flags, name) for name in NAMES)


@pytest.mark.parametrize(
    "dependency",
    [
        "governed_record_lookup_v1",
        "knowledge_semantic_analysis_v1",
        "goal_execution_resolution_v1",
        "authorized_resource_routing",
        "knowledge_base_snapshot_pinning",
    ],
)
def test_composite_requires_both_governed_paths_and_sealed_knowledge_selection(dependency):
    values = dict(
        **REQUIRED,
        knowledge_semantic_analysis_v1=True,
        governed_record_lookup_v1=True,
        governed_knowledge_record_composite_v1=True,
        goal_execution_resolution_v1=True,
        authorized_resource_routing=True,
        knowledge_base_snapshot_pinning=True,
        goal_routing_v1=True,
        authorized_scope_grant=True,
    )
    values[dependency] = False
    with pytest.raises(ValidationError):
        FeatureFlags(_env_file=None, **values)


@pytest.mark.parametrize("dependency", tuple(k for k in REQUIRED if k != "document_rag_primary_v1"))
def test_record_primary_rejects_missing_runtime_dependency(dependency):
    values = {**REQUIRED, "governed_record_lookup_v1": True}
    values[dependency] = "legacy" if dependency.endswith("mode") else False
    with pytest.raises(ValidationError):
        FeatureFlags(_env_file=None, **values)


@pytest.mark.parametrize("dependency", ["analysis_directive_v1", "document_rag_primary_v1"])
def test_semantic_answer_rejects_missing_analysis_prerequisite(dependency):
    values = {**REQUIRED, "knowledge_semantic_analysis_v1": True, dependency: False}
    with pytest.raises(ValidationError):
        FeatureFlags(_env_file=None, **values)


def test_configuration_surfaces_are_declared_commented_and_synchronized():
    root = Path(__file__).resolve().parents[4]
    for environment, config_path, safe in (
        (root / ".env.example", root / "apps/api/config/application.example.yaml", True),
        (
            configuration_surface_path(root, ".env"),
            configuration_surface_path(root, "apps/api/config/application.local.yaml"),
            False,
        ),
    ):
        if not environment.exists() and not safe:
            continue
        values = dotenv_values(environment)
        text = environment.read_text(encoding="utf-8").splitlines()
        mirror = yaml.safe_load(config_path.read_text(encoding="utf-8"))["feature_flags"]
        for name in NAMES:
            key = "FF_V2_" + name.upper()
            assert values[key] in {"true", "false"}
            assert mirror[name] == (values[key] == "true")
            index = next(i for i, line in enumerate(text) if line.startswith(key + "="))
            assert text[index - 1].startswith("#")
            assert any("\u4e00" <= c <= "\u9fff" for c in text[index - 1])
            if safe:
                assert values[key] == "false"
