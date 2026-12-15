"""Default-off rollout surfaces; the flag itself cannot grant business input."""

from pathlib import Path

import pytest
from pydantic import ValidationError
import yaml

from app.core.config import FeatureFlags
from app.tests._configuration_surface_fixtures import configuration_surface_path

ROOT = Path(__file__).resolve().parents[4]
FLAG = "business_planning_inputs_v1"


def test_default_off_and_dynamic_loop_dependency():
    assert not FeatureFlags(_env_file=None).business_planning_inputs_v1
    with pytest.raises(ValidationError, match="requires dynamic_analysis_execution_v1"):
        FeatureFlags(_env_file=None, business_planning_inputs_v1=True)
    enabled = FeatureFlags(
        _env_file=None,
        business_planning_inputs_v1=True,
        dynamic_analysis_execution_v1=True,
        model_access_v1=True,
        network_modes_v1=True,
    )
    assert enabled.business_planning_inputs_v1


@pytest.mark.parametrize("suffix,env", [("local", ".env"), ("example", ".env.example")])
def test_mirrors_remain_off_with_chinese_boundary_comment(suffix, env):
    lines = configuration_surface_path(ROOT, env).read_text(encoding="utf-8").splitlines()
    index = next(
        i for i, line in enumerate(lines) if line.startswith("FF_V2_" + FLAG.upper() + "=")
    )
    assert lines[index].endswith("=false")
    assert lines[index - 1].startswith("# ") and any(
        "\u4e00" <= c <= "\u9fff" for c in lines[index - 1]
    )
    mirror = yaml.safe_load(
        configuration_surface_path(ROOT, f"apps/api/config/application.{suffix}.yaml").read_text(
            encoding="utf-8"
        )
    )
    assert mirror["feature_flags"][FLAG] is False
