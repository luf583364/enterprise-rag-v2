from __future__ import annotations

from pathlib import Path

import yaml

from app.core.config import FeatureFlags, Settings
from app.tests._configuration_surface_fixtures import (
    environment_surfaces,
    local_application_config,
    local_environment_text,
)
from app.tests._configuration_surface_fixtures import configuration_surface_path

_FLAG_ENV = "FF_V2_SERVER_SESSION_MEMORY"
_FLAG_FIELD = "server_session_memory"


def test_server_session_memory_flag_defaults_off(monkeypatch) -> None:
    monkeypatch.delenv(_FLAG_ENV, raising=False)

    assert FeatureFlags(_env_file=None).server_session_memory is False


def test_server_memory_runtime_defaults_are_inert_without_explicit_env(monkeypatch) -> None:
    for name in (
        "SERVER_SESSION_MEMORY_MODE",
        "SESSION_MEMORY_MAX_TURNS",
        "SESSION_MEMORY_MAX_TOKENS",
        "SESSION_MEMORY_TURN_LEASE_SECONDS",
    ):
        monkeypatch.delenv(name, raising=False)

    settings = Settings(_env_file=None)

    assert settings.server_session_memory_mode == "disabled"
    assert settings.session_memory_max_turns == 40
    assert settings.session_memory_max_tokens == 4000
    assert settings.session_memory_turn_lease_seconds == 300


def test_feature_flag_names_and_safe_defaults_are_synchronized() -> None:
    repo_root = Path(__file__).resolve().parents[4]
    config_dir = repo_root / "apps" / "api" / "config"
    example_env = _env_flags(repo_root / ".env.example")
    expected = {f"FF_V2_{name.upper()}" for name in FeatureFlags.model_fields}
    local_config = local_application_config(repo_root)
    local_yaml = local_config["feature_flags"] if local_config is not None else None
    example_yaml = yaml.safe_load(
        (config_dir / "application.example.yaml").read_text(encoding="utf-8")
    )

    assert set(example_env) == expected
    assert set(example_yaml["feature_flags"]) == set(FeatureFlags.model_fields)
    assert example_env[_FLAG_ENV] == "false"
    assert example_yaml["feature_flags"][_FLAG_FIELD] is False
    assert set(local_yaml) == set(FeatureFlags.model_fields)
    assert local_yaml[_FLAG_FIELD] is True

    runtime_env = configuration_surface_path(repo_root, ".env")
    if runtime_env.exists():
        runtime_flags = _env_flags(runtime_env)
        assert set(runtime_flags) == expected
        assert runtime_flags[_FLAG_ENV] == "true"


def test_server_session_memory_switch_has_immediate_chinese_comments() -> None:
    repo_root = Path(__file__).resolve().parents[4]

    for path in environment_surfaces(repo_root):
        lines = path.read_text(encoding="utf-8").splitlines()
        index = next(i for i, line in enumerate(lines) if line.startswith(f"{_FLAG_ENV}="))
        comment = lines[index - 1]
        assert comment.startswith("#")
        assert "会话" in comment
        assert "归属" in comment


def test_server_memory_runtime_values_and_yaml_audit_mirrors() -> None:
    repo_root = Path(__file__).resolve().parents[4]
    runtime_text = local_environment_text(repo_root)
    runtime = _env_values_text(runtime_text) if runtime_text is not None else None
    example = _env_values(repo_root / ".env.example")
    local_config = local_application_config(repo_root)
    local_yaml = local_config["server_session_memory"] if local_config is not None else None
    example_yaml = yaml.safe_load(
        (repo_root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )["server_session_memory"]
    example_expected = {
        "SERVER_SESSION_MEMORY_MODE": "shadow",
        "SESSION_MEMORY_MAX_TURNS": "40",
        "SESSION_MEMORY_MAX_TOKENS": "4000",
        "SESSION_MEMORY_TURN_LEASE_SECONDS": "300",
    }

    assert {name: example[name] for name in example_expected} == example_expected
    example_yaml_expected = {
        "mode": "shadow",
        "max_turns": 40,
        "max_tokens": 4000,
        "turn_lease_seconds": 300,
    }
    assert example_yaml == example_yaml_expected
    local_expected = {**example_expected, "SERVER_SESSION_MEMORY_MODE": "primary"}
    local_yaml_expected = {**example_yaml_expected, "mode": "primary"}
    assert {name: runtime[name] for name in local_expected} == local_expected
    assert local_yaml == local_yaml_expected

    for path in environment_surfaces(repo_root):
        lines = path.read_text(encoding="utf-8").splitlines()
        for name in example_expected:
            index = next(i for i, line in enumerate(lines) if line.startswith(f"{name}="))
            assert lines[index - 1].startswith("#")


def _env_flags(path: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if line.startswith("FF_V2_") and "=" in line:
            key, value = line.split("=", 1)
            result[key] = value.strip().lower()
    return result


def _env_values(path: Path) -> dict[str, str]:
    return _env_values_text(path.read_text(encoding="utf-8"))


def _env_values_text(text: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            result[key] = value.strip()
    return result
