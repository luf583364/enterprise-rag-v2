"""P7-3 retention pruning (skeleton — Codex implements, signatures frozen).

Removes observability data older than the retention window:
- JSONL sink lines (queries.jsonl / audit.jsonl / spans.jsonl) whose `ts`
  (or `start_ts` for spans) is older than the cutoff,
- delivered outbox rows (delivered_at older than cutoff),
- evidence rows (created_at older than cutoff).

HARD RULE (iron law #9): undelivered outbox rows are NEVER pruned regardless
of age — they are the must-not-lose class; a stuck row is a bug to fix, not
data to expire. The gate test pins this.

Offline maintenance script — never imported by the serving path.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
API_ROOT = _REPO_ROOT / "apps" / "api"


def _ensure_api_import_path() -> None:
    if str(API_ROOT) not in sys.path:
        sys.path.insert(0, str(API_ROOT))


def prune_jsonl_file(path: Path, cutoff_iso: str, *, ts_field: str = "ts") -> tuple[int, int]:
    """Rewrite `path` keeping only lines whose ts_field >= cutoff_iso (ISO
    strings compare lexicographically — same trick the sink's `since` filter
    uses). Returns (kept, removed). Missing file → (0, 0). Malformed lines
    are KEPT (never destroy data we can't parse)."""
    raise NotImplementedError("P7-3 Codex")


def prune_sqlite(database_url: str, cutoff_iso: str) -> dict[str, int]:
    """Delete delivered outbox rows and evidence rows older than the cutoff.
    Returns {"outbox_delivered_removed": n, "evidence_removed": n}. Must not
    touch undelivered outbox rows (see module docstring)."""
    raise NotImplementedError("P7-3 Codex")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=None, help="override Settings default")
    parser.add_argument("--log-dir", type=Path, default=None)
    parser.add_argument("--database-url", default=None)
    return parser


def main() -> None:
    """Resolve defaults from Settings (observability_retention_days — Codex
    adds the field, default 30; observability_log_dir; database_url), compute
    cutoff = now - days, run both pruners, print a summary line per target."""
    raise NotImplementedError("P7-3 Codex")


if __name__ == "__main__":
    main()
