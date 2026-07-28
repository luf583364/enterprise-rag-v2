#!/usr/bin/env python3
"""Mirror one daily-retrospective Markdown file with backup and hash verification."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path


ALLOWED_NAMES = re.compile(r"^(?:\d{4}-\d{2}-\d{2}\.md|DAILY_TEMPLATE\.md)$")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def mirror(source: Path, mirror_root: Path) -> dict[str, str | bool | None]:
    source = source.resolve(strict=True)
    if not source.is_file() or not ALLOWED_NAMES.fullmatch(source.name):
        raise ValueError("source must be YYYY-MM-DD.md or DAILY_TEMPLATE.md")

    mirror_root.mkdir(parents=True, exist_ok=True)
    target = mirror_root / source.name
    source_hash = sha256(source)

    if target.exists() and sha256(target) == source_hash:
        return {
            "status": "unchanged",
            "source": str(source),
            "target": str(target),
            "sha256": source_hash,
            "backup": None,
            "verified": True,
        }

    backup: Path | None = None
    if target.exists():
        backup_dir = mirror_root / "_backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%dT%H%M%S%f")
        backup = backup_dir / f"{target.name}.{timestamp}.bak"
        shutil.copy2(target, backup)

    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=mirror_root, prefix=f".{source.name}.", suffix=".tmp", delete=False
        ) as temp_file:
            temp_path = Path(temp_file.name)
            with source.open("rb") as source_file:
                shutil.copyfileobj(source_file, temp_file)
            temp_file.flush()
            os.fsync(temp_file.fileno())
        os.replace(temp_path, target)
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()

    target_hash = sha256(target)
    if target_hash != source_hash:
        raise RuntimeError("mirror hash verification failed")

    return {
        "status": "copied",
        "source": str(source),
        "target": str(target),
        "sha256": source_hash,
        "backup": str(backup) if backup else None,
        "verified": True,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--mirror-root", required=True, type=Path)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    print(json.dumps(mirror(args.source, args.mirror_root), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
