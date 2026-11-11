from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from app.core.config import FeatureFlags
from app.tests._configuration_surface_fixtures import configuration_surface_path


def test_dynamic_execution_defaults_off_and_requires_governed_model_access():
    assert not FeatureFlags(_env_file=None).dynamic_analysis_execution_v1
    for dependencies in ({}, {"model_access_v1": True}, {"network_modes_v1": True}):
        with pytest.raises(ValidationError, match="DYNAMIC_ANALYSIS_EXECUTION"):
            FeatureFlags(_env_file=None, dynamic_analysis_execution_v1=True, **dependencies)
    assert FeatureFlags(
        _env_file=None,
        dynamic_analysis_execution_v1=True,
        model_access_v1=True,
        network_modes_v1=True,
    ).dynamic_analysis_execution_v1


def test_one_loop_flag_has_commented_safe_defaults_and_synthetic_enabled_profile():
    # The local surfaces below are an explicit temporary enabled test profile,
    # not the owner's private deployment configuration or its current intent.
    root = Path(__file__).resolve().parents[4]
    for suffix, env, expected in (("local", ".env", True), ("example", ".env.example", False)):
        lines = configuration_surface_path(root, env).read_text(encoding="utf-8").splitlines()
        index = next(
            i
            for i, line in enumerate(lines)
            if line.startswith("FF_V2_DYNAMIC_ANALYSIS_EXECUTION_V1=")
        )
        assert lines[index - 1].startswith("# ")
        assert any("\u4e00" <= c <= "\u9fff" for c in lines[index - 1])
        enabled = lines[index].split("=", 1)[1].lower() == "true"
        config = yaml.safe_load(
            configuration_surface_path(
                root,
                f"apps/api/config/application.{suffix}.yaml",
            ).read_text(encoding="utf-8")
        )
        assert enabled is expected
        assert config["feature_flags"]["dynamic_analysis_execution_v1"] is expected
