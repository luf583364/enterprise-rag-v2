"""Placeholder CLI for copying raw V1 assets into V2.

Real implementation lands across P0/P2 in docs/migration/execution_plan.md.
The migration is expected to copy only raw documents, MySQL schema/data, bad
cases, and configuration templates. It must not copy venv, node_modules, old
vector stores, old chunks, caches, or old logs.
"""

from __future__ import annotations

import argparse
from pathlib import Path


def copy_raw_documents(source: Path, dest: Path, dry_run: bool) -> None:
    """Copy raw assets from `source` to `dest` once P0/P2 owns the behavior."""

    raise NotImplementedError("See docs/migration/execution_plan.md P0/P2")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("data/legacy_backup"))
    parser.add_argument("--dest", type=Path, default=Path("data/raw"))
    parser.add_argument("--dry-run", action="store_true")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    try:
        copy_raw_documents(source=args.source, dest=args.dest, dry_run=args.dry_run)
    except NotImplementedError as exc:
        raise SystemExit(f"NotImplementedError: {exc}") from None


if __name__ == "__main__":
    main()
