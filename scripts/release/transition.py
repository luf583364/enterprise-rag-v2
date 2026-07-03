"""P10-3: release state transitions (skeleton — Codex implements).

Deliberately light (source doc §19 defers the full validate/approve/shadow/
canary machine to multi-operator time): three operations over the manifest
dir that scripts/release/snapshot.py writes —

  activate <release_id>   flip that manifest active=True, everything else False
  retire <release_id>     active → retired (status recorded in the manifest;
                          a retired release keeps its file — rollback asset)
  rollback                re-activate the most recently retired release

Every operation enqueues a kind="release_op" outbox record (P7-1's dispatch
table already routes it to sink.record_audit with query_type="release_op") —
release changes are must-not-lose audit class (iron law #9). No HTTP write
route exists or will exist for these (P3-3 precedent).

State names align with the source doc so the P10+ machine can extend them;
`active`/`retired` are the only ones a solo operator needs today.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
API_ROOT = _REPO_ROOT / "apps" / "api"
DEFAULT_MANIFEST_DIR = _REPO_ROOT / "data" / "releases"


def _ensure_api_import_path() -> None:
    if str(API_ROOT) not in sys.path:
        sys.path.insert(0, str(API_ROOT))


def activate(release_id: str, manifest_dir: Path, outbox: Any | None = None) -> None:
    """Set active=True on that manifest, False on all others; write the
    release_op outbox record (op=activate). Hash-verify the target manifest
    first — activating a corrupted manifest must fail loudly, and the
    manifest_hash stays valid afterward because `active` is outside the hash
    (release_service._HASHED_FIELDS). KeyError for unknown release_id."""
    raise NotImplementedError("P10-3 Codex")


def retire(release_id: str, manifest_dir: Path, outbox: Any | None = None) -> None:
    """active → retired for that manifest (adds/sets `status: retired`,
    active=False). ValueError when it wasn't the active one."""
    raise NotImplementedError("P10-3 Codex")


def rollback(manifest_dir: Path, outbox: Any | None = None) -> str:
    """Re-activate the most recently retired release (by created_at), retiring
    the currently active one. Returns the re-activated release_id.
    RuntimeError when there is nothing to roll back to."""
    raise NotImplementedError("P10-3 Codex")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("op", choices=["activate", "retire", "rollback"])
    parser.add_argument("release_id", nargs="?", default=None)
    parser.add_argument("--manifest-dir", type=Path, default=DEFAULT_MANIFEST_DIR)
    return parser


def main() -> None:
    """Wire args → the three ops; build the outbox from Settings when
    PERSISTENCE_BACKEND=sqlite (else pass None — ops still work, audit is
    best-effort direct sink write in that case). Print the resulting active
    release_id."""
    raise NotImplementedError("P10-3 Codex")


if __name__ == "__main__":
    main()
