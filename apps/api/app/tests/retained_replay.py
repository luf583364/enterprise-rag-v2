"""Access to private historical captures that are not distributed with the repository."""

from pathlib import Path

import pytest


def retained_replay_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        pytest.skip(f"Private replay unavailable: {path.name}")
