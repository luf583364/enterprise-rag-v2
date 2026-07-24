"""Executable safety, immutability and isolation gate for EE-01."""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import re
from pathlib import Path

import pytest

from app.domain.observability.badcase import (
    OVERLAP_JACCARD_BLOCK_THRESHOLD,
    IsolationBlocked,
    assert_isolated,
)


FIXTURE = Path(__file__).with_name("execution_evidence_frozen_eval_v1.jsonl")
REPOSITORY_ROOT = FIXTURE.parents[2]
SCHEMA_VERSION = "execution-evidence-frozen-eval.v1"
FROZEN_SHA256 = "d1a39a76f43b00e252d6a6f68f9e658bc6c884b641d187628de6a93b04513746"
EXPECTED_CASE_IDS = {
    "eev1-rag-single",
    "eev1-rag-multi",
    "eev1-rag-empty",
    "eev1-db-order",
    "eev1-db-driver",
    "eev1-time-explicit",
    "eev1-time-relative",
    "eev1-composite-db-rag",
    "eev1-composite-analytics-rag",
    "eev1-composite-report",
    "eev1-scope-denied",
    "eev1-empty-business",
    "eev1-tool-failure",
    "eev1-redaction",
    "eev1-follow-up",
    "eev1-citation-lineage",
}
REQUIRED_CATEGORIES = {
    "rag",
    "database",
    "analytics",
    "composite",
    "authorization",
    "failure",
    "data_control",
    "memory",
    "citation",
}
ALLOWED_CAPABILITIES = {
    "business_lookup",
    "descriptive_analytics",
    "knowledge_search",
    "report_generation",
}
ALLOWED_ROUTES = {
    "business",
    "business.descriptive_analysis",
    "business.order.lookup",
    "composite",
    "knowledge.question_answer",
    "refused",
    "resolved_with_context_packet",
}
ALLOWED_RESULT_STATES = {
    "denied_before_data_access",
    "empty",
    "governed_metrics",
    "governed_records",
    "grounded",
    "partial_or_complete",
    "redacted_projection",
    "refused_or_limited",
    "safe_error",
    "single_citation_projection",
    "verified_snapshot_required",
}
ALLOWED_CONTROLS = {
    "citation_lineage",
    "fail_closed_before_data_access",
    "governed_time",
    "no_raw_payload",
    "parameterized_query",
    "row_field_policy",
    "single_memory_read",
    "verified_snapshot",
}
FORBIDDEN_KEYS = {
    "raw_query",
    "rows",
    "sql",
    "password",
    "token",
    "cookie",
    "connection_string",
    "document_text",
    "history",
    "payload",
}
SENSITIVE_VALUE_PATTERNS = (
    re.compile(r"\b(?:RD|EP)\d{8,16}\b", re.IGNORECASE),
    re.compile(r"\b1\d{10}\b"),
    re.compile(r"\b\d{17}[0-9Xx]\b"),
    re.compile(r"\b[A-Z]:[\\/]", re.IGNORECASE),
    re.compile(r"(?:mysql|postgres(?:ql)?|oracle|jdbc)://", re.IGNORECASE),
    re.compile(r"\bselect\b.+\bfrom\b", re.IGNORECASE),
)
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


def test_frozen_catalogue_has_exact_schema_and_capability_coverage() -> None:
    cases = _cases()

    assert {case["case_id"] for case in cases} == EXPECTED_CASE_IDS
    assert len(cases) == len(EXPECTED_CASE_IDS)
    assert REQUIRED_CATEGORIES <= {str(case["category"]) for case in cases}
    assert len({case["query_shape"] for case in cases}) == len(cases)
    for case in cases:
        assert set(case) == {
            "schema_version",
            "case_id",
            "category",
            "query_shape",
            "expected",
            "guard_nodeids",
        }
        assert case["schema_version"] == SCHEMA_VERSION
        assert case["category"] in REQUIRED_CATEGORIES
        expected = case["expected"]
        assert isinstance(expected, dict)
        assert set(expected) == {
            "route",
            "capabilities",
            "result_state",
            "citation_required",
            "memory_reads",
            "source_reads",
            "controls",
        }
        assert expected["route"] in ALLOWED_ROUTES
        assert expected["result_state"] in ALLOWED_RESULT_STATES
        assert isinstance(expected["citation_required"], bool)
        assert expected["memory_reads"] == 1
        assert isinstance(expected["source_reads"], int)
        assert 0 <= expected["source_reads"] <= 2
        assert set(expected["capabilities"]) <= ALLOWED_CAPABILITIES
        assert expected["capabilities"] == sorted(set(expected["capabilities"]))
        assert set(expected["controls"]) <= ALLOWED_CONTROLS
        assert expected["controls"] == sorted(set(expected["controls"]))
        assert "no_raw_payload" in expected["controls"]
        assert "single_memory_read" in expected["controls"]
        assert case["guard_nodeids"]
        assert len(case["guard_nodeids"]) == len(set(case["guard_nodeids"]))


def test_frozen_catalogue_content_hash_is_immutable() -> None:
    # Normalize line endings so the frozen gate is identical on Windows/Linux.
    canonical = "\n".join(FIXTURE.read_text(encoding="utf-8").splitlines()) + "\n"
    assert hashlib.sha256(canonical.encode("utf-8")).hexdigest() == FROZEN_SHA256


def test_frozen_catalogue_contains_only_safe_semantic_projections() -> None:
    cases = _cases()
    serialized = json.dumps(cases, ensure_ascii=False)

    assert not (FORBIDDEN_KEYS & _all_keys(cases))
    assert all(value.isascii() for value in _all_strings(cases))
    assert all(not pattern.search(serialized) for pattern in SENSITIVE_VALUE_PATTERNS)


def test_every_frozen_case_points_to_real_executable_guard_tests() -> None:
    parsed_files: dict[Path, set[str]] = {}

    for case in _cases():
        for nodeid in case["guard_nodeids"]:  # type: ignore[index]
            relative_path, separator, function_name = str(nodeid).partition("::")
            assert separator == "::"
            assert relative_path.startswith("apps/api/app/tests/test_")
            path = REPOSITORY_ROOT / relative_path
            assert path.is_file(), nodeid
            functions = parsed_files.setdefault(path, _test_functions(path))
            assert function_name in functions, nodeid


def test_training_candidates_are_isolated_by_exact_normalized_and_jaccard_gate() -> None:
    assert OVERLAP_JACCARD_BLOCK_THRESHOLD == 0.8
    shapes = [str(case["query_shape"]) for case in _cases()]

    with pytest.raises(IsolationBlocked, match="exact_or_normalized_overlap"):
        assert_isolated("single_document_question", shapes)
    with pytest.raises(IsolationBlocked, match="literal_jaccard_overlap"):
        assert_isolated("alpha beta gamma delta", ["alpha beta gamma delta epsilon"])

    frozen_ids = {str(case["case_id"]) for case in _cases()}
    for path in _training_files():
        content = path.read_text(encoding="utf-8", errors="ignore")
        assert not any(case_id in content for case_id in frozen_ids), path
        for candidate in _candidate_texts(path, content):
            try:
                assert_isolated(candidate, shapes)
            except IsolationBlocked as exc:  # pragma: no cover - active with train data
                pytest.fail(f"training/eval overlap in {path}: {exc.reason}")


def test_offline_promotion_loader_keeps_safe_query_shapes_in_isolation_set() -> None:
    script = REPOSITORY_ROOT / "scripts" / "maintenance" / "promote_train_cases.py"
    spec = importlib.util.spec_from_file_location("ee01_promote_train_cases", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert module._frozen_inputs(FIXTURE) == [  # noqa: SLF001
        str(case["query_shape"]) for case in _cases()
    ]


def _test_functions(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return {
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith("test_")
    }


def _training_files() -> list[Path]:
    return sorted(
        path
        for root in TRAINING_ROOTS
        if root.exists()
        for path in root.rglob("*")
        if path.is_file() and path.suffix.lower() in {".json", ".jsonl"}
    )


def _candidate_texts(path: Path, content: str) -> list[str]:
    try:
        payloads = (
            [json.loads(line) for line in content.splitlines() if line.strip()]
            if path.suffix.lower() == ".jsonl"
            else [json.loads(content)]
        )
    except json.JSONDecodeError:
        return []
    return [
        text
        for payload in payloads
        for text in _texts_at_training_keys(payload)
        if text.strip()
    ]


def _texts_at_training_keys(value: object, key: str | None = None) -> list[str]:
    if isinstance(value, dict):
        return [
            text
            for child_key, child in value.items()
            for text in _texts_at_training_keys(child, str(child_key).lower())
        ]
    if isinstance(value, list):
        return [text for child in value for text in _texts_at_training_keys(child, key)]
    if isinstance(value, str) and key in {"input", "query", "query_shape", "text"}:
        return [value]
    return []


def _all_keys(value: object) -> set[str]:
    if isinstance(value, dict):
        return {str(key).lower() for key in value} | {
            nested for item in value.values() for nested in _all_keys(item)
        }
    if isinstance(value, list):
        return {nested for item in value for nested in _all_keys(item)}
    return set()


def _all_strings(value: object) -> list[str]:
    if isinstance(value, dict):
        return [
            string
            for key, item in value.items()
            for string in [str(key), *_all_strings(item)]
        ]
    if isinstance(value, list):
        return [string for item in value for string in _all_strings(item)]
    return [value] if isinstance(value, str) else []
