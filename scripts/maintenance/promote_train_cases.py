"""P4 flywheel — promote candidates into the train set, gated by isolation.

Iron law #3: a candidate that overlaps the frozen eval (exact / normalized, or
literal Jaccard >= 0.8) is BLOCKED — it must never leak into train. Iron law #4:
this is offline and human-run; the live path never touches these files.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_API = Path(__file__).resolve().parents[2] / "apps" / "api"
if str(_API) not in sys.path:
    sys.path.insert(0, str(_API))

from app.domain.observability.badcase import IsolationBlocked, assert_isolated  # noqa: E402


def _frozen_inputs(frozen: Path) -> list[str]:
    out: list[str] = []
    for line in frozen.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        payload = json.loads(line)
        value = payload.get("input")
        query = value.get("query") if isinstance(value, dict) else value
        if isinstance(query, str):
            out.append(query)
            continue
        # EE-01 stores only non-sensitive semantic shapes. They still form an
        # isolation boundary and must not silently disappear from promotion.
        query_shape = payload.get("query_shape")
        if isinstance(query_shape, str):
            out.append(query_shape)
    return out


def promote(candidates: Path, frozen: Path, out: Path) -> tuple[int, int]:
    frozen_inputs = _frozen_inputs(frozen)
    promoted, blocked = [], 0
    for line in candidates.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        try:
            assert_isolated(row.get("query", ""), frozen_inputs)
        except IsolationBlocked as exc:
            blocked += 1
            print(
                f"BLOCKED (isolation): {row.get('query', '')!r} — {exc.reason}",
                file=sys.stderr,
            )
            continue
        promoted.append(row)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in promoted), encoding="utf-8"
    )
    return len(promoted), blocked


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidates", required=True, type=Path)
    parser.add_argument("--frozen", required=True, type=Path, help="frozen eval JSONL")
    parser.add_argument("--out", required=True, type=Path, help="train JSONL out")
    args = parser.parse_args()
    promoted, blocked = promote(args.candidates, args.frozen, args.out)
    print(f"promoted {promoted}, blocked {blocked} (isolation) -> {args.out}")


if __name__ == "__main__":
    main()
