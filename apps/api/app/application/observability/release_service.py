"""P3-3/P6: release manifest read service.

Manifests are created only by scripts/release/snapshot.py — this module only
ever reads. `list_releases` recomputes each manifest's hash from its own
content fields and drops any file whose manifest_hash doesn't match
(corrupted or hand-edited manifests never surface over the API).

P6 adds `current_release_id()`: the reproducibility spine's per-process pin.
The Container reads it once at startup and stamps it onto every
QueryLogRecord/AuditRecord — a running process pins the release that was
active when it started (matching the platform doc's "each request pins a
release_id"; picking up a newer snapshot requires a restart, which is the
point of an immutable-release model, not a limitation of it).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from app.schemas.console import ReleaseInfo

# Every content field a manifest_hash covers (P6 formula). `active` and
# `notes` are deliberately outside the hash: the snapshot script flips other
# manifests' `active` after they were written, and notes are freeform
# annotations — neither changes what the release *is*.
_HASHED_FIELDS = (
    "config_hash",
    "catalog_hash",
    "index_map",
    "git_commit",
    "prompt_version",
    "model",
)


def compute_manifest_hash(data: dict) -> str:
    payload = json.dumps(
        {field: data.get(field, "") for field in _HASHED_FIELDS},
        sort_keys=True,
        ensure_ascii=False,
    )
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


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
        if compute_manifest_hash(data) != data.get("manifest_hash"):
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


def current_release_id(manifest_dir: str | Path) -> str | None:
    """The active, hash-verified release — None when no snapshot exists yet
    (fresh dev environments keep working; records just carry release_id=None)."""
    return next(
        (release.release_id for release in list_releases(manifest_dir) if release.active), None
    )
