from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from app.application.conversation.legacy_execution_intent_adapter import (
    LegacyExecutionIntentDenied,
    legacy_route_for_goal_types,
)


CASES = Path(__file__).with_name("route_plan_frozen_eval_v1.jsonl")
EXPECTED_SHA256 = "e2578d8388900728183de5442dee51d88c29921bccc63923b0476cca3eee28a9"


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
            legacy_route_for_goal_types(set(case["goal_types"]))
        return
    assert legacy_route_for_goal_types(set(case["goal_types"])) == expected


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


def test_frozen_eval_content_hash_is_immutable() -> None:
    payload = CASES.read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(payload).hexdigest() == EXPECTED_SHA256
