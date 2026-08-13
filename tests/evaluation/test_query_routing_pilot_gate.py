from __future__ import annotations

from scripts.smoke.query_routing_pilot_gate import (
    FROZEN_EVAL_PATH,
    FROZEN_EVAL_SHA256,
    REPO_ROOT,
    _canonical_file_sha256,
    _env_entries,
    run,
)


def test_pilot_gate_is_read_only_and_has_no_retired_sidecar() -> None:
    payload = run()

    assert payload["automated_gate"] == "PASS"
    assert payload["owner_gate"] == "PENDING"
    assert payload["customer_database_accessed"] is False
    assert payload["comparison_or_shadow_read"] is False
    assert all(check["status"] == "PASS" for check in payload["checks"])


def test_configuration_gate_detects_duplicate_and_non_boolean_env_values(
    tmp_path,
) -> None:
    path = tmp_path / ".env"
    path.write_text(
        "FF_V2_ROUTE_PLAN_V1=true\n"
        "FF_V2_ROUTE_PLAN_V1=false\n"
        "FF_V2_QUERY_UNDERSTANDING_BRAIN_V1=enabled\n",
        encoding="utf-8",
    )

    names, values, duplicates = _env_entries(path)

    assert names == {
        "FF_V2_ROUTE_PLAN_V1",
        "FF_V2_QUERY_UNDERSTANDING_BRAIN_V1",
    }
    assert duplicates == {"FF_V2_ROUTE_PLAN_V1"}
    assert values["FF_V2_QUERY_UNDERSTANDING_BRAIN_V1"] == "enabled"


def test_frozen_eval_hash_is_canonical_but_content_sensitive(tmp_path) -> None:
    original = tmp_path / "original.jsonl"
    original.write_bytes((REPO_ROOT / FROZEN_EVAL_PATH).read_bytes())
    assert _canonical_file_sha256(original) == FROZEN_EVAL_SHA256

    original.write_bytes(original.read_bytes() + b"{}\n")
    assert _canonical_file_sha256(original) != FROZEN_EVAL_SHA256
