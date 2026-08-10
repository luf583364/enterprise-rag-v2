"""Offline EE-14 gate for the Execution -> Evidence interface.

The gate reads only repository configuration, immutable evaluation metadata,
and payload-free comparison projections from the local application control
database.  It never imports a customer connector, executes a tool, reads a
restricted replay payload, or changes the authoritative chat path.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sqlite3
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml


REPO_ROOT = Path(__file__).resolve().parents[2]
API_ROOT = REPO_ROOT / "apps" / "api"
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from app.application.current_orchestration_runtime import (  # noqa: E402
    CurrentOrchestrationRuntime,
)
from app.core.config import FeatureFlags  # noqa: E402
from app.domain.observability.execution_evidence_comparison import (  # noqa: E402
    ExecutionEvidenceComparisonRecord,
)
from app.domain.observability.execution_evidence_trace import (  # noqa: E402
    OrchestrationGraphView,
)


SCHEMA_VERSION = "execution-evidence-pilot-gate.v1"
FROZEN_EVAL_PATH = "tests/evaluation/execution_evidence_frozen_eval_v1.jsonl"
FROZEN_EVAL_SHA256 = (
    "d1a39a76f43b00e252d6a6f68f9e658bc6c884b641d187628de6a93b04513746"
)
AUTHORITATIVE_FLAG = "FF_V2_EXECUTION_EVIDENCE_V1"
EE_FLAGS = {
    "FF_V2_EXECUTION_EVIDENCE_COMPARISON",
    "FF_V2_EXECUTION_EVIDENCE_SHADOW",
}
LOCAL_REQUIRED_FLAGS = EE_FLAGS | {
    "FF_V2_AUTHORIZED_SCOPE_GRANT",
    "FF_V2_OBSERVABILITY",
    "FF_V2_QUERY_ENVELOPE_V1",
    "FF_V2_ROUTE_PLAN_V1",
    "FF_V2_TRACE_LINEAGE",
}
REQUIRED_ARTIFACTS = (
    "docs/api/execution_result_v1.md",
    "docs/api/evidence_ingress_v1.md",
    "docs/api/evidence_admission_v1.md",
    "docs/api/evidence_bundle_v1.md",
    "docs/api/evidence_sufficiency_delta_v1.md",
    "docs/api/execution_evidence_comparison_v1.md",
    "docs/decisions/2026-07-22-execution-evidence-runtime-v1.md",
    "docs/migration/execution_evidence_compatibility_ledger.md",
    "apps/api/app/application/orchestration_runtime.py",
    "apps/api/app/application/current_orchestration_runtime.py",
    "apps/api/app/application/execution_evidence_shadow.py",
    "apps/api/app/application/execution_evidence_comparison_service.py",
    "apps/api/app/domain/evidence/ports.py",
    "apps/api/app/domain/observability/execution_evidence_comparison.py",
    "apps/web/src/modules/console/pages/ExecutionEvidenceComparisonPage.vue",
    FROZEN_EVAL_PATH,
)
REQUIRED_GUARD_FILES = (
    "apps/api/app/tests/test_execution_evidence_single_invocation_v1.py",
    "apps/api/app/tests/test_execution_evidence_passive_shadow_v1.py",
    "apps/api/app/tests/test_execution_evidence_shadow_failure_v1.py",
    "apps/api/app/tests/test_execution_scope_binding_v1.py",
    "apps/api/app/tests/test_evidence_ingestion_policy_v1.py",
    "apps/api/app/tests/test_evidence_layer_isolation_v1.py",
    "apps/api/app/tests/test_evidence_sufficiency_v1.py",
    "apps/api/app/tests/test_delta_replan_scope_v1.py",
    "apps/api/app/tests/test_execution_evidence_trace_v1.py",
    "apps/api/app/tests/test_execution_evidence_replay_safety_v1.py",
    "apps/web/src/modules/console/pages/ExecutionEvidenceComparisonPage.test.ts",
)
REQUIRED_CAPABILITY_GROUPS = {
    "database": frozenset({"business_lookup"}),
    "rag": frozenset({"knowledge_search"}),
    "analytics": frozenset({"descriptive_analytics"}),
}
REQUIRED_GRAPH_STAGES = {
    "normalization",
    "evidence_validation",
    "coverage",
    "sufficiency",
}
ALLOWED_GRAPH_RUNTIMES = {"current-service-runtime.v1", "passive-shadow"}
FORBIDDEN_KEYS = {
    "connection_string",
    "cookie",
    "document_text",
    "history",
    "password",
    "payload",
    "raw_query",
    "rows",
    "sql",
    "token",
}
SENSITIVE_PATTERNS = (
    re.compile(r"\b(?:RD|EP)\d{8,16}\b", re.IGNORECASE),
    re.compile(r"\b1\d{10}\b"),
    re.compile(r"\b\d{17}[0-9Xx]\b"),
    re.compile(r"(?:mysql|postgres(?:ql)?|oracle|jdbc)://", re.IGNORECASE),
    re.compile(r"\bselect\b.+\bfrom\b", re.IGNORECASE),
)


@dataclass(frozen=True)
class Check:
    check_id: str
    status: str
    evidence: str


@dataclass(frozen=True)
class ComparisonSnapshot:
    records: tuple[ExecutionEvidenceComparisonRecord, ...]
    graphs: tuple[OrchestrationGraphView, ...]
    raw_count: int
    invalid_indexes: tuple[int, ...]
    duplicate_ids: tuple[str, ...]


def _env_entries(path: Path) -> tuple[set[str], dict[str, str], set[str]]:
    names: set[str] = set()
    values: dict[str, str] = {}
    duplicates: set[str] = set()
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        match = re.match(r"\s*(FF_V2_[A-Z0-9_]+)\s*=\s*([^#\s]+)", line)
        if not match:
            continue
        name, value = match.groups()
        if name in names:
            duplicates.add(name)
        names.add(name)
        values[name] = value.lower()
    return names, values, duplicates


def _env_value(path: Path, name: str) -> str | None:
    pattern = re.compile(rf"\s*{re.escape(name)}\s*=\s*([^#\s]*)")
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        match = pattern.fullmatch(line)
        if match:
            return match.group(1)
    return None


def _yaml_flags(path: Path) -> dict[str, object]:
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    flags = payload.get("feature_flags", {})
    if not isinstance(flags, dict):
        return {}
    return {f"FF_V2_{str(name).upper()}": value for name, value in flags.items()}


def _has_adjacent_chinese_comment(path: Path, name: str, *, yaml_key: bool) -> bool:
    key = name.removeprefix("FF_V2_").lower() if yaml_key else name
    separator = ":" if yaml_key else "="
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    pattern = re.compile(rf"\s*{re.escape(key)}\s*{re.escape(separator)}")
    for index, line in enumerate(lines):
        if not pattern.match(line):
            continue
        previous = lines[index - 1].strip() if index else ""
        return previous.startswith("#") and bool(re.search(r"[\u4e00-\u9fff]", previous))
    return False


def _local_shadow_intent_status(
    root_values: dict[str, str],
    local_yaml: dict[str, object],
) -> str:
    """Distinguish an intentionally inactive pilot from unsafe flag drift."""

    if all(root_values.get(name) == "true" for name in LOCAL_REQUIRED_FLAGS) and all(
        local_yaml.get(name) is True for name in LOCAL_REQUIRED_FLAGS
    ):
        return "PASS"
    if all(root_values.get(name) == "false" for name in EE_FLAGS) and all(
        local_yaml.get(name) is False for name in EE_FLAGS
    ):
        return "SKIP"
    return "FAIL"


def _configuration_checks(repo_root: Path) -> list[Check]:
    expected = {f"FF_V2_{name.upper()}" for name in FeatureFlags.model_fields}
    paths = {
        "root_env": repo_root / ".env",
        "env_example": repo_root / ".env.example",
        "yaml_local": repo_root / "apps/api/config/application.local.yaml",
        "yaml_example": repo_root / "apps/api/config/application.example.yaml",
    }
    root_names, root_values, root_duplicates = _env_entries(paths["root_env"])
    example_names, example_values, example_duplicates = _env_entries(
        paths["env_example"]
    )
    local_yaml = _yaml_flags(paths["yaml_local"])
    example_yaml = _yaml_flags(paths["yaml_example"])
    observed = {
        "root_env": root_names,
        "env_example": example_names,
        "yaml_local": set(local_yaml),
        "yaml_example": set(example_yaml),
    }
    checks = [
        Check(
            f"config_sync_{name}",
            "PASS" if names == expected else "FAIL",
            f"expected={len(expected)}, observed={len(names)}, "
            f"missing={sorted(expected - names)}, extra={sorted(names - expected)}",
        )
        for name, names in observed.items()
    ]
    strict_booleans = (
        all(value in {"true", "false"} for value in root_values.values())
        and all(value in {"true", "false"} for value in example_values.values())
        and all(type(value) is bool for value in local_yaml.values())
        and all(type(value) is bool for value in example_yaml.values())
    )
    checks.extend(
        (
            Check(
                "config_no_duplicates",
                "PASS" if not root_duplicates and not example_duplicates else "FAIL",
                f"root={sorted(root_duplicates)}, example={sorted(example_duplicates)}",
            ),
            Check(
                "config_strict_booleans",
                "PASS" if strict_booleans else "FAIL",
                "all feature-flag surfaces must use strict booleans",
            ),
            Check(
                "ee_typed_defaults_false",
                "PASS"
                if all(
                    FeatureFlags.model_fields[
                        name.removeprefix("FF_V2_").lower()
                    ].default
                    is False
                    for name in EE_FLAGS
                )
                else "FAIL",
                "Shadow and Comparison typed defaults must remain false",
            ),
            Check(
                "example_defaults_false",
                "PASS"
                if all(example_values.get(name) == "false" for name in expected)
                and all(example_yaml.get(name) is False for name in expected)
                else "FAIL",
                "all example flags must remain false",
            ),
            Check(
                "local_shadow_intent",
                _local_shadow_intent_status(root_values, local_yaml),
                (
                    "PASS=isolated Shadow pilot enabled with all controls; "
                    "SKIP=Shadow/Comparison intentionally disabled; "
                    "FAIL=partial or drifting configuration"
                ),
            ),
            Check(
                "authoritative_path_locked",
                "PASS"
                if root_values.get(AUTHORITATIVE_FLAG, "false") == "false"
                and local_yaml.get(AUTHORITATIVE_FLAG, False) is False
                else "FAIL",
                "authoritative Execution/Evidence V1 is unavailable and effectively false",
            ),
            Check(
                "current_runtime_locked",
                "PASS"
                if CurrentOrchestrationRuntime.runtime_id == "current-service-runtime.v1"
                else "FAIL",
                f"runtime={CurrentOrchestrationRuntime.runtime_id}; LangGraph is not selected",
            ),
            Check(
                "customer_db_shadow_slots_empty",
                "PASS"
                if _env_value(
                    paths["root_env"], "EXECUTION_EVIDENCE_SHADOW_SAFE_DB_SLOTS"
                )
                == ""
                and _env_value(
                    paths["env_example"],
                    "EXECUTION_EVIDENCE_SHADOW_SAFE_DB_SLOTS",
                )
                == ""
                else "FAIL",
                "safe DB slot allowlist must stay empty for this offline gate",
            ),
        )
    )
    for config_path, yaml_key in (
        (paths["root_env"], False),
        (paths["env_example"], False),
        (paths["yaml_local"], True),
        (paths["yaml_example"], True),
    ):
        checks.append(
            Check(
                f"ee_chinese_comments_{config_path.name}",
                "PASS"
                if all(
                    _has_adjacent_chinese_comment(
                        config_path, name, yaml_key=yaml_key
                    )
                    for name in EE_FLAGS
                )
                else "FAIL",
                "EE switches require an immediately adjacent Chinese comment",
            )
        )
    return checks


def _canonical_file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _artifact_checks(repo_root: Path) -> list[Check]:
    missing = [item for item in REQUIRED_ARTIFACTS if not (repo_root / item).is_file()]
    missing_guards = [
        item for item in REQUIRED_GUARD_FILES if not (repo_root / item).is_file()
    ]
    frozen_path = repo_root / FROZEN_EVAL_PATH
    actual_hash = (
        _canonical_file_sha256(frozen_path) if frozen_path.is_file() else None
    )
    return [
        Check(
            "ee01_ee13_artifacts",
            "PASS" if not missing else "FAIL",
            f"present={len(REQUIRED_ARTIFACTS) - len(missing)}/{len(REQUIRED_ARTIFACTS)}, missing={missing}",
        ),
        Check(
            "required_guard_files",
            "PASS" if not missing_guards else "FAIL",
            f"present={len(REQUIRED_GUARD_FILES) - len(missing_guards)}/{len(REQUIRED_GUARD_FILES)}, missing={missing_guards}",
        ),
        Check(
            "frozen_eval_hash",
            "PASS" if actual_hash == FROZEN_EVAL_SHA256 else "FAIL",
            f"expected={FROZEN_EVAL_SHA256}, actual={actual_hash}",
        ),
    ]


def _walk(value: object):
    if isinstance(value, dict):
        for key, item in value.items():
            yield str(key), item
            yield from _walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk(item)


def _payload_is_safe(value: dict[str, Any]) -> bool:
    for key, item in _walk(value):
        if key.lower() in FORBIDDEN_KEYS:
            return False
        if isinstance(item, str) and any(pattern.search(item) for pattern in SENSITIVE_PATTERNS):
            return False
    return True


def _read_comparison_snapshot(path: Path) -> ComparisonSnapshot | None:
    if not path.is_file():
        return None
    uri = f"file:{path.resolve().as_posix()}?mode=ro"
    with sqlite3.connect(uri, uri=True) as connection:
        connection.execute("PRAGMA query_only = ON")
        table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' "
            "AND name='execution_evidence_comparisons'"
        ).fetchone()
        if table is None:
            return ComparisonSnapshot((), (), 0, (), ())
        columns = {
            str(row[1])
            for row in connection.execute(
                "PRAGMA table_info(execution_evidence_comparisons)"
            ).fetchall()
        }
        required_columns = {
            "comparison_id",
            "created_at",
            "expires_at",
            "record_hash",
            "record_json",
            "graph_json",
        }
        if not required_columns <= columns:
            raise ValueError("comparison control table has an unsupported schema")
        rows = connection.execute(
            "SELECT record_hash, record_json, graph_json "
            "FROM execution_evidence_comparisons WHERE expires_at > ? "
            "ORDER BY created_at, comparison_id",
            (datetime.now(UTC).isoformat(),),
        ).fetchall()

    records: list[ExecutionEvidenceComparisonRecord] = []
    graphs: list[OrchestrationGraphView] = []
    invalid: list[int] = []
    ids: list[str] = []
    for index, (stored_hash, record_json, graph_json) in enumerate(rows, start=1):
        try:
            raw_record = (
                json.loads(record_json) if isinstance(record_json, str) else record_json
            )
            raw_graph = (
                json.loads(graph_json) if isinstance(graph_json, str) else graph_json
            )
            if not isinstance(raw_record, dict) or not _payload_is_safe(raw_record):
                raise ValueError("unsafe comparison projection")
            record = ExecutionEvidenceComparisonRecord.model_validate(raw_record)
            if record.record_hash != stored_hash:
                raise ValueError("comparison hash mismatch")
            if raw_graph is None or not isinstance(raw_graph, dict) or not _payload_is_safe(raw_graph):
                raise ValueError("missing or unsafe graph projection")
            graph = OrchestrationGraphView.model_validate(raw_graph)
            if (
                record.graph_ref != graph.graph_id
                or record.graph_hash != graph.graph_hash
                or record.request_ref != graph.request_ref
            ):
                raise ValueError("graph lineage mismatch")
            records.append(record)
            graphs.append(graph)
            ids.append(record.comparison_id)
        except (TypeError, ValueError, json.JSONDecodeError):
            invalid.append(index)
    duplicates = tuple(
        sorted(item for item, count in Counter(ids).items() if count > 1)
    )
    return ComparisonSnapshot(
        tuple(records), tuple(graphs), len(rows), tuple(invalid), duplicates
    )


def _percentile95(values: list[int]) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * 0.95) - 1)]


def _dimension_status(
    record: ExecutionEvidenceComparisonRecord, dimension: str
) -> tuple[str, str] | None:
    for item in record.dimensions:
        if item.dimension == dimension:
            return item.outcome, ",".join(item.reason_codes)
    return None


def _observed_projection(
    record: ExecutionEvidenceComparisonRecord, dimension: str
) -> bool:
    legacy = {item.dimension: item for item in record.legacy.dimensions}.get(dimension)
    current = {item.dimension: item for item in record.v1.dimensions}.get(dimension)
    return bool(
        legacy
        and current
        and legacy.status == "observed"
        and current.status == "observed"
        and legacy.fingerprint == current.fingerprint
        and legacy.item_count == current.item_count
        and legacy.semantic_ids == current.semantic_ids
    )


def _comparison_checks(
    snapshot: ComparisonSnapshot | None, minimum_records: int | None
) -> tuple[list[Check], dict[str, object]]:
    if minimum_records is not None and minimum_records < 1:
        return (
            [
                Check(
                    "comparison_volume",
                    "FAIL",
                    "owner-defined minimum must be a positive integer",
                )
            ],
            {"records": 0, "capability_groups": []},
        )
    if snapshot is None or snapshot.raw_count == 0:
        return (
            [
                Check(
                    "comparison_samples",
                    "SKIP",
                    "no payload-free local Comparison samples are available",
                ),
                Check(
                    "comparison_volume",
                    "SKIP",
                    "owner-defined minimum cannot be evaluated without samples",
                ),
            ],
            {"records": 0, "capability_groups": []},
        )

    records = list(snapshot.records)
    groups: set[str] = set()
    projections_ok = True
    for record in records:
        capabilities = set(record.capability_ids)
        if len(capabilities) > 1:
            groups.add("composite")
        if REQUIRED_CAPABILITY_GROUPS["database"] <= capabilities:
            groups.add("database")
            projections_ok &= _observed_projection(record, "db_projection")
        if REQUIRED_CAPABILITY_GROUPS["rag"] <= capabilities:
            groups.add("rag")
            projections_ok &= _observed_projection(record, "rag_source_order")
            projections_ok &= _observed_projection(record, "citation_order")
        if REQUIRED_CAPABILITY_GROUPS["analytics"] <= capabilities:
            groups.add("analytics")
            projections_ok &= _observed_projection(record, "analytics_projection")

    lineage_ok = all(
        record.legacy.lineage == record.v1.lineage
        and _dimension_status(record, "lineage")
        and _dimension_status(record, "lineage")[0] == "match"
        for record in records
    )
    data_access_ok = all(
        record.legacy.data_access_count == record.v1.data_access_count
        and _dimension_status(record, "data_access_count")
        and _dimension_status(record, "data_access_count")[0] == "match"
        for record in records
    )
    memory_ok = all(
        record.legacy.memory_read_count == record.v1.memory_read_count
        and record.v1.memory_read_count <= 1
        and _dimension_status(record, "memory_read_count")
        and _dimension_status(record, "memory_read_count")[0] == "match"
        for record in records
    )
    governance_ok = all(
        record.v1.governance.applied
        and record.v1.governance.delta_attempts <= 1
        and record.legacy.governance.applied is False
        for record in records
    )
    verdicts_ok = all(
        record.comparability == "comparable"
        and record.verdict in {"match", "expected_governance_delta"}
        and all(
            item.outcome in {"match", "expected_governance_delta"}
            for item in record.dimensions
        )
        for record in records
    )
    graph_ok = len(snapshot.graphs) == len(records) and all(
        graph.orchestration_runtime in ALLOWED_GRAPH_RUNTIMES
        and REQUIRED_GRAPH_STAGES <= {node.kind for node in graph.nodes}
        for graph in snapshot.graphs
    )
    p95_legacy = _percentile95([record.legacy.duration_ms for record in records])
    p95_delta = _percentile95([record.latency_delta_ms for record in records])
    latency_limit = max(100, math.ceil(p95_legacy * 0.10))
    checks = [
        Check(
            "comparison_contract_safety",
            "PASS"
            if not snapshot.invalid_indexes and not snapshot.duplicate_ids
            else "FAIL",
            f"raw={snapshot.raw_count}, valid={len(records)}, invalid_indexes={list(snapshot.invalid_indexes)}, duplicate_ids={list(snapshot.duplicate_ids)}",
        ),
        Check(
            "comparison_volume",
            "SKIP"
            if minimum_records is None or len(records) < minimum_records
            else "PASS",
            "owner minimum not supplied"
            if minimum_records is None
            else f"valid={len(records)}, owner_minimum={minimum_records}",
        ),
        Check(
            "capability_coverage",
            "PASS"
            if {"database", "rag", "analytics", "composite"} <= groups
            else "SKIP",
            f"observed={sorted(groups)}, required=['analytics', 'composite', 'database', 'rag']",
        ),
        Check(
            "semantic_projection_identity",
            "PASS" if projections_ok else "FAIL",
            "DB, Analytics, RAG source order and Citation order must be exact",
        ),
        Check(
            "lineage_identity",
            "PASS" if lineage_ok else "FAIL",
            "legacy and v1 Grant/runtime/source snapshot lineage must match",
        ),
        Check(
            "data_access_count",
            "PASS" if data_access_ok else "FAIL",
            "v1 must not add a data-source invocation",
        ),
        Check(
            "memory_read_count",
            "PASS" if memory_ok else "FAIL",
            "v1 must not add a memory read and total reads must remain bounded to one",
        ),
        Check(
            "evidence_governance",
            "PASS" if governance_ok else "FAIL",
            "Evidence governance must be applied once with at most one bounded delta",
        ),
        Check(
            "comparison_verdicts",
            "PASS" if verdicts_ok else "FAIL",
            "mismatch, incomplete and comparison_error are gate blockers",
        ),
        Check(
            "trace_graph",
            "PASS" if graph_ok else "FAIL",
            "every record requires a validated real graph with Evidence stages",
        ),
        Check(
            "p95_latency_delta",
            "PASS" if p95_delta <= latency_limit else "FAIL",
            f"p95_delta_ms={p95_delta}, limit_ms={latency_limit}, p95_legacy_ms={p95_legacy}",
        ),
    ]
    summary = {
        "records": len(records),
        "capability_groups": sorted(groups),
        "verdicts": dict(sorted(Counter(item.verdict for item in records).items())),
        "p95_latency_delta_ms": p95_delta,
        "latency_limit_ms": latency_limit,
    }
    return checks, summary


def run(
    comparison_db: Path,
    *,
    minimum_comparison_records: int | None = None,
    repo_root: Path = REPO_ROOT,
) -> dict[str, object]:
    try:
        snapshot = _read_comparison_snapshot(comparison_db)
        comparison_checks, comparison_summary = _comparison_checks(
            snapshot, minimum_comparison_records
        )
    except (OSError, sqlite3.Error, TypeError, ValueError) as exc:
        comparison_checks = [
            Check(
                "comparison_contract_safety",
                "FAIL",
                f"local control database is unreadable or unsafe: {type(exc).__name__}",
            )
        ]
        comparison_summary = {"records": 0, "capability_groups": []}
    checks = (
        _configuration_checks(repo_root)
        + _artifact_checks(repo_root)
        + comparison_checks
    )
    automated_gate = (
        "FAIL"
        if any(item.status == "FAIL" for item in checks)
        else "INCOMPLETE"
        if any(item.status == "SKIP" for item in checks)
        else "PASS"
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now(UTC).isoformat(),
        "scope": "offline_payload_free_control_plane_only",
        "validation_order": [
            "DB",
            "RAG",
            "Analytics",
            "Single",
            "Composite",
            "Partial Failure",
            "Delta",
            "Isolation",
            "Trace",
            "Frontend",
            "Rollback",
        ],
        "checks": [asdict(item) for item in checks],
        "comparison_summary": comparison_summary,
        "comparison_minimum_required": minimum_comparison_records,
        "automated_gate": automated_gate,
        "owner_gate": "PENDING",
        "authoritative_execution_evidence": False,
        "orchestration_runtime": CurrentOrchestrationRuntime.runtime_id,
        "customer_database_accessed": False,
        "restricted_replay_accessed": False,
    }


def _write_report(payload: dict[str, object], output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "execution_evidence_pilot_gate.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    rows = [
        "# Execution → Evidence EE-14 离线门禁",
        "",
        f"- 自动门禁：`{payload['automated_gate']}`",
        f"- Owner Gate：`{payload['owner_gate']}`",
        "- 客户数据库访问：`false`",
        "- Restricted Replay 读取：`false`",
        "- 权威链路：`false`",
        f"- 当前编排运行时：`{payload['orchestration_runtime']}`",
        "",
        "| 检查项 | 状态 | 证据 |",
        "|---|---|---|",
    ]
    for check in payload["checks"]:
        evidence = str(check["evidence"]).replace("|", "\\|")
        rows.append(f"| {check['check_id']} | {check['status']} | {evidence} |")
    (output_dir / "execution_evidence_pilot_gate.md").write_text(
        "\n".join(rows) + "\n", encoding="utf-8"
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--comparison-db",
        type=Path,
        default=REPO_ROOT / "data" / "app.db",
        help="Local application control SQLite; customer databases are forbidden.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=REPO_ROOT / ".tmp" / "execution_evidence_pilot",
    )
    parser.add_argument(
        "--minimum-comparison-records",
        type=int,
        default=None,
        help="Owner-approved sample minimum; omitting it keeps the gate incomplete.",
    )
    args = parser.parse_args()
    payload = run(
        args.comparison_db,
        minimum_comparison_records=args.minimum_comparison_records,
    )
    _write_report(payload, args.output_dir)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if payload["automated_gate"] == "PASS":
        return 0
    return 2 if payload["automated_gate"] == "INCOMPLETE" else 1


if __name__ == "__main__":
    raise SystemExit(main())
