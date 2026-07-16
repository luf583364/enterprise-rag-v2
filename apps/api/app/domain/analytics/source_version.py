"""Stable content identity for read-only analytics snapshots."""

from __future__ import annotations

import hashlib
from pathlib import Path


def file_source_version(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError:
        return f"{path.name}:unavailable"
    return f"{path.name}:sha256:{digest.hexdigest()}"
