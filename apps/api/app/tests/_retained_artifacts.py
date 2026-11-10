"""Resolve optional local artifacts used by historical replay tests."""

from pathlib import Path

import pytest


def retained_artifact(path: Path) -> Path:
    if not path.is_file():
        pytest.skip(f"Historical replay requires a retained local artifact: {path.name}")
    return path
