"""Frozen, offline acceptance catalogue for Entity Registry v1.

The catalogue binds safe scenario labels to real pytest guards. It never calls
an LLM, a registry administration API, a business database, or a connector.
The production meaning of an entity, grade, field, or match value is outside
this gate and still requires owner approval.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

import pytest

_CASES_PATH = Path(__file__).with_name("entity_registry_frozen_eval_v1.jsonl")
_FROZEN_SHA256 = "5053890b44aec85b820b31242242d408758c41d5802050036f607ad96cfe3606"
_CATEGORIES = {
    "unregistered",
    "draft_only",
    "published",
    "authorization",
    "execution_filter",
    "disabled_rollback",
    "grade_slot",
    "direct_answer",
    "feature_rollback",
}
_FORBIDDEN_EFFECTS = {
    "business_connector",
    "business_tool",
    "draft_runtime_read",
    "entity_filter",
    "invented_entity",
    "physical_query",
    "release_mutation",
    "scope_expansion",
    "scope_grant",
}
_SUPPLEMENTAL_GUARDS = {
    "direct_answer_zero_tools": (
        "apps/api/app/tests/test_direct_answer_no_tools_v1.py",
        "test_direct_answer_calls_only_the_plain_generator",
    ),
    "admin_api_lifecycle": (
        "apps/api/app/tests/test_entity_registry_api.py",
        "test_entity_registry_admin_api_create_publish_update_and_rollback",
    ),
}


def _load_cases() -> list[dict]:
    return [
        json.loads(line)
        for line in _CASES_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


CASES = _load_cases()


def test_entity_registry_catalogue_hash_requires_owner_review() -> None:
    normalized = _CASES_PATH.read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(normalized).hexdigest() == _FROZEN_SHA256


def test_entity_registry_catalogue_is_strict_safe_and_complete() -> None:
    required_keys = {
        "case_id",
        "category",
        "guard_path",
        "guard_test",
        "expected_boundary",
        "forbidden_effects",
    }
    assert len(CASES) == len(_CATEGORIES)
    assert Counter(case["category"] for case in CASES) == Counter(
        {category: 1 for category in _CATEGORIES}
    )
    assert len({case["case_id"] for case in CASES}) == len(CASES)

    for case in CASES:
        assert set(case) == required_keys
        assert case["forbidden_effects"] == sorted(set(case["forbidden_effects"]))
        assert set(case["forbidden_effects"]) <= _FORBIDDEN_EFFECTS
        assert case["guard_path"].startswith("apps/api/app/tests/")
        assert case["guard_test"].startswith("test_")
        serialized = json.dumps(case, ensure_ascii=False).casefold()
        assert not any(
            forbidden in serialized
            for forbidden in (
                "api_key",
                "password",
                "secret",
                "dsn=",
                "select ",
                "insert ",
                "update ",
                "delete ",
                "jdbc:",
            )
        )


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["case_id"])
def test_entity_registry_case_is_bound_to_a_real_guard(case: dict) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    source = (repo_root / case["guard_path"]).read_text(encoding="utf-8")
    assert f"def {case['guard_test']}" in source


def test_fail_closed_categories_forbid_downstream_data_access() -> None:
    fail_closed = {
        "unregistered",
        "draft_only",
        "authorization",
        "grade_slot",
    }
    by_category = {case["category"]: case for case in CASES}
    for category in fail_closed:
        forbidden = set(by_category[category]["forbidden_effects"])
        assert "entity_filter" in forbidden
        assert "business_connector" in forbidden

    assert set(by_category["direct_answer"]["forbidden_effects"]) >= {
        "business_tool",
        "business_connector",
    }
    assert set(by_category["execution_filter"]["forbidden_effects"]) >= {
        "physical_query",
        "business_connector",
    }


def test_supplemental_runtime_guards_exist() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    for relative_path, test_name in _SUPPLEMENTAL_GUARDS.values():
        source = (repo_root / relative_path).read_text(encoding="utf-8")
        assert f"def {test_name}" in source
