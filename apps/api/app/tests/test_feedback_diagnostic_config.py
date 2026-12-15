from pathlib import Path

import pytest
import yaml

from app.tests._configuration_surface_fixtures import configuration_surface_path
from app.core.config import FeatureFlags

ROOT = Path(__file__).resolve().parents[4]


@pytest.mark.parametrize("flag", ["message_feedback_v1", "operation_snapshot_export_v1"])
def test_default_off_local_on_and_complete_mirrors(flag):
    assert getattr(FeatureFlags(_env_file=None), flag) is False
    for name, expected in (("local", True), ("example", False)):
        env = configuration_surface_path(ROOT, ".env" if name == "local" else ".env.example")
        lines = env.read_text(encoding="utf-8").splitlines()
        index = next(i for i, line in enumerate(lines) if line.startswith(f"FF_V2_{flag.upper()}="))
        assert lines[index].split("=", 1)[1] == str(expected).lower()
        assert lines[index - 1].startswith("# ") and any(
            "\u4e00" <= c <= "\u9fff" for c in lines[index - 1]
        )
        mirror = yaml.safe_load(
            configuration_surface_path(ROOT, f"apps/api/config/application.{name}.yaml").read_text(
                encoding="utf-8"
            )
        )
        assert mirror["feature_flags"][flag] is expected
