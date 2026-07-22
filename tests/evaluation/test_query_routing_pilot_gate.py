from __future__ import annotations

import json

from scripts.smoke.query_routing_pilot_gate import _comparison_checks, run


def test_pilot_gate_never_claims_owner_approval_or_customer_access(tmp_path) -> None:
    payload = run(tmp_path / "missing-comparisons.jsonl")

    assert payload["automated_gate"] == "INCOMPLETE"
    assert payload["owner_gate"] == "PENDING"
    assert payload["customer_database_accessed"] is False
    comparison = next(
        check for check in payload["checks"] if check["check_id"] == "comparison_records"
    )
    assert comparison["status"] == "SKIP"


def test_comparison_audit_rejects_raw_payload_fields(tmp_path) -> None:
    path = tmp_path / "route_comparisons.jsonl"
    path.write_text(
        json.dumps({"outcome": "match", "raw_query": "must not be persisted"}) + "\n",
        encoding="utf-8",
    )

    checks, outcomes = _comparison_checks(path)

    assert checks[0].status == "FAIL"
    assert outcomes == {"match": 1}
