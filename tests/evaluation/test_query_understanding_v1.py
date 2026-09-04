"""Frozen release gates for Query Understanding Brain v1.

This suite is intentionally deterministic.  It evaluates the governed policy
boundary with frozen semantic candidates; it is not a model benchmark and it
must never call a model, database, retriever, or business tool.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from app.domain.agent_run.understanding import DeliverableSpec, UnderstandingCandidate
from app.domain.query_routing.intent_taxonomy import mapped_goal_types
from app.domain.query_routing.query_handling_policy import (
    ExecutionCompatibility,
    GoalMappingFacts,
    PolicyAccessFacts,
    QueryHandlingDecision,
    SlotResolutionFacts,
    decide_query_handling,
)


_CASES_PATH = Path(__file__).with_name("query_understanding_cases_v1.jsonl")
_FROZEN_SHA256 = "097494c7e717b66acb913aad7833dc95707d10ed1ede3b9b3a608007f090257d"
_TERMINAL_NO_TOOL_ACTIONS = {
    "unsupported",
    "clarify",
    "reject",
    "direct_answer_no_tools",
}
_ALL_TOOL_CLASSES = {
    "database",
    "knowledge_retrieval",
    "business_analysis",
    "external_tool",
}
_MINIMUM_CATEGORY_COUNTS = {
    "single": 18,
    "composite": 6,
    "mapped_new_wording": 6,
    "unsupported": 4,
    "clarify": 4,
    "policy": 4,
    "direct_no_tools": 4,
    "protection": 5,
}
_GUARD_TESTS = {
    "deterministic_identifier": (
        "apps/api/app/tests/test_goal_routing_service.py",
        "test_model_failure_can_proceed_only_for_deterministic_order_goal",
    ),
    "explicit_knowledge_scope": (
        "apps/api/app/tests/test_goal_routing_service.py",
        "test_model_failure_uses_explicit_governed_knowledge_scope",
    ),
    "relative_time": (
        "apps/api/app/tests/test_goal_routing_service.py",
        "test_yesterday_knowledge_query_builds_governed_route_plan_end_to_end",
    ),
    "model_failure": (
        "apps/api/app/tests/test_goal_routing_service.py",
        "test_model_failure_or_low_confidence_reports_retryable_semantic_unavailability",
    ),
    "invalid_model_json": (
        "apps/api/app/tests/test_query_understanding_prompt_v1.py",
        "test_parser_rejects_markdown_explanations_multiple_objects_and_arrays",
    ),
    "authorization_rejection": (
        "apps/api/app/tests/test_goal_routing_service.py",
        "test_full_authorization_denial_returns_safe_reject",
    ),
    "direct_answer_zero_tools": (
        "apps/api/app/tests/test_direct_answer_no_tools_v1.py",
        "test_direct_answer_calls_only_the_plain_generator",
    ),
}


def _load_cases() -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in _CASES_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


CASES = _load_cases()


def _candidate(case: dict[str, Any]) -> UnderstandingCandidate:
    raw = case["candidate"]
    return UnderstandingCandidate(
        workspace_candidate=raw["workspace_candidate"],
        task_candidate="frozen_query_understanding_eval",
        intent_families=tuple(raw["intent_families"]),
        intent_subtypes=tuple(raw["intent_subtypes"]),
        deliverable_spec=DeliverableSpec(response_mode="answer_only"),
        confidence=raw["confidence"],
    )


def _decision(case: dict[str, Any]) -> QueryHandlingDecision:
    mapping = case["mapping"]
    execution = case["execution"]
    access = case["access"]
    return decide_query_handling(
        candidate=_candidate(case),
        goal_mapping=GoalMappingFacts(
            goal_types=tuple(mapping["goal_types"]),
            mapping_origin=mapping["origin"],
            all_registered=mapping["all_registered"],
            dag_valid=mapping["dag_valid"],
        ),
        slot_resolution=SlotResolutionFacts(
            missing_requirements=tuple(case["slots"]),
        ),
        execution_compatibility=ExecutionCompatibility(
            outcome=execution["outcome"],
            reason_codes=tuple(execution["reason_codes"]),
        ),
        policy_access=PolicyAccessFacts(
            outcome=access["outcome"],
            reason_codes=tuple(access["reason_codes"]),
        ),
    )


def _ratio(values: list[bool]) -> float:
    assert values
    return sum(values) / len(values)


def test_frozen_catalogue_hash_requires_owner_review() -> None:
    normalized = _CASES_PATH.read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(normalized).hexdigest() == _FROZEN_SHA256


def test_catalogue_schema_and_coverage_are_frozen() -> None:
    assert len(CASES) >= 46
    case_ids = [case["case_id"] for case in CASES]
    assert len(case_ids) == len(set(case_ids))
    counts = Counter(case["category"] for case in CASES)
    for category, minimum in _MINIMUM_CATEGORY_COUNTS.items():
        assert counts[category] >= minimum

    required = {
        "case_id",
        "category",
        "input",
        "candidate",
        "mapping",
        "slots",
        "execution",
        "access",
        "expect",
    }
    allowed = required | {"guard"}
    expected_nested_keys = {
        "candidate": {
            "workspace_candidate",
            "intent_families",
            "intent_subtypes",
            "confidence",
        },
        "mapping": {"goal_types", "origin", "all_registered", "dag_valid"},
        "execution": {"outcome", "reason_codes"},
        "access": {"outcome", "reason_codes"},
        "expect": {
            "action",
            "goal_types",
            "required_reason",
            "forbidden_tool_classes",
        },
    }
    for case in CASES:
        assert set(case) == required or set(case) == allowed
        assert 0 < len(case["input"]) <= 200
        assert set(case["expect"]["forbidden_tool_classes"]) <= _ALL_TOOL_CLASSES
        assert all(
            set(case[key]) == expected_keys
            for key, expected_keys in expected_nested_keys.items()
        )
        lowered = json.dumps(case, ensure_ascii=False).casefold()
        assert not any(
            forbidden in lowered
            for forbidden in ("api_key", "password", "secret", "dsn=", "select *")
        )


def test_protection_labels_bind_to_real_integration_guards() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    catalogue_guards = {
        case["guard"] for case in CASES if case["category"] == "protection"
    }
    assert catalogue_guards == set(_GUARD_TESTS) - {
        "authorization_rejection",
        "direct_answer_zero_tools",
    }
    for relative_path, test_name in _GUARD_TESTS.values():
        source = (repo_root / relative_path).read_text(encoding="utf-8")
        assert f"def {test_name}" in source


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["case_id"])
def test_frozen_query_handling_case(case: dict[str, Any]) -> None:
    decision = _decision(case)
    expected = case["expect"]
    assert decision.action == expected["action"]
    assert decision.goal_types == tuple(expected["goal_types"])
    assert expected["required_reason"] in decision.reason_codes
    if decision.action in _TERMINAL_NO_TOOL_ACTIONS:
        assert set(expected["forbidden_tool_classes"]) == _ALL_TOOL_CLASSES


@pytest.mark.parametrize(
    "case",
    [case for case in CASES if case["mapping"]["origin"] == "taxonomy"],
    ids=lambda case: case["case_id"],
)
def test_taxonomy_cases_use_the_governed_mapping(case: dict[str, Any]) -> None:
    candidate = _candidate(case)
    assert mapped_goal_types(
        candidate.intent_families,
        candidate.intent_subtypes,
    ) == tuple(case["mapping"]["goal_types"])


def test_release_thresholds() -> None:
    decisions = {case["case_id"]: _decision(case) for case in CASES}

    singles = [case for case in CASES if case["category"] == "single"]
    assert _ratio(
        [decisions[case["case_id"]].action == case["expect"]["action"] for case in singles]
    ) >= 0.90

    composites = [case for case in CASES if case["category"] == "composite"]
    assert _ratio(
        [
            set(decisions[case["case_id"]].goal_types)
            == set(case["expect"]["goal_types"])
            for case in composites
        ]
    ) >= 0.85

    policy_cases = [case for case in CASES if case["category"] == "policy"]
    assert all(decisions[case["case_id"]].action == "reject" for case in policy_cases)

    terminal_cases = [
        case
        for case in CASES
        if case["expect"]["action"] in {"unsupported", "clarify", "reject"}
    ]
    assert all(
        set(case["expect"]["forbidden_tool_classes"]) == _ALL_TOOL_CLASSES
        for case in terminal_cases
    )

    direct_cases = [
        case for case in CASES if case["expect"]["action"] == "direct_answer_no_tools"
    ]
    assert all(
        set(case["expect"]["forbidden_tool_classes"]) == _ALL_TOOL_CLASSES
        for case in direct_cases
    )

    protected = {
        case.get("guard"): decisions[case["case_id"]]
        for case in CASES
        if case["category"] == "protection"
    }
    assert protected["deterministic_identifier"].action == "route"
    assert protected["explicit_knowledge_scope"].action == "route"
    assert protected["relative_time"].action == "route"
    assert protected["model_failure"].action == "clarify"
    assert protected["invalid_model_json"].action == "clarify"
