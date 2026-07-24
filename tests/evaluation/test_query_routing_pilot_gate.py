from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime

import pytest

from scripts.smoke.query_routing_pilot_gate import (
    FROZEN_EVAL_PATH,
    FROZEN_EVAL_SHA256,
    REPO_ROOT,
    _canonical_file_sha256,
    _comparison_checks,
    _comparison_volume_check,
    _env_entries,
    _validation_snapshot_check,
    run,
)


def test_pilot_gate_never_claims_owner_approval_or_customer_access(tmp_path) -> None:
    payload = run(tmp_path / "missing-comparisons.jsonl")

    assert payload["automated_gate"] == "INCOMPLETE"
    assert payload["owner_gate"] == "PENDING"
    assert payload["customer_database_accessed"] is False
    comparison = next(
        check
        for check in payload["checks"]
        if check["check_id"] == "comparison_records"
    )
    assert comparison["status"] == "SKIP"
    volume = next(
        check for check in payload["checks"] if check["check_id"] == "comparison_volume"
    )
    assert volume["status"] == "SKIP"


def test_configuration_gate_detects_duplicate_and_non_boolean_env_values(
    tmp_path,
) -> None:
    path = tmp_path / ".env"
    path.write_text(
        "FF_V2_ROUTE_PLAN_V1=true\n"
        "FF_V2_ROUTE_PLAN_V1=false\n"
        "FF_V2_ROUTE_PLAN_SHADOW=enabled\n",
        encoding="utf-8",
    )

    names, values, duplicates = _env_entries(path)

    assert names == {"FF_V2_ROUTE_PLAN_V1", "FF_V2_ROUTE_PLAN_SHADOW"}
    assert duplicates == {"FF_V2_ROUTE_PLAN_V1"}
    assert values["FF_V2_ROUTE_PLAN_SHADOW"] == "enabled"


def test_frozen_eval_hash_is_canonical_but_content_sensitive(tmp_path) -> None:
    original = tmp_path / "original.jsonl"
    original.write_bytes((REPO_ROOT / FROZEN_EVAL_PATH).read_bytes())
    assert _canonical_file_sha256(original) == FROZEN_EVAL_SHA256

    original.write_bytes(original.read_bytes() + b"{}\n")
    assert _canonical_file_sha256(original) != FROZEN_EVAL_SHA256


def test_comparison_volume_requires_an_owner_minimum_and_enough_safe_records() -> None:
    assert _comparison_volume_check(10, None).status == "SKIP"
    assert _comparison_volume_check(10, 0).status == "FAIL"
    assert _comparison_volume_check(9, 10).status == "SKIP"
    assert _comparison_volume_check(10, 10).status == "PASS"


def test_local_validation_snapshot_preflight_is_read_only_and_structural(
    tmp_path,
) -> None:
    missing = _validation_snapshot_check(tmp_path / "missing.db")
    assert missing.status == "SKIP"

    snapshot = tmp_path / "snapshot.db"
    with sqlite3.connect(snapshot) as connection:
        connection.executescript(
            "CREATE TABLE sales_orders (id TEXT);"
            "CREATE TABLE sales_rejected_rows (id TEXT);"
            "CREATE TABLE lf_ceshi_snapshot_meta (key TEXT, value TEXT);"
            "INSERT INTO sales_orders VALUES ('safe-fixture-row');"
        )

    check = _validation_snapshot_check(snapshot)

    assert check.status == "PASS"
    assert check.evidence == "read_only=true, sales_orders=1, rejected_rows=0"


def test_comparison_audit_rejects_raw_payload_fields(tmp_path) -> None:
    path = tmp_path / "route_comparisons.jsonl"
    path.write_text(
        json.dumps({"outcome": "match", "raw_query": "must not be persisted"}) + "\n",
        encoding="utf-8",
    )

    checks, outcomes, reasons = _comparison_checks(path)

    assert checks[0].status == "FAIL"
    assert outcomes == {}
    assert reasons == {}


def test_comparison_audit_requires_a_complete_consistent_contract(tmp_path) -> None:
    path = tmp_path / "route_comparisons.jsonl"
    path.write_text(json.dumps({"outcome": "match"}) + "\n", encoding="utf-8")

    checks, outcomes, reasons = _comparison_checks(path)

    assert checks[0].status == "FAIL"
    assert "valid=0" in checks[0].evidence
    assert outcomes == {}
    assert reasons == {}


def test_comparison_audit_aggregates_only_valid_reason_codes(tmp_path) -> None:
    path = tmp_path / "route_comparisons.jsonl"
    record = {
        "schema_version": "route-comparison.v1",
        "comparison_id": "comparison:valid-1",
        "request_id": "request-1",
        "trace_id": "request-1",
        "release_id": "release-1",
        "legacy_route_label": "doc",
        "new_disposition": "proceed",
        "goal_types": ["knowledge.question_answer"],
        "goal_count": 1,
        "dependency_count": 0,
        "missing_requirements": [],
        "scope_outcome": "full",
        "deterministic_conflict_codes": [],
        "model_source": "model",
        "legacy_latency_ms": 2,
        "new_latency_ms": 3,
        "outcome": "match",
        "reason_codes": ["ROUTE_PLAN_MATCH"],
        "created_at": datetime(2026, 7, 22, tzinfo=UTC).isoformat(),
    }
    path.write_text(json.dumps(record) + "\n", encoding="utf-8")

    checks, outcomes, reasons = _comparison_checks(path)

    assert checks[0].status == "PASS"
    assert outcomes == {"match": 1}
    assert reasons == {"ROUTE_PLAN_MATCH": 1}


@pytest.mark.parametrize(
    ("mutations", "duplicate"),
    [
        ({"trace_id": "different-request"}, False),
        ({"goal_count": 0}, False),
        ({"new_disposition": "error", "outcome": "match"}, False),
        ({}, True),
    ],
)
def test_comparison_audit_rejects_inconsistent_or_duplicate_records(
    tmp_path, mutations, duplicate
) -> None:
    path = tmp_path / "route_comparisons.jsonl"
    record = {
        "schema_version": "route-comparison.v1",
        "comparison_id": "comparison:valid-1",
        "request_id": "request-1",
        "trace_id": "request-1",
        "release_id": "release-1",
        "legacy_route_label": "doc",
        "new_disposition": "proceed",
        "goal_types": ["knowledge.question_answer"],
        "goal_count": 1,
        "dependency_count": 0,
        "missing_requirements": [],
        "scope_outcome": "full",
        "deterministic_conflict_codes": [],
        "model_source": "model",
        "legacy_latency_ms": 2,
        "new_latency_ms": 3,
        "outcome": "match",
        "reason_codes": ["ROUTE_PLAN_MATCH"],
        "created_at": datetime(2026, 7, 22, tzinfo=UTC).isoformat(),
    }
    record.update(mutations)
    lines = [json.dumps(record)]
    if duplicate:
        lines.append(json.dumps(record))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    checks, outcomes, reasons = _comparison_checks(path)

    assert checks[0].status == "FAIL"
    assert "unsafe_record_indexes" in checks[0].evidence
    if duplicate:
        assert outcomes == {"match": 1}
        assert reasons == {"ROUTE_PLAN_MATCH": 1}
    else:
        assert outcomes == {}
        assert reasons == {}
