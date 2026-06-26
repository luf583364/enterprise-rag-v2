"""Placeholder CLI for rebuilding derived indexes.

Real implementation lands across P2/P5 in docs/migration/execution_plan.md.
V2 rebuilds vectors, chunks, table-fact indexes, and caches from raw assets
instead of copying derived artifacts from V1.
"""

from __future__ import annotations

import argparse
from pathlib import Path


def rebuild_indexes(source: Path, index_dir: Path, dry_run: bool) -> None:
    """Rebuild derived indexes once P2/P5 owns the behavior."""

    raise NotImplementedError("See docs/migration/execution_plan.md P2/P5")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("data/raw"))
    parser.add_argument("--index-dir", type=Path, default=Path("data/generated_indexes"))
    parser.add_argument("--dry-run", action="store_true")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    try:
        rebuild_indexes(source=args.source, index_dir=args.index_dir, dry_run=args.dry_run)
    except NotImplementedError as exc:
        raise SystemExit(f"NotImplementedError: {exc}") from None


if __name__ == "__main__":
    main()
