"""Placeholder CLI for release smoke testing.

Real implementation lands in P5 in docs/migration/execution_plan.md, after the
chat pipeline, retrieval, observability, UI, and rollout checklist exist.
"""

from __future__ import annotations

import argparse


def run_smoke_test(base_url: str) -> None:
    """Run release smoke checks once P5 owns the behavior."""

    raise NotImplementedError("See docs/migration/execution_plan.md P5")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:5100")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    try:
        run_smoke_test(base_url=args.base_url)
    except NotImplementedError as exc:
        raise SystemExit(f"NotImplementedError: {exc}") from None


if __name__ == "__main__":
    main()
