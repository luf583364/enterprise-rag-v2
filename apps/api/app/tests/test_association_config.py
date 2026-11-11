from pathlib import Path

import yaml

from app.core.config import FeatureFlags
from app.tests._configuration_surface_fixtures import configuration_surface_path


def test_association_flag_default_and_complete_configuration_mirrors(monkeypatch):
    monkeypatch.delenv("FF_V2_ENTITY_ASSOCIATIONS_V1", raising=False)
    assert FeatureFlags(_env_file=None).entity_associations_v1 is False
    root = Path(__file__).resolve().parents[4]
    for environment, suffix in ((".env", "local"), (".env.example", "example")):
        lines = (
            configuration_surface_path(root, environment).read_text(encoding="utf-8").splitlines()
        )
        index = next(
            i for i, line in enumerate(lines) if line.startswith("FF_V2_ENTITY_ASSOCIATIONS_V1=")
        )
        assert lines[index] == "FF_V2_ENTITY_ASSOCIATIONS_V1=false"
        assert lines[index - 1].startswith("#") and any(
            "\u4e00" <= char <= "\u9fff" for char in lines[index - 1]
        )
        config = yaml.safe_load(
            configuration_surface_path(
                root, f"apps/api/config/application.{suffix}.yaml"
            ).read_text(encoding="utf-8")
        )
        assert config["feature_flags"]["entity_associations_v1"] is False
