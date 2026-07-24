"""Run the immutable EE-01 catalogue gate and every referenced behavior guard."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
CATALOGUE = ROOT / "tests" / "evaluation" / "execution_evidence_frozen_eval_v1.jsonl"
API_ROOT = ROOT / "apps" / "api"


def _guard_nodeids() -> list[str]:
    nodeids: set[str] = set()
    for line in CATALOGUE.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        case = json.loads(line)
        for nodeid in case["guard_nodeids"]:
            prefix = "apps/api/"
            if not nodeid.startswith(prefix):
                raise ValueError(f"guard node must be inside apps/api: {nodeid}")
            nodeids.add(nodeid[len(prefix) :])
    return sorted(nodeids)


def main() -> int:
    command = [
        sys.executable,
        "-m",
        "pytest",
        "../../tests/evaluation/test_execution_evidence_frozen_eval.py",
        *_guard_nodeids(),
        "-q",
    ]
    return subprocess.run(command, cwd=API_ROOT, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
