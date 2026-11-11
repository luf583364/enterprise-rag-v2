"""Frozen offline acceptance catalogue for KB Release/Snapshot v1."""

from __future__ import annotations

import ast
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest


FIXTURE = Path(__file__).with_name(
    "knowledge_base_release_snapshot_acceptance_v1.jsonl"
)
REPOSITORY_ROOT = FIXTURE.parents[2]
SCHEMA_VERSION = "knowledge-base-release-snapshot-acceptance.v1"
FROZEN_SHA256 = "7f784fc63f571d9a20156bf746b9618b79fcbb1125b5ec3ed7a3d549d4d49190"
EXPECTED_CASE_IDS = {
    "kbv1-document-change-lineage",
    "kbv1-build-failure-keeps-active",
    "kbv1-concurrent-activation-cas",
    "kbv1-request-generation-pinning",
    "kbv1-authorized-multi-kb-snapshot",
    "kbv1-model-scope-escape",
    "kbv1-no-mid-request-switch",
    "kbv1-realtime-kill-switches",
    "kbv1-citation-verifiable-lineage",
    "kbv1-analysis-delivery-boundary",
    "kbv1-retry-scope-monotonicity",
    "kbv1-feature-flag-rollback",
}
REQUIRED_CATEGORIES = {
    "activation",
    "authorization",
    "candidate_build",
    "change_lineage",
    "citation",
    "delivery",
    "feature_flag",
    "realtime_security",
    "request_pinning",
    "retry",
}
FORBIDDEN_KEYS = {
    "backend_ref",
    "collection",
    "content",
    "document_text",
    "password",
    "payload",
    "query",
    "secret",
    "token",
}
SENSITIVE_VALUE_PATTERNS = (
    re.compile(r"\b[A-Za-z]:[\\/]"),
    re.compile(r"(?:mysql|postgres(?:ql)?|oracle|jdbc)://", re.IGNORECASE),
    re.compile(r"\b(?:password|secret|token)\s*[:=]", re.IGNORECASE),
)


def _cases() -> list[dict[str, object]]:
    return [
        json.loads(line)
        for line in FIXTURE.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_frozen_acceptance_catalogue_is_complete_and_payload_free() -> None:
    cases = _cases()

    assert {str(case["case_id"]) for case in cases} == EXPECTED_CASE_IDS
    assert len(cases) == len(EXPECTED_CASE_IDS)
    assert REQUIRED_CATEGORIES == {str(case["category"]) for case in cases}
    for case in cases:
        assert set(case) == {
            "schema_version",
            "case_id",
            "category",
            "expected_boundary",
            "controls",
            "guard_nodeids",
        }
        assert case["schema_version"] == SCHEMA_VERSION
        assert all(
            isinstance(case[field], str) and case[field] and case[field].isascii()
            for field in ("case_id", "category", "expected_boundary")
        )
        assert all(
            isinstance(item, str) and item and item.isascii()
            for item in case["controls"]
        )
        assert case["controls"] == sorted(set(case["controls"]))
        nodeids = _validated_guard_nodeids([case])
        assert len(nodeids) == len(set(nodeids))
    assert not (FORBIDDEN_KEYS & _all_keys(cases))
    strings = _all_strings(cases)
    assert all(value.isascii() for value in strings)
    assert all(
        not pattern.search(value)
        for pattern in SENSITIVE_VALUE_PATTERNS
        for value in strings
    )
    nodeids = _validated_guard_nodeids(cases)
    assert len(nodeids) == len(set(nodeids))


def test_frozen_acceptance_catalogue_hash_is_immutable() -> None:
    canonical = "\n".join(FIXTURE.read_text(encoding="utf-8").splitlines()) + "\n"
    assert hashlib.sha256(canonical.encode("utf-8")).hexdigest() == FROZEN_SHA256


def test_every_acceptance_case_points_to_a_real_executable_guard() -> None:
    parsed: dict[Path, set[str]] = {}

    for nodeid in _validated_guard_nodeids(_cases()):
        relative_path, separator, function_name = nodeid.partition("::")
        assert separator == "::"
        assert relative_path.startswith("apps/api/app/tests/test_")
        path = REPOSITORY_ROOT / relative_path
        assert path.is_file(), nodeid
        functions = parsed.setdefault(path, _test_functions(path))
        assert function_name in functions, nodeid


def test_all_frozen_acceptance_guards_execute_without_skip_or_failure() -> None:
    nodeids = _validated_guard_nodeids(_cases())
    # Nested worktrees can exceed Windows hard-link path limits even under .tmp.
    # Only the fixture location changes; the frozen guard list remains exact.
    with TemporaryDirectory(prefix="kb-guards-") as temporary:
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                *nodeids,
                "-q",
                f"--basetemp={Path(temporary) / 'run'}",
                "-rA",
            ],
            cwd=REPOSITORY_ROOT,
            check=False,
            capture_output=True,
            text=True,
            timeout=180,
        )
    output = f"{result.stdout}\n{result.stderr}"
    _assert_guard_run_clean(returncode=result.returncode, output=output)


@pytest.mark.parametrize(
    "bad_nodeid", [None, 7, "", "tests/test_guard.py::test_\N{SNOWMAN}"]
)
def test_acceptance_runner_rejects_malformed_nodeids(bad_nodeid: object) -> None:
    with pytest.raises(AssertionError):
        _validated_guard_nodeids([{"guard_nodeids": [bad_nodeid]}])


@pytest.mark.parametrize("summary", ["1 XPASS", "1 xpassed"])
def test_acceptance_runner_rejects_xpass(summary: str) -> None:
    with pytest.raises(AssertionError):
        _assert_guard_run_clean(returncode=0, output=summary)


def _test_functions(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith("test_")
    }


def _validated_guard_nodeids(cases: list[dict[str, object]]) -> list[str]:
    nodeids: list[str] = []
    for case in cases:
        case_nodeids = case["guard_nodeids"]
        assert isinstance(case_nodeids, list) and case_nodeids
        for nodeid in case_nodeids:
            assert isinstance(nodeid, str) and bool(nodeid) and nodeid.isascii()
            nodeids.append(nodeid)
    return nodeids


def _assert_guard_run_clean(*, returncode: int, output: str) -> None:
    assert returncode == 0, output
    assert " skipped" not in output.lower(), output
    assert " xfailed" not in output.lower(), output
    assert re.search(r"\bxpass(?:ed)?\b", output, re.IGNORECASE) is None, output


def _all_keys(value: object) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {key for item in value.values() for key in _all_keys(item)}
    if isinstance(value, list):
        return {key for item in value for key in _all_keys(item)}
    return set()


def _all_strings(value: object) -> list[str]:
    if isinstance(value, dict):
        return [
            *value,
            *(item for part in value.values() for item in _all_strings(part)),
        ]
    if isinstance(value, list):
        return [item for part in value for item in _all_strings(part)]
    return [value] if isinstance(value, str) else []
