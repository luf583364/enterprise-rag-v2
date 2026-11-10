from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from app.core.config import FeatureFlags
from app.tests._configuration_surface_fixtures import local_application_config
from app.tests._configuration_surface_fixtures import configuration_surface_path

ROOT = Path(__file__).resolve().parents[4]
NAME = "bounded_goal_selection_v1"
ENV = "FF_V2_BOUNDED_GOAL_SELECTION_V1"


def test_default_off_and_enabled_local_profile(monkeypatch):
    monkeypatch.delenv(ENV, raising=False)
    assert not getattr(FeatureFlags(_env_file=None), NAME)
    values = local_application_config(ROOT)["feature_flags"]
    values.update(bounded_chat_agent_v1=True, bounded_goal_selection_v1=True)
    enabled = FeatureFlags(_env_file=None, **values)
    assert enabled.bounded_goal_selection_v1
    assert enabled.multi_goal_execution_v1 and enabled.knowledge_semantic_analysis_v1


def test_missing_dependencies_reject_incomplete_enablement():
    with pytest.raises(ValidationError, match="FF_V2_BOUNDED_GOAL_SELECTION_V1 requires"):
        FeatureFlags(_env_file=None, bounded_goal_selection_v1=True)


def test_audit_mirrors_and_chinese_comments_are_complete():
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    index = next(i for i, line in enumerate(lines) if line.startswith(ENV + "="))
    assert lines[index].split("=", 1)[1].strip() == "false"
    assert lines[index - 1].startswith("#") and "原" in lines[index - 1]
    for path in (
        "apps/api/config/application.example.yaml",
        "apps/api/config/application.local.yaml",
    ):
        text = configuration_surface_path(ROOT, path).read_text(encoding="utf-8")
        flags = yaml.safe_load(text)["feature_flags"]
        assert flags[NAME] is False
        rows = text.splitlines()
        i = next(i for i, line in enumerate(rows) if line.strip().startswith(NAME + ":"))
        assert rows[i - 1].lstrip().startswith("#") and "原" in rows[i - 1]
