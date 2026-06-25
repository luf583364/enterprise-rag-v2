"""V2 regression suite — table-driven over regression_cases_v2.jsonl.

Two layers:
1. test_cases_wellformed — validates the case file itself (runs and PASSES now;
   guards the suite against malformed/duplicate cases).
2. test_case_behavior — parametrized over every case; currently SKIPPED with the
   phase that will implement it. As P1–P4 land, wire `run_case()` to the V2
   pipeline and drop the skip — the suite then enforces the "不可退化清单".

Each case binds to a problem id in docs/migration/v1_risk_register.md via `guards`.
Gate thresholds (see README.md): P0 must be 100%, P1 >= 95%.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

CASES_PATH = Path(__file__).parent / "regression_cases_v2.jsonl"
ALLOWED_GROUPS = {"context", "routing", "table_fact", "db", "sse", "observability", "ui"}
ALLOWED_PRIORITY = {"P0", "P1", "P2"}
ALLOWED_PHASE = {"P1", "P2", "P3", "P4"}


def load_cases() -> list[dict]:
    cases: list[dict] = []
    for i, line in enumerate(CASES_PATH.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            cases.append(json.loads(line))
        except json.JSONDecodeError as exc:  # pragma: no cover - defensive
            raise AssertionError(f"line {i} is not valid JSON: {exc}") from exc
    return cases


CASES = load_cases()


def test_cases_wellformed():
    assert CASES, "no regression cases loaded"
    seen: set[str] = set()
    for c in CASES:
        cid = c.get("id")
        assert cid, f"case missing id: {c}"
        assert cid not in seen, f"duplicate case id: {cid}"
        seen.add(cid)
        assert c.get("group") in ALLOWED_GROUPS, f"{cid}: bad group {c.get('group')}"
        assert c.get("priority") in ALLOWED_PRIORITY, f"{cid}: bad priority"
        assert c.get("phase") in ALLOWED_PHASE, f"{cid}: bad phase"
        assert c.get("guards"), f"{cid}: must bind to a risk-register problem id"
        assert isinstance(c.get("input"), str) and c["input"], f"{cid}: missing input"
        assert isinstance(c.get("expect"), dict) and c["expect"], f"{cid}: missing expect"
        assert isinstance(c.get("acceptance"), str) and c["acceptance"], f"{cid}: missing acceptance"


def test_coverage_has_p0_per_critical_group():
    # Every group that can break the product must carry at least one P0 case.
    p0_groups = {c["group"] for c in CASES if c["priority"] == "P0"}
    for g in {"context", "routing", "table_fact", "db", "sse"}:
        assert g in p0_groups, f"group {g} has no P0 regression case"


def run_case(case: dict) -> dict:
    """Drive the V2 pipeline for `case` and return its observed outcome.

    Not implemented yet — wired in P1+ once apps/api exposes the chat pipeline.
    Will assert outcome against `case['expect']`.
    """
    raise NotImplementedError


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_case_behavior(case: dict):
    pytest.skip(f"V2 pipeline not implemented yet — lands in phase {case['phase']} (guards {case['guards']})")
