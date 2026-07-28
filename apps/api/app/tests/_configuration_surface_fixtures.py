from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml


def environment_surfaces(repo_root: Path) -> tuple[Path, ...]:
    """Return the committed template plus an optional private runtime file."""

    return _existing(
        repo_root / ".env.example",
        repo_root / ".env",
    )


def local_environment_text(repo_root: Path) -> str | None:
    path = repo_root / ".env"
    return path.read_text(encoding="utf-8") if path.is_file() else None


def local_application_config(repo_root: Path) -> dict[str, Any] | None:
    path = repo_root / "apps" / "api" / "config" / "application.local.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else None


def application_config_surfaces(repo_root: Path) -> tuple[Path, ...]:
    config_dir = repo_root / "apps" / "api" / "config"
    return _existing(
        config_dir / "application.example.yaml",
        config_dir / "application.local.yaml",
    )


def _existing(required: Path, optional: Path) -> tuple[Path, ...]:
    if not required.is_file():
        raise AssertionError(f"required safe configuration template is missing: {required}")
    return (required, optional) if optional.is_file() else (required,)
