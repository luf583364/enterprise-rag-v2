"""Copy only raw V1 assets into the V2 raw-data area.

Allowed assets are source documents, MySQL dumps, bad-case files, prompts, and
configuration templates. Derived artifacts such as vector stores, old logs,
caches, virtualenvs, and node_modules are deliberately excluded.
"""

from __future__ import annotations

import argparse
import filecmp
import shutil
from dataclasses import dataclass
from pathlib import Path

ALLOWED_SUFFIXES = {
    ".cfg",
    ".csv",
    ".docx",
    ".ini",
    ".json",
    ".jsonl",
    ".md",
    ".pdf",
    ".sql",
    ".toml",
    ".txt",
    ".xlsx",
    ".yaml",
    ".yml",
}
ALLOWED_NAMES = {".env.example"}
EXCLUDED_PARTS = {
    ".git",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "__pycache__",
    "cache",
    "caches",
    "chroma",
    "chroma_db",
    "generated_indexes",
    "logs",
    "node_modules",
    "old_logs",
    "old_vector_store",
    "qdrant",
    "vector_store",
    "vectors",
    "venv",
}


@dataclass(frozen=True)
class CopyStats:
    copied: int = 0
    skipped_same: int = 0
    excluded: int = 0


def copy_raw_documents(source: Path, dest: Path, dry_run: bool) -> CopyStats:
    source = source.resolve()
    dest = dest.resolve()
    if not source.exists():
        raise FileNotFoundError(f"source does not exist: {source}")

    copied = 0
    skipped_same = 0
    excluded = 0

    for src in _iter_files(source):
        relative = src.relative_to(source)
        target = dest / relative
        if _is_excluded(relative) or not _is_allowed_asset(src):
            excluded += 1
            print(f"exclude {relative}")
            continue

        if target.exists() and filecmp.cmp(src, target, shallow=False):
            skipped_same += 1
            print(f"skip same {relative}")
            continue

        copied += 1
        action = "DRY-RUN copy" if dry_run else "copy"
        print(f"{action} {relative}")
        if not dry_run:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target)

    print(f"summary copied={copied} skipped_same={skipped_same} excluded={excluded}")
    return CopyStats(copied=copied, skipped_same=skipped_same, excluded=excluded)


def _iter_files(source: Path) -> list[Path]:
    if source.is_file():
        return [source]
    return [path for path in source.rglob("*") if path.is_file()]


def _is_excluded(relative: Path) -> bool:
    return any(part.lower() in EXCLUDED_PARTS for part in relative.parts)


def _is_allowed_asset(path: Path) -> bool:
    name = path.name.lower()
    if name in ALLOWED_NAMES:
        return True
    suffixes = [suffix.lower() for suffix in path.suffixes]
    if suffixes[-2:] == [".sql", ".gz"]:
        return True
    return bool(suffixes and suffixes[-1] in ALLOWED_SUFFIXES)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("data/legacy_backup"))
    parser.add_argument("--dest", type=Path, default=Path("data/raw"))
    parser.add_argument("--dry-run", action="store_true")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    copy_raw_documents(source=args.source, dest=args.dest, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
