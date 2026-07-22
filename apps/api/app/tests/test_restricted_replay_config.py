from __future__ import annotations

import base64
from pathlib import Path

import yaml

from app.core.config import FeatureFlags, Settings


def test_restricted_replay_defaults_off_and_secret_is_excluded(monkeypatch) -> None:
    monkeypatch.delenv("FF_V2_RESTRICTED_REPLAY", raising=False)
    monkeypatch.delenv("REPLAY_ENCRYPTION_KEY", raising=False)

    assert FeatureFlags(_env_file=None).restricted_replay is False
    settings = Settings(_env_file=None, replay_encryption_key="local-test-secret")
    assert "replay_encryption_key" not in settings.model_dump()
    assert "local-test-secret" not in repr(settings)


def test_restricted_replay_configuration_mirrors_and_key_location() -> None:
    root = Path(__file__).resolve().parents[4]
    runtime = _env_values(root / ".env")
    example = _env_values(root / ".env.example")
    local_yaml = yaml.safe_load(
        (root / "apps/api/config/application.local.yaml").read_text(encoding="utf-8")
    )
    example_yaml = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )

    assert runtime["FF_V2_RESTRICTED_REPLAY"] == "true"
    assert example["FF_V2_RESTRICTED_REPLAY"] == "false"
    assert local_yaml["feature_flags"]["restricted_replay"] is True
    assert example_yaml["feature_flags"]["restricted_replay"] is False
    assert runtime["REPLAY_RETENTION_DAYS"] == "7"
    assert example["REPLAY_RETENTION_DAYS"] == "7"
    assert "REPLAY_ENCRYPTION_KEY" in runtime
    assert "REPLAY_ENCRYPTION_KEY" not in example
    assert len(base64.b64decode(runtime["REPLAY_ENCRYPTION_KEY"], validate=True)) == 32
    assert local_yaml["restricted_replay"]["key_source"] == "environment_only"
    assert example_yaml["restricted_replay"]["key_source"] == "environment_only"


def test_restricted_replay_flag_has_immediate_chinese_comment() -> None:
    root = Path(__file__).resolve().parents[4]
    for path in (root / ".env", root / ".env.example"):
        lines = path.read_text(encoding="utf-8").splitlines()
        index = next(
            i for i, line in enumerate(lines) if line.startswith("FF_V2_RESTRICTED_REPLAY=")
        )
        comment = lines[index - 1]
        assert comment.startswith("#")
        assert any("\u4e00" <= char <= "\u9fff" for char in comment)


def _env_values(path: Path) -> dict[str, str]:
    return {
        key.strip(): value.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#") and "=" in line
        for key, value in [line.split("=", 1)]
    }
