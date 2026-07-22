"""Offline QR-12 pilot gate; never opens a customer connector or live API.

This script audits configuration mirrors, required artifacts, and the safe
shape of optional RoutePlan comparison records. It deliberately does not read
DSNs, credentials, customer rows, raw queries, or restricted replay payloads.
Owner review remains a separate manual gate.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

import yaml


REPO_ROOT = Path(__file__).resolve().parents[2]
API_ROOT = REPO_ROOT / "apps" / "api"
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from app.core.config import FeatureFlags  # noqa: E402


QR_FLAGS = {
    "FF_V2_QUERY_ENVELOPE_V1",
    "FF_V2_GOAL_ROUTING_V1",
    "FF_V2_AUTHORIZED_SCOPE_GRANT",
    "FF_V2_PENDING_ROUTE_STATE",
    "FF_V2_ROUTE_PLAN_SHADOW",
    "FF_V2_ROUTE_PLAN_V1",
}
REQUIRED_ARTIFACTS = (
    "docs/api/query_envelope_v1.md",
    "docs/api/route_plan_v1.md",
    "apps/api/app/application/route_plan_service.py",
    "apps/api/app/application/legacy_execution_intent_adapter.py",
    "apps/api/alembic/versions/20260721_0016_pending_route_state.py",
    "tests/evaluation/route_plan_frozen_eval_v1.jsonl",
)
SAFE_COMPARISON_KEYS = {
    "schema_version",
    "comparison_id",
    "request_id",
    "trace_id",
    "release_id",
    "legacy_route_label",
    "new_disposition",
    "goal_types",
    "goal_count",
    "dependency_count",
    "missing_requirements",
    "scope_outcome",
    "deterministic_conflict_codes",
    "model_source",
    "legacy_latency_ms",
    "new_latency_ms",
    "outcome",
    "reason_codes",
    "created_at",
}
FORBIDDEN_KEY_PARTS = {
    "query",
    "history",
    "sql",
    "dsn",
    "token",
    "password",
    "row_data",
    "candidate_payload",
}


@dataclass(frozen=True)
class Check:
    check_id: str
    status: str
    evidence: str


def _env_names(path: Path) -> set[str]:
    names: set[str] = set()
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        match = re.match(r"\s*(FF_V2_[A-Z0-9_]+)\s*=", line)
        if match:
            names.add(match.group(1))
    return names


def _yaml_flag_names(path: Path) -> set[str]:
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    flags = payload.get("feature_flags", {})
    return {f"FF_V2_{str(name).upper()}" for name in flags}


def _has_chinese_comment(path: Path, flag_name: str) -> bool:
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    for index, line in enumerate(lines):
        if re.match(rf"\s*{re.escape(flag_name)}\s*=", line):
            comments: list[str] = []
            cursor = index - 1
            while cursor >= 0 and lines[cursor].lstrip().startswith("#"):
                comments.append(lines[cursor])
                cursor -= 1
            return any(re.search(r"[\u4e00-\u9fff]", item) for item in comments)
    return False


def _configuration_checks() -> list[Check]:
    expected = {f"FF_V2_{name.upper()}" for name in FeatureFlags.model_fields}
    paths = {
        "env_example": REPO_ROOT / ".env.example",
        "yaml_local": API_ROOT / "config" / "application.local.yaml",
        "yaml_example": API_ROOT / "config" / "application.example.yaml",
    }
    observed = {
        "env_example": _env_names(paths["env_example"]),
        "yaml_local": _yaml_flag_names(paths["yaml_local"]),
        "yaml_example": _yaml_flag_names(paths["yaml_example"]),
    }
    checks = [
        Check(
            f"config_sync_{name}",
            "PASS" if names == expected else "FAIL",
            f"expected={len(expected)}, observed={len(names)}, missing={sorted(expected-names)}, extra={sorted(names-expected)}",
        )
        for name, names in observed.items()
    ]
    root_env = REPO_ROOT / ".env"
    root_names = _env_names(root_env) if root_env.exists() else set()
    checks.append(
        Check(
            "root_env_qr_switches",
            "PASS" if QR_FLAGS.issubset(root_names) else "FAIL",
            f"present={len(QR_FLAGS & root_names)}/{len(QR_FLAGS)}; values deliberately not printed",
        )
    )
    for path in (root_env, paths["env_example"]):
        checks.append(
            Check(
                f"chinese_comments_{path.name}",
                "PASS"
                if path.exists() and all(_has_chinese_comment(path, flag) for flag in QR_FLAGS)
                else "FAIL",
                "all QR switches must have an immediately adjacent Chinese purpose/rollback comment",
            )
        )
    return checks


def _artifact_checks() -> list[Check]:
    missing = [item for item in REQUIRED_ARTIFACTS if not (REPO_ROOT / item).is_file()]
    return [
        Check(
            "required_artifacts",
            "PASS" if not missing else "FAIL",
            f"present={len(REQUIRED_ARTIFACTS)-len(missing)}/{len(REQUIRED_ARTIFACTS)}, missing={missing}",
        )
    ]


def _comparison_checks(path: Path) -> tuple[list[Check], dict[str, int]]:
    if not path.is_file():
        return (
            [
                Check(
                    "comparison_records",
                    "SKIP",
                    "no local shadow comparison file; owner threshold cannot be approved yet",
                )
            ],
            {},
        )
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    unsafe = []
    for index, record in enumerate(records, start=1):
        keys = set(record)
        if not keys.issubset(SAFE_COMPARISON_KEYS):
            unsafe.append(index)
        if any(any(part in key.lower() for part in FORBIDDEN_KEY_PARTS) for key in keys):
            unsafe.append(index)
    outcomes = Counter(str(record.get("outcome", "unknown")) for record in records)
    return (
        [
            Check(
                "comparison_records",
                "PASS" if records and not unsafe else "FAIL",
                f"records={len(records)}, unsafe_record_indexes={sorted(set(unsafe))}",
            )
        ],
        dict(sorted(outcomes.items())),
    )


def run(comparison_log: Path) -> dict:
    comparison_checks, outcomes = _comparison_checks(comparison_log)
    checks = _configuration_checks() + _artifact_checks() + comparison_checks
    automated_gate = (
        "FAIL"
        if any(check.status == "FAIL" for check in checks)
        else "INCOMPLETE"
        if any(check.status == "SKIP" for check in checks)
        else "PASS"
    )
    return {
        "schema_version": "query-routing-pilot-gate.v1",
        "generated_at": datetime.now(UTC).isoformat(),
        "scope": "offline_no_customer_connector",
        "checks": [asdict(check) for check in checks],
        "comparison_outcomes": outcomes,
        "automated_gate": automated_gate,
        "owner_gate": "PENDING",
        "customer_database_accessed": False,
    }


def _write_report(payload: dict, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "query_routing_pilot_gate.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    rows = [
        "# Query Routing 客户试点前门禁",
        "",
        f"- 自动门禁：`{payload['automated_gate']}`",
        f"- Owner Gate：`{payload['owner_gate']}`",
        "- 客户数据库访问：`false`",
        "",
        "| 检查 | 状态 | 证据 |",
        "|---|---|---|",
    ]
    for check in payload["checks"]:
        evidence = str(check["evidence"]).replace("|", "\\|")
        rows.append(f"| {check['check_id']} | {check['status']} | {evidence} |")
    (output_dir / "query_routing_pilot_gate.md").write_text(
        "\n".join(rows) + "\n",
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--comparison-log",
        type=Path,
        default=REPO_ROOT / "logs" / "route_comparisons.jsonl",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=REPO_ROOT / ".tmp" / "query_routing_pilot",
    )
    args = parser.parse_args()
    payload = run(args.comparison_log)
    _write_report(payload, args.output_dir)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if payload["automated_gate"] == "PASS":
        return 0
    return 2 if payload["automated_gate"] == "INCOMPLETE" else 1


if __name__ == "__main__":
    raise SystemExit(main())
