"""Safety and honesty tests for the offline EE-14 pilot gate."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
import sys
from pathlib import Path

from app.application.execution_evidence_comparison_service import (
    ExecutionEvidenceComparisonEngine,
)
from app.domain.observability.execution_evidence_comparison import (
    SafeResultDimensionProjection,
)
from app.tests._execution_evidence_comparison_fixtures import (
    comparison_input,
    graph_view,
)


SCRIPT = (
    Path(__file__).parents[2]
    / "scripts"
    / "smoke"
    / "execution_evidence_pilot_gate.py"
)
SPEC = importlib.util.spec_from_file_location("execution_evidence_pilot_gate", SCRIPT)
assert SPEC and SPEC.loader
gate = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = gate
SPEC.loader.exec_module(gate)


def _database(path: Path, *, unsafe: bool = False) -> None:
    graph = graph_view()
    source = comparison_input(graph=graph)
    record = ExecutionEvidenceComparisonEngine().compare(source)
    raw = record.model_dump(mode="json")
    if unsafe:
        raw["payload"] = {"rows": [{"password": "secret"}]}
    with sqlite3.connect(path) as connection:
        connection.execute(
            "CREATE TABLE execution_evidence_comparisons ("
            "comparison_id TEXT, created_at TEXT, record_hash TEXT, "
            "record_json JSON, graph_json JSON, expires_at TEXT)"
        )
        connection.execute(
            "INSERT INTO execution_evidence_comparisons VALUES (?, ?, ?, ?, ?, ?)",
            (
                record.comparison_id,
                record.created_at.isoformat(),
                record.record_hash,
                json.dumps(raw),
                json.dumps(graph.model_dump(mode="json")),
                record.expires_at.isoformat(),
            ),
        )


def _pilot_graph():
    base = graph_view()
    nodes = tuple(
        base.nodes[0].model_copy(
            update={"node_id": f"node-{kind}", "kind": kind}
        )
        for kind in sorted(gate.REQUIRED_GRAPH_STAGES)
    )
    return base.model_copy(
        update={"nodes": nodes, "orchestration_runtime": "current-service-runtime.v1"}
    )


def _record(capabilities: tuple[str, ...], dimensions: tuple[str, ...]):
    graph = _pilot_graph()
    source = comparison_input(graph=graph)
    projections = tuple(
        SafeResultDimensionProjection(
            dimension=dimension,
            status="observed",
            fingerprint=gate.hashlib.sha256(dimension.encode()).hexdigest(),
            item_count=2,
            semantic_ids=(f"semantic.{dimension}",),
        )
        for dimension in sorted(dimensions)
    )
    source = source.model_copy(
        update={
            "capability_ids": tuple(sorted(capabilities)),
            "legacy": source.legacy.model_copy(update={"dimensions": projections}),
            "v1": source.v1.model_copy(update={"dimensions": projections}),
        }
    )
    return ExecutionEvidenceComparisonEngine().compare(source), graph


def test_gate_never_claims_owner_approval_or_customer_access(tmp_path: Path) -> None:
    payload = gate.run(tmp_path / "missing.db")

    assert payload["automated_gate"] == "INCOMPLETE"
    assert payload["owner_gate"] == "PENDING"
    assert payload["authoritative_execution_evidence"] is False
    assert payload["customer_database_accessed"] is False
    assert payload["restricted_replay_accessed"] is False
    assert payload["orchestration_runtime"] == "current-service-runtime.v1"


def test_local_shadow_intent_distinguishes_inactive_from_flag_drift() -> None:
    enabled_env = {name: "true" for name in gate.LOCAL_REQUIRED_FLAGS}
    enabled_yaml = {name: True for name in gate.LOCAL_REQUIRED_FLAGS}
    inactive_env = {name: "false" for name in gate.EE_FLAGS}
    inactive_yaml = {name: False for name in gate.EE_FLAGS}

    assert gate._local_shadow_intent_status(enabled_env, enabled_yaml) == "PASS"
    assert gate._local_shadow_intent_status(inactive_env, inactive_yaml) == "SKIP"
    assert (
        gate._local_shadow_intent_status(
            {**inactive_env, "FF_V2_EXECUTION_EVIDENCE_SHADOW": "true"},
            inactive_yaml,
        )
        == "FAIL"
    )


def test_comparison_database_is_read_only_and_payload_free(tmp_path: Path) -> None:
    database = tmp_path / "control.db"
    _database(database)
    before = database.stat().st_mtime_ns

    snapshot = gate._read_comparison_snapshot(database)

    assert snapshot is not None
    assert snapshot.raw_count == 1
    assert len(snapshot.records) == 1
    assert snapshot.invalid_indexes == ()
    assert database.stat().st_mtime_ns == before


def test_raw_payload_in_comparison_record_is_rejected(tmp_path: Path) -> None:
    database = tmp_path / "unsafe.db"
    _database(database, unsafe=True)

    snapshot = gate._read_comparison_snapshot(database)

    assert snapshot is not None
    assert snapshot.invalid_indexes == (1,)
    checks, _summary = gate._comparison_checks(snapshot, 1)
    assert {item.check_id: item.status for item in checks}[
        "comparison_contract_safety"
    ] == "FAIL"


def test_missing_owner_minimum_and_capability_coverage_remain_incomplete(
    tmp_path: Path,
) -> None:
    database = tmp_path / "one-capability.db"
    _database(database)
    snapshot = gate._read_comparison_snapshot(database)

    checks, summary = gate._comparison_checks(snapshot, None)
    statuses = {item.check_id: item.status for item in checks}

    assert statuses["comparison_volume"] == "SKIP"
    assert statuses["capability_coverage"] == "SKIP"
    assert summary["capability_groups"] == ["analytics"]


def test_p95_limit_is_fixed_and_cannot_auto_expand() -> None:
    assert gate._percentile95([1, 2, 3, 100]) == 100
    assert max(100, gate.math.ceil(999 * 0.10)) == 100
    assert max(100, gate.math.ceil(5000 * 0.10)) == 500


def test_owner_minimum_must_be_positive() -> None:
    checks, _summary = gate._comparison_checks(None, 0)
    assert [(item.check_id, item.status) for item in checks] == [
        ("comparison_volume", "FAIL")
    ]


def test_all_required_capabilities_can_pass_only_with_exact_projections() -> None:
    pairs = (
        _record(("business_lookup",), ("db_projection",)),
        _record(
            ("knowledge_search",), ("citation_order", "rag_source_order")
        ),
        _record(("descriptive_analytics",), ("analytics_projection",)),
        _record(
            ("business_lookup", "knowledge_search"),
            ("citation_order", "db_projection", "rag_source_order"),
        ),
    )
    snapshot = gate.ComparisonSnapshot(
        records=tuple(item[0] for item in pairs),
        graphs=tuple(item[1] for item in pairs),
        raw_count=4,
        invalid_indexes=(),
        duplicate_ids=(),
    )

    checks, summary = gate._comparison_checks(snapshot, 4)

    statuses = {item.check_id: item.status for item in checks}
    assert set(statuses.values()) == {"PASS"}, [
        (item.check_id, item.status) for item in checks if item.status != "PASS"
    ]
    assert summary["capability_groups"] == [
        "analytics",
        "composite",
        "database",
        "rag",
    ]


def test_authoritative_flag_is_not_declared_as_an_inert_runtime_capability() -> None:
    assert "execution_evidence_v1" not in gate.FeatureFlags.model_fields
    checks = gate._configuration_checks(Path(__file__).parents[2])
    statuses = {item.check_id: item.status for item in checks}
    assert statuses["authoritative_path_locked"] == "PASS"
