from __future__ import annotations

import base64
from pathlib import Path

import yaml

from app.core.config import FeatureFlags, Settings
from app.tests._configuration_surface_fixtures import (
    environment_surfaces,
    local_application_config,
    local_environment_text,
)


def test_restricted_replay_defaults_off_and_secret_is_excluded(monkeypatch) -> None:
    monkeypatch.delenv("FF_V2_RESTRICTED_REPLAY", raising=False)
    monkeypatch.delenv("REPLAY_ENCRYPTION_KEY", raising=False)

    assert FeatureFlags(_env_file=None).restricted_replay is False
    settings = Settings(_env_file=None, replay_encryption_key="local-test-secret")
    assert "replay_encryption_key" not in settings.model_dump()
    assert "local-test-secret" not in repr(settings)


def test_restricted_replay_configuration_mirrors_and_key_location() -> None:
    root = Path(__file__).resolve().parents[4]
    runtime_text = local_environment_text(root)
    runtime = _env_values_text(runtime_text) if runtime_text is not None else None
    example = _env_values(root / ".env.example")
    local_yaml = local_application_config(root)
    example_yaml = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )

    assert example["FF_V2_RESTRICTED_REPLAY"] == "false"
    assert example_yaml["feature_flags"]["restricted_replay"] is False
    assert example["REPLAY_RETENTION_DAYS"] == "7"
    assert "REPLAY_ENCRYPTION_KEY" not in example
    assert example_yaml["restricted_replay"]["key_source"] == "environment_only"
    if runtime is not None:
        assert runtime["FF_V2_RESTRICTED_REPLAY"] == "true"
        assert runtime["REPLAY_RETENTION_DAYS"] == "7"
        assert "REPLAY_ENCRYPTION_KEY" in runtime
        assert len(base64.b64decode(runtime["REPLAY_ENCRYPTION_KEY"], validate=True)) == 32
    if local_yaml is not None:
        assert local_yaml["feature_flags"]["restricted_replay"] is True
        assert local_yaml["restricted_replay"]["key_source"] == "environment_only"


def test_restricted_replay_flag_has_immediate_chinese_comment() -> None:
    root = Path(__file__).resolve().parents[4]
    for path in environment_surfaces(root):
        lines = path.read_text(encoding="utf-8").splitlines()
        index = next(
            i for i, line in enumerate(lines) if line.startswith("FF_V2_RESTRICTED_REPLAY=")
        )
        comment = lines[index - 1]
        assert comment.startswith("#")
        assert any("\u4e00" <= char <= "\u9fff" for char in comment)


def _env_values(path: Path) -> dict[str, str]:
    return _env_values_text(path.read_text(encoding="utf-8"))


def _env_values_text(text: str) -> dict[str, str]:
    return {
        key.strip(): value.strip()
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("#") and "=" in line
        for key, value in [line.split("=", 1)]
    }
