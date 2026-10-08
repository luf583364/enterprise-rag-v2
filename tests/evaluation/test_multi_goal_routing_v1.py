"""P2 catalogue contract, not a model-quality or tool-execution benchmark."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.domain.observability.badcase import (
    OVERLAP_JACCARD_BLOCK_THRESHOLD,
    IsolationBlocked,
    assert_isolated,
)


ROOT = Path(__file__).resolve().parents[2]
CASES_PATH = Path(__file__).with_name("multi_goal_routing_cases_v1.jsonl")
FROZEN_V1 = Path(__file__).with_name("query_understanding_cases_v1.jsonl")


def _cases() -> list[dict]:
    return [json.loads(line) for line in CASES_PATH.read_text(encoding="utf-8").splitlines() if line]


def _instances(case: dict) -> list[dict]:
    expected = case["expected"]
    return [*expected["goals"], *expected["unmapped"]]


def test_catalogue_has_three_owner_confirmed_structures_and_draft_separation() -> None:
    cases = _cases()
    assert {case["case_id"] for case in cases if case["review"] == "owner_confirmed_structure"} == {
        "anchor_one_goal_three_subjects",
        "anchor_three_independent",
        "anchor_dependent_policy",
    }
    assert all(case["review"] in {"owner_confirmed_structure", "draft_requires_owner_review"} for case in cases)
    assert len({case["case_id"] for case in cases}) == len(cases)
    assert all(case["schema_version"] == "multi-goal-routing-cases.v1" for case in cases)


@pytest.mark.parametrize("case", _cases(), ids=lambda case: case["case_id"])
def test_each_requirement_instance_has_independent_expected_status(case: dict) -> None:
    expected = case["expected"]
    instances = _instances(case)
    ids = [item["id"] for item in instances]
    assert len(ids) == len(set(ids))
    assert len(instances) <= 32
    assert expected["delivery"]
    assert case["forbidden"]
    assert case["query"]
    for goal in expected["goals"]:
        assert {"id", "type", "subjects", "constraints", "depends_on", "output", "missing"} <= set(goal)
        assert goal["subjects"]
        assert goal["id"] not in goal["depends_on"]
    for requirement in expected["unmapped"]:
        assert {"id", "requirement", "output", "reason", "depends_on"} <= set(requirement)
        assert requirement["reason"]
    for item in instances:
        assert set(item["depends_on"]) <= set(ids)
        assert all(int(parent[1:]) < int(item["id"][1:]) for parent in item["depends_on"])


def test_instance_counts_do_not_collapse_repeated_goal_types() -> None:
    cases = {case["case_id"]: case for case in _cases()}
    one = cases["anchor_one_goal_three_subjects"]["expected"]
    assert len(one["goals"]) == 1
    assert len(one["goals"][0]["subjects"]) == 3
    assert len(_instances(cases["anchor_three_independent"])) == 3
    assert len(_instances(cases["anchor_dependent_policy"])) == 3
    for case_id, count in (("draft_eight_mixed", 8), ("draft_ten_mixed_dependency", 10)):
        case = cases[case_id]
        assert len(_instances(case)) == count
        # The acceptance count is over instances, not set(goal_type).
        assert len({goal["type"] for goal in case["expected"]["goals"]}) < count
    repeated = cases["draft_same_type_separate_outputs"]["expected"]["goals"]
    assert len(repeated) == 2 and len({goal["type"] for goal in repeated}) == 1
    assert repeated[0]["constraints"] != repeated[1]["constraints"]


def test_new_catalogue_is_separate_from_frozen_v1_and_training_candidates() -> None:
    assert OVERLAP_JACCARD_BLOCK_THRESHOLD == 0.8
    assert CASES_PATH != FROZEN_V1
    cases = _cases()
    new_queries = [case["query"] for case in cases]
    with pytest.raises(IsolationBlocked, match="exact_or_normalized_overlap"):
        assert_isolated(new_queries[0], new_queries)
    frozen_queries = [
        str(obj.get("query") or obj.get("input") or "")
        for line in FROZEN_V1.read_text(encoding="utf-8").splitlines()
        if line.strip()
        for obj in (json.loads(line),)
    ]
    for query in new_queries:
        assert_isolated(query, [item for item in frozen_queries if item])
    for root in (ROOT / "training", ROOT / "data" / "training", ROOT / "tests" / "training"):
        if not root.exists():
            continue
        for path in root.rglob("*.jsonl"):
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                obj = json.loads(line)
                if isinstance(obj, dict):
                    value = obj.get("query") or obj.get("input")
                    if isinstance(value, str):
                        assert_isolated(value, new_queries)
