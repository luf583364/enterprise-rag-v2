"""P3-3: release manifest read service (plan doc §P3-3).

Manifests are created only by scripts/release/snapshot.py — this module only
ever reads. `list_releases` recomputes each manifest's hash from its own
config_hash/catalog_hash/index_fingerprint fields and drops any file whose
manifest_hash doesn't match (corrupted or hand-edited manifests never surface
over the API)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from app.schemas.console import ReleaseInfo


def list_releases(manifest_dir: str | Path) -> list[ReleaseInfo]:
    directory = Path(manifest_dir)
    if not directory.exists():
        return []
    releases: list[ReleaseInfo] = []
    for path in sorted(directory.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if not _hash_matches(data):
            continue
        releases.append(
            ReleaseInfo(
                release_id=data["release_id"],
                created_at=data["created_at"],
                manifest_hash=data["manifest_hash"],
                active=bool(data.get("active", False)),
                notes=data.get("notes", ""),
            )
        )
    releases.sort(key=lambda release: release.created_at, reverse=True)
    return releases


def _hash_matches(data: dict) -> bool:
    combined = (
        str(data.get("config_hash", ""))
        + str(data.get("catalog_hash", ""))
        + str(data.get("index_fingerprint", ""))
    )
    expected = "sha256:" + hashlib.sha256(combined.encode("utf-8")).hexdigest()
    return expected == data.get("manifest_hash")
