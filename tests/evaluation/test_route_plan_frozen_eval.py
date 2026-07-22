from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.application.legacy_execution_intent_adapter import (
    LegacyExecutionIntentDenied,
    _route_for_goals,
)


CASES = Path(__file__).with_name("route_plan_frozen_eval_v1.jsonl")


def _cases() -> list[dict]:
    return [
        json.loads(line)
        for line in CASES.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


@pytest.mark.parametrize("case", _cases(), ids=lambda case: case["case_id"])
def test_frozen_route_plan_execution_boundary(case: dict) -> None:
    disposition = case["expected_disposition"]
    expected = case["expected_legacy_route"]

    if disposition != "proceed":
        assert expected is None
        return
    if expected == "denied":
        with pytest.raises(LegacyExecutionIntentDenied):
            _route_for_goals(set(case["goal_types"]))
        return
    assert _route_for_goals(set(case["goal_types"])) == expected


def test_frozen_eval_contains_no_user_or_customer_payload() -> None:
    allowed_keys = {
        "case_id",
        "goal_types",
        "expected_disposition",
        "expected_legacy_route",
        "scope_outcome",
    }
    cases = _cases()

    assert len(cases) == 10
    assert all(set(case) == allowed_keys for case in cases)
    assert all("query" not in case and "history" not in case for case in cases)
