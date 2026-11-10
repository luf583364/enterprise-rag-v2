from pathlib import Path

import pytest
import yaml

from app.application.bootstrap.container import validate_query_routing_runtime_dependencies
from app.core.config import FeatureFlags
from app.tests._configuration_surface_fixtures import configuration_surface_path


def test_catalog_default_dependencies_and_mirrors(monkeypatch):
    monkeypatch.delenv("FF_V2_CHAT_ATTACHMENT_CATALOG", raising=False)
    assert FeatureFlags(_env_file=None).chat_attachment_catalog is False
    with pytest.raises(RuntimeError, match="catalog requires"):
        validate_query_routing_runtime_dependencies(
            flags=FeatureFlags(_env_file=None, chat_attachment_catalog=True),
            persistence_backend="memory",
        )
    root = Path(__file__).resolve().parents[4]
    example = (root / ".env.example").read_text(encoding="utf-8")
    assert "FF_V2_CHAT_ATTACHMENT_CATALOG=false" in example
    safe = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )
    local = yaml.safe_load(
        (configuration_surface_path(root, "apps/api/config/application.local.yaml")).read_text(
            encoding="utf-8"
        )
    )
    assert safe["feature_flags"]["chat_attachment_catalog"] is False
    env = dict(
        line.split("=", 1)
        for line in (configuration_surface_path(root, ".env"))
        .read_text(encoding="utf-8")
        .splitlines()
        if line.startswith("FF_V2_CHAT_ATTACHMENT_CATALOG=")
    )
    assert local["feature_flags"]["chat_attachment_catalog"] is (
        env["FF_V2_CHAT_ATTACHMENT_CATALOG"] == "true"
    )
