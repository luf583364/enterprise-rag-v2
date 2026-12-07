"""P3-3/P6: release snapshot (plan docs §P3-3 + platform_vision_p6plus §7).

Produces a manifest fingerprinting the running config + query catalog +
current index state + (P6) git commit, prompt version, and the configured
model stack, so `GET /api/admin/releases` has something real to read and the
live request path has a release_id to stamp onto every Trace/Audit record.
This script is the *only* way a release manifest is created — there is no
HTTP write route (release promotion stays a reviewed, out-of-band action,
run by a human or CI step).

`config_hash` deliberately excludes the `databases` block (real DB
credentials live there) — hashing wouldn't leak the password itself, but
excluding it removes any temptation to dictionary-attack a low-entropy
password against the published hash. Everything else is non-secret shape.

`index_map` is a per-KB *placeholder proxy* (hash of kb_id + collection +
vector count), not a real index version — real per-KB index versioning is
P8's job; this field is shaped so P8 can swap real version ids in without
another manifest-format change.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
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
    from app.application.observability.release_service import compute_manifest_hash
    from app.core.app_config import get_app_config
    from app.core.config import get_settings

    app_config = get_app_config()
    settings = get_settings()

    config_hash = _sha256(app_config.model_dump_json(exclude={"databases"}))
    catalog_hash = _sha256(
        json.dumps(
            [item.model_dump() for item in app_config.governed_query.catalog],
            sort_keys=True,
            ensure_ascii=False,
        )
    )

    manifest: dict[str, Any] = {
        "release_id": f"rel-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "config_hash": config_hash,
        "catalog_hash": catalog_hash,
        "index_map": _index_map(),
        "git_commit": _git_commit(),
        "prompt_version": settings.prompt_version,
        "model": _model_stack(app_config, settings),
        "active": True,
        "notes": notes,
    }
    manifest["manifest_hash"] = compute_manifest_hash(manifest)
    return manifest


def _git_commit() -> str:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=_REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=10,
        )
        return result.stdout.strip() if result.returncode == 0 else ""
    except OSError:
        return ""


def _model_stack(app_config: Any, settings: Any) -> dict[str, str]:
    """The configured (not probed) model stack. `reranker` reflects the
    retrieval.reranker config block: the model directory name when enabled and
    present on disk, "none" otherwise (same graceful-absence rule as the
    factory in app/infrastructure/rerank/factory.py)."""
    glm = app_config.llm.get("glm", {}) if isinstance(app_config.llm, dict) else {}
    has_llm_key = bool(str(glm.get("api_key") or "").strip())
    if settings.embedding_zhipu_api_key:
        embedding = settings.embedding_zhipu_model
    else:
        embedding = settings.embedding_local_model_name or "none"
    return {
        "llm": str(glm.get("model") or "glm-4-flash") if has_llm_key else "none",
        "embedding": embedding,
        "reranker": _reranker_name(app_config),
    }


def _reranker_name(app_config: Any) -> str:
    retrieval = app_config.retrieval if isinstance(app_config.retrieval, dict) else {}
    cfg = retrieval.get("reranker") if isinstance(retrieval, dict) else None
    if not isinstance(cfg, dict) or not cfg.get("enabled", False):
        return "none"
    model_path = str(cfg.get("model_path") or "").strip()
    if not model_path or not Path(model_path).exists():
        return "none"
    return Path(model_path).name


def _index_map() -> dict[str, str]:
    """Per-KB active index version ids; legacy KBs use the explicit marker."""
    _ensure_api_import_path()
    from app.application.bootstrap.container import Container

    try:
        container = Container()
        kbs = sorted(container.kb_registry.list(), key=lambda kb: kb.kb_id)
        registry = getattr(container, "index_registry", None)
        result: dict[str, str] = {}
        for kb in kbs:
            active = registry.active_version(kb.kb_id) if registry is not None else None
            result[kb.kb_id] = str(active["index_id"]) if active is not None else "legacy"
        return result
    except Exception:
        return {}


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
