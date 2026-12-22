"""Score previously unseen monthly questions without a model, service or user data.

This checks the verified slot resolver only. It never reads answers or sends a
question. The attachment chat path is covered separately by the synthetic tests.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps/api"))

from app.domain.query_routing.attachment_order_question import attachment_order_question  # noqa: E402

DEFAULT = ROOT / "tests/evaluation/attachment_monthly_sales_holdout.jsonl"
SEALED = {
    DEFAULT.with_name(
        "attachment_sales_unseen.jsonl"
    ): "8a361c933938df277523e236ad6df6f661b84286fc0a3836b7274bda8c2c6aa2",
    DEFAULT: "9ca97372e5485dd52bdaf789244894f9b1b6e184a0be36af914ee7c39e30c8cf",
    DEFAULT.with_name(
        "attachment_sales_transfer_holdout.jsonl"
    ): "b2da5d4bce98f7e02e8ce8fa7928aa59e52003bf0274d582fbc97a2f0580b939",
}


def project(query: str):
    intent = attachment_order_question(query)
    if intent is None:
        return None
    result = {
        "month": intent.month.isoformat()[:7],
        "through": intent.through.isoformat()[:7] if intent.through else None,
        "comparisons": list(intent.comparisons),
    }
    if (intent.metric, intent.operation, intent.unit) != ("sales_amount_cny", "sum", "万元"):
        result["unexpected_measure"] = True
    if intent.dimension or intent.payable or intent.details or intent.churn or intent.causes:
        result["unexpected_scope"] = True
    return result


def score(path: Path) -> dict:
    content = path.read_bytes()
    digest = hashlib.sha256(content).hexdigest()
    pinned = SEALED.get(path.resolve())
    if (
        pinned
        and digest != pinned
        and hashlib.sha256(content.replace(b"\r\n", b"\n")).hexdigest() != pinned
    ):
        raise ValueError("The sealed evaluation set has changed.")
    seen = set()
    misses = []
    positives = unsafe = 0
    for line, raw in enumerate(content.decode("utf-8-sig").splitlines(), 1):
        case = json.loads(raw)
        query, expected = case["query"], case["expect"]
        if not query.strip() or query in seen:
            raise ValueError(f"Missing or repeated question on line {line}")
        seen.add(query)
        if expected is not None:
            positives += 1
            if set(expected) != {"month", "through", "comparisons"}:
                raise ValueError(f"Invalid expectation on line {line}")
        actual = project(query)
        if actual != expected:
            unsafe += int(expected is None)
            misses.append({"line": line, "expected": expected, "observed": actual})
    if not 0 < positives < len(seen):
        raise ValueError("Supply both supported and out-of-scope cases.")
    return {
        "sha256": digest,
        "supported": positives,
        "matched": positives - (len(misses) - unsafe),
        "out_of_scope": len(seen) - positives,
        "false_accepts": unsafe,
        "mismatches": misses,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=DEFAULT)
    args = parser.parse_args()
    result = score(args.cases)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(bool(result["mismatches"]))


if __name__ == "__main__":
    sys.exit(main())
