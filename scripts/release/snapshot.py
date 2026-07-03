"""P3-3: release snapshot (plan doc §P3-3).

Produces a manifest fingerprinting the running config + query catalog +
current index state, so `GET /api/admin/releases` has something real to
read. This script is the *only* way a release manifest is created — there is
no HTTP write route (release promotion stays a reviewed, out-of-band action,
run by a human or CI step).

`config_hash` deliberately excludes the `databases` block (real DB
credentials live there) — hashing wouldn't leak the password itself, but
excluding it removes any temptation to dictionary-attack a low-entropy
password against the published hash. Everything else is non-secret shape.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
API_ROOT = _REPO_ROOT / "apps" / "api"
DEFAULT_MANIFEST_DIR = _REPO_ROOT / "data" / "releases"


def _ensure_api_import_path() -> None:
    if str(API_ROOT) not in sys.path:
        sys.path.insert(0, str(API_ROOT))


def _sha256(payload: str) -> str:
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_manifest(*, notes: str = "") -> dict[str, Any]:
    _ensure_api_import_path()
    from app.core.app_config import get_app_config

    app_config = get_app_config()

    config_hash = _sha256(app_config.model_dump_json(exclude={"databases"}))
    catalog_hash = _sha256(
        json.dumps(
            [item.model_dump() for item in app_config.governed_query.catalog],
            sort_keys=True,
            ensure_ascii=False,
        )
    )
    index_fingerprint = _index_fingerprint()

    release_id = f"rel-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
    return {
        "release_id": release_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "config_hash": config_hash,
        "catalog_hash": catalog_hash,
        "index_fingerprint": index_fingerprint,
        "manifest_hash": _sha256(config_hash + catalog_hash + index_fingerprint),
        "active": True,
        "notes": notes,
    }


def _index_fingerprint() -> str:
    """Count-based fingerprint of KB/vector state — no raw chunk text ever
    enters this script, only (kb_id, vector_count) pairs."""
    _ensure_api_import_path()
    from app.application.container import Container

    try:
        container = Container()
        kbs = sorted(container.kb_registry.list(), key=lambda kb: kb.kb_id)
        parts = [f"{kb.kb_id}:{container.vector_store.count(kb.collection_name)}" for kb in kbs]
    except Exception:
        parts = []
    return _sha256("|".join(parts))


def write_manifest(manifest: dict[str, Any], manifest_dir: Path) -> Path:
    manifest_dir.mkdir(parents=True, exist_ok=True)
    # exactly one active=True at a time: deactivate every existing manifest first
    for existing in manifest_dir.glob("*.json"):
        data = json.loads(existing.read_text(encoding="utf-8"))
        if data.get("active"):
            data["active"] = False
            existing.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    path = manifest_dir / f"{manifest['release_id']}.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_MANIFEST_DIR)
    parser.add_argument("--notes", default="")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    manifest = build_manifest(notes=args.notes)
    path = write_manifest(manifest, args.out_dir)
    print(f"wrote release manifest {manifest['release_id']} -> {path}")


if __name__ == "__main__":
    main()
