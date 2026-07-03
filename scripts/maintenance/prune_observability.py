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
import json
import sys
from datetime import datetime, timedelta, timezone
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
    if not path.exists():
        return (0, 0)
    kept_lines: list[str] = []
    removed = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            kept_lines.append(line)
            continue
        value = payload.get(ts_field)
        if not isinstance(value, str) or value >= cutoff_iso:
            kept_lines.append(line)
        else:
            removed += 1
    path.write_text(
        "".join(f"{line}\n" for line in kept_lines),
        encoding="utf-8",
        newline="\n",
    )
    return (len(kept_lines), removed)


def prune_sqlite(database_url: str, cutoff_iso: str) -> dict[str, int]:
    """Delete delivered outbox rows and evidence rows older than the cutoff.
    Returns {"outbox_delivered_removed": n, "evidence_removed": n}. Must not
    touch undelivered outbox rows (see module docstring)."""
    _ensure_api_import_path()
    from sqlalchemy import delete

    from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
    from app.infrastructure.persistence.tables import EvidenceRow, OutboxRow

    engine = make_engine(database_url)
    init_db(engine)
    sessions = make_session_factory(engine)
    with sessions() as session:
        outbox_result = session.execute(
            delete(OutboxRow)
            .where(OutboxRow.delivered_at.is_not(None))
            .where(OutboxRow.delivered_at < cutoff_iso)
        )
        evidence_result = session.execute(
            delete(EvidenceRow).where(EvidenceRow.created_at < cutoff_iso)
        )
        session.commit()
    return {
        "outbox_delivered_removed": int(outbox_result.rowcount or 0),
        "evidence_removed": int(evidence_result.rowcount or 0),
    }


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
    _ensure_api_import_path()
    from app.core.config import get_settings

    args = build_parser().parse_args()
    settings = get_settings()
    days = args.days if args.days is not None else settings.observability_retention_days
    cutoff_iso = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    log_dir = args.log_dir or Path(settings.observability_log_dir)
    database_url = args.database_url or settings.database_url

    for filename, ts_field in (
        ("queries.jsonl", "ts"),
        ("audit.jsonl", "ts"),
        ("spans.jsonl", "start_ts"),
    ):
        kept, removed = prune_jsonl_file(log_dir / filename, cutoff_iso, ts_field=ts_field)
        print(f"{filename}: kept={kept} removed={removed}")
    counts = prune_sqlite(database_url, cutoff_iso)
    print(
        "sqlite: "
        f"outbox_delivered_removed={counts['outbox_delivered_removed']} "
        f"evidence_removed={counts['evidence_removed']}"
    )


if __name__ == "__main__":
    main()
