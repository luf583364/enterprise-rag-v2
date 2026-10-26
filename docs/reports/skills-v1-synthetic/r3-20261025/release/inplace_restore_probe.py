"""Prove source restore on a NEW synthetic file copy, never the actual worktree."""
from pathlib import Path
from datetime import datetime, UTC
import hashlib
import json
import os
import py_compile
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(ROOT / "scripts/release"))
from office_maintenance_bundle import tree_manifest


def identity(files):
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def copy_files(source, destination, names):
    for name in names:
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / name, target)


def exact(directory, manifest):
    if tree_manifest(directory) != manifest:
        raise ValueError("source changed or undeclared dirty files present; refuse restore")


def restore_probe(variant="v2"):
    if variant not in {"v2", "v3"}:
        raise ValueError("known frozen target required")
    base = ROOT / ("artifacts/r2-release/inplace-source-restore-r3" if variant == "v2" else "artifacts/r2-release/inplace-source-restore-r3-v3")
    if base.exists():
        raise ValueError("fresh self-owned source-copy directory required")
    new = ROOT / ("artifacts/r2-release/target-20261025-r3-" + variant)
    old = ROOT / "artifacts/r2-release/rollback-source-20261025-r3"
    newer = json.loads((new / "manifest.json").read_text())["files"]
    older = json.loads((old / "manifest.json").read_text())["files"]
    assert not set(older) - set(newer)
    changed = sorted(name for name in set(newer) & set(older) if newer[name] != older[name])
    added = sorted(set(newer) - set(older))
    live, backup, preserved = (base / name for name in ("deployment-copy", "backup-target", "preserved-new-files"))
    copy_files(new / "source", live, newer)
    exact(live, newer)
    copy_files(live, backup, tree_manifest(live))
    exact(backup, newer)
    exact(live, newer)  # Refuse a write occurring after backup, before restore.
    for name in added:
        source, target = live / name, preserved / name
        if not source.resolve().is_relative_to(live.resolve()) or not target.resolve().is_relative_to(base.resolve()):
            raise ValueError("source move leaves the owned rehearsal")
        assert source.is_file() and not target.exists()
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(source, target)  # Move only the declared new files, no recursive deletion/move.
    copy_files(old / "source", live, changed)
    exact(live, older)
    old_observed = identity(tree_manifest(live))
    exact(backup, newer)
    # Undo the rehearsal using its own preserved source backup.
    copy_files(backup, live, changed)
    for name in added:
        source, target = preserved / name, live / name
        assert source.resolve().is_relative_to(base.resolve()) and target.resolve().is_relative_to(live.resolve())
        assert source.is_file() and not target.exists()
        os.replace(source, target)
    exact(live, newer)
    new_observed = identity(tree_manifest(live))
    sentinel = live / "undeclared-local-note.txt"
    sentinel.write_text("synthetic dirty file, preserved and not part of either release", encoding="utf-8")
    with_dirty = tree_manifest(live)
    copy_files(live, base / "backup-with-dirty", with_dirty)
    exact(base / "backup-with-dirty", with_dirty)
    rejected = False
    try:
        exact(live, newer)
    except ValueError:
        rejected = True
    assert rejected and tree_manifest(live) == with_dirty
    # A declared file changed after backup is also refused, and the drift is left intact.
    drift = live / changed[0]
    drift.write_bytes(drift.read_bytes() + b"\n# synthetic post-backup drift\n")
    drifted = tree_manifest(live)
    rejected_drift = False
    try:
        exact(live, with_dirty)
    except ValueError:
        rejected_drift = True
    assert rejected_drift and tree_manifest(live) == drifted
    return {"status": "passed", "input_target": str(new), "synthetic_copy_only": True, "real_worktree_modified": False,
        "frozen_bundles_modified": False, "baseline_startup_reused": True,
        "changed_files_restored": changed, "added_files_preserved_and_restored": added,
        "backup_target_sha256": identity(tree_manifest(backup)), "restored_a479_sha256": old_observed,
        "returned_target_sha256": new_observed, "undeclared_dirty_file_refused": rejected,
        "synthetic_dirty_file_preserved_in_own_backup": True, "post_backup_declared_write_refused": rejected_drift,
        "backup_is_real_complete_dirty_worktree": False,
        "production_precondition": "separately preserve actual full dirty worktree and patch; refuse any new writes; specific source-restore authorization required",
        "models": 0, "http_requests": 0, "shared_operations": 0}


def cache_probe():
    base = ROOT / "artifacts/r2-release/pycache-prefix-probe-r3"
    if base.exists():
        raise ValueError("fresh self-owned cache probe directory required")
    base.mkdir()
    source = base / "cache_fixture.py"
    source.write_text("VALUE='cache'\n", encoding="ascii")
    before = source.stat()
    py_compile.compile(str(source), doraise=True)
    source.write_text("VALUE='truth'\n", encoding="ascii")
    os.utime(source, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert source.stat().st_size == before.st_size
    code = "import cache_fixture,json,sys; print(json.dumps({'value':cache_fixture.VALUE,'prefix':sys.pycache_prefix,'dont_write':sys.dont_write_bytecode}))"
    old = subprocess.check_output([sys.executable, "-B", "-c", code], cwd=base, text=True)
    empty = base / "fresh-read-prefix"
    empty.mkdir()
    assert not list(empty.iterdir())
    fresh = subprocess.check_output([sys.executable, "-B", "-X", "pycache_prefix=" + str(empty), "-c", code], cwd=base, text=True)
    old, fresh = json.loads(old), json.loads(fresh)
    assert old["value"] == "cache" and fresh["value"] == "truth"
    assert old["dont_write"] and fresh["dont_write"] and not list(empty.iterdir())
    return {"status": "passed", "synthetic_fixture_only": True, "same_size_same_mtime": True,
        "B_alone_reads_existing_cache": old, "B_with_new_empty_prefix_reads_source": fresh,
        "prefix_remains_empty": True, "real_worktree_modified": False, "models": 0, "http_requests": 0}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--variant", choices=("v2", "v3"), default="v2")
    args = parser.parse_args()
    destination = Path(__file__).resolve().parent
    result = {"recorded_at": datetime.now(UTC).isoformat(), "source_restore": restore_probe(args.variant)}
    if args.variant == "v2":
        result["cache_read_boundary"] = cache_probe()
    else:
        result["cache_read_boundary_reused"] = "inplace-source-restore.json"
    output = "inplace-source-restore.json" if args.variant == "v2" else "inplace-source-restore-v3.json"
    (destination / output).write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
