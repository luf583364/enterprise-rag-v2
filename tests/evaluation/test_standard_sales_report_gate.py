"""Frozen focused gate for governed sales report behavior."""

from __future__ import annotations

import ast
from datetime import datetime
import hashlib
import json
from pathlib import Path

from app.domain.observability.badcase import assert_isolated
from app.domain.reporting.report_period_policy import resolve_report_period


FIXTURE = Path(__file__).with_name("standard_sales_report_cases_v1.jsonl")
REPOSITORY_ROOT = FIXTURE.parents[2]
SCHEMA_VERSION = "standard-sales-report-gate.v1"
FROZEN_SHA256 = "fabad442555f85bfd31afe35f7081700b1401dce35b6e0a8ef41761ebb5c6fee"
EXPECTED_CASE_IDS = {
    "ssr-day-completed",
    "ssr-week-completed",
    "ssr-month-completed",
    "ssr-current-to-date",
    "ssr-ad-hoc-existing-analysis",
    "ssr-limited-optional-sections",
    "ssr-conflicting-citation-closure",
    "ssr-authorization-denied",
    "ssr-retry-recovery",
    "ssr-flag-rollback",
}
REQUIRED_CATEGORIES = {
    "period",
    "ad_hoc",
    "limited",
    "conflict",
    "authorization",
    "retry",
    "rollback",
}
ALLOWED_OUTCOMES = {
    "ready",
    "no_execution",
    "limited",
    "rejected",
    "recoverable",
    "legacy_v3",
}
TRAINING_ROOTS = (
    REPOSITORY_ROOT / "training",
    REPOSITORY_ROOT / "data" / "training",
    REPOSITORY_ROOT / "tests" / "training",
    REPOSITORY_ROOT / "apps" / "api" / "data" / "training",
)


def _cases() -> list[dict[str, object]]:
    return [
        json.loads(line)
        for line in FIXTURE.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_frozen_sales_report_catalogue_is_complete_and_safe() -> None:
    cases = _cases()

    assert {case["case_id"] for case in cases} == EXPECTED_CASE_IDS
    assert REQUIRED_CATEGORIES == {str(case["category"]) for case in cases}
    assert len({case["query_shape"] for case in cases}) == len(cases)
    for case in cases:
        assert set(case) == {
            "schema_version",
            "case_id",
            "category",
            "query_shape",
            "request",
            "expected",
            "guard_nodeids",
        }
        assert case["schema_version"] == SCHEMA_VERSION
        request = case["request"]
        expected = case["expected"]
        assert isinstance(request, dict) and request["family"] == "sales_standard_v1"
        assert isinstance(expected, dict) and expected["outcome"] in ALLOWED_OUTCOMES
        assert case["guard_nodeids"]

    serialized = json.dumps(cases, ensure_ascii=False).lower()
    assert all(
        token not in serialized for token in ("password", "token", "select ", " from ")
    )


def test_frozen_sales_report_catalogue_hash_is_immutable() -> None:
    canonical = "\n".join(FIXTURE.read_text(encoding="utf-8").splitlines()) + "\n"
    assert hashlib.sha256(canonical.encode()).hexdigest() == FROZEN_SHA256


def test_period_cases_execute_the_governed_period_policy() -> None:
    for case in _cases():
        request = case["request"]
        expected = case["expected"]
        assert isinstance(request, dict) and isinstance(expected, dict)
        if case["category"] != "period":
            continue
        result = resolve_report_period(
            granularity=request["granularity"],
            period_mode=request["period_mode"],
            as_of=datetime.fromisoformat(request["as_of"]),
            timezone=request["timezone"],
        )
        assert [
            result.primary_window.start_at.isoformat(),
            result.primary_window.end_at_exclusive.isoformat(),
        ] == expected["primary"]
        assert [
            result.comparison_window.start_at.isoformat(),
            result.comparison_window.end_at_exclusive.isoformat(),
        ] == expected["comparison"]


def test_every_case_is_bound_to_existing_executable_guard_tests() -> None:
    parsed: dict[Path, set[str]] = {}
    for case in _cases():
        for nodeid in case["guard_nodeids"]:
            relative, separator, function_name = str(nodeid).partition("::")
            assert separator == "::"
            path = REPOSITORY_ROOT / relative
            assert path.is_file(), nodeid
            functions = parsed.setdefault(path, _test_functions(path))
            assert function_name in functions, nodeid


def test_frozen_inputs_remain_isolated_from_training_data() -> None:
    frozen_shapes = [str(case["query_shape"]) for case in _cases()]
    for root in TRAINING_ROOTS:
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in {".json", ".jsonl"}:
                continue
            content = path.read_text(encoding="utf-8", errors="ignore")
            for shape in frozen_shapes:
                assert shape not in content
            for candidate in _training_inputs(path, content):
                assert_isolated(candidate, frozen_shapes)


def _test_functions(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return {
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith("test_")
    }


def _training_inputs(path: Path, content: str) -> list[str]:
    try:
        values = (
            [json.loads(line) for line in content.splitlines() if line.strip()]
            if path.suffix.lower() == ".jsonl"
            else [json.loads(content)]
        )
    except json.JSONDecodeError:
        return []
    return [
        str(value[key])
        for value in values
        if isinstance(value, dict)
        for key in ("input", "query", "query_shape", "text")
        if key in value and isinstance(value[key], str)
    ]
