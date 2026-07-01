"""P4 flywheel — export bad-cases to train candidates (offline, never live path).

Reads a JSONL of bad-case records (as written by the observability BadCaseStore /
JsonlSink), filters by status, and emits candidate rows for review. Promotion into
the train set is a *separate* gated step: `promote_train_cases.py` (iron law #3/#4).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def export_badcases(source: Path, out: Path, *, status: str | None = None) -> int:
    rows = []
    for line in source.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        record = json.loads(line)
        if status and record.get("status") != status:
            continue
        rows.append(
            {
                "query": record.get("query", ""),
                "label": record.get("label", ""),
                "case_id": record.get("case_id", ""),
            }
        )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8"
    )
    return len(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path, help="bad-case JSONL")
    parser.add_argument("--out", required=True, type=Path, help="candidate JSONL out")
    parser.add_argument("--status", default=None, help="filter: pending|promoted")
    args = parser.parse_args()
    n = export_badcases(args.source, args.out, status=args.status)
    print(f"exported {n} candidates -> {args.out}")


if __name__ == "__main__":
    main()
