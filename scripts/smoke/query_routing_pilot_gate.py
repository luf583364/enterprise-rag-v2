"""Offline QR-12 pilot gate; never opens a customer connector or live API.

This script audits configuration mirrors, required artifacts, and the safe
shape of optional RoutePlan comparison records. It deliberately does not read
DSNs, credentials, customer rows, raw queries, or restricted replay payloads.
Owner review remains a separate manual gate.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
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
from app.domain.query_routing.comparison import RoutePlanComparisonRecord  # noqa: E402


QR_FLAGS = {
    "FF_V2_QUERY_ENVELOPE_V1",
    "FF_V2_GOAL_ROUTING_V1",
    "FF_V2_AUTHORIZED_SCOPE_GRANT",
    "FF_V2_PENDING_ROUTE_STATE",
    "FF_V2_ROUTE_PLAN_SHADOW",
    "FF_V2_ROUTE_PLAN_V1",
}
FROZEN_EVAL_PATH = "tests/evaluation/route_plan_frozen_eval_v1.jsonl"
FROZEN_EVAL_SHA256 = "e2578d8388900728183de5442dee51d88c29921bccc63923b0476cca3eee28a9"
VALIDATION_SNAPSHOT_PATH = "apps/api/data/lf_ceshi_analytics.db"
REQUIRED_ARTIFACTS = (
    "docs/api/query_envelope_v1.md",
    "docs/api/route_plan_v1.md",
    "apps/api/app/application/route_plan_service.py",
    "apps/api/app/application/legacy_execution_intent_adapter.py",
    "apps/api/alembic/versions/20260721_0016_pending_route_state.py",
    FROZEN_EVAL_PATH,
)
SAFE_COMPARISON_KEYS = set(RoutePlanComparisonRecord.model_fields)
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
    names, _values, _duplicates = _env_entries(path)
    return names


def _env_entries(path: Path) -> tuple[set[str], dict[str, str], set[str]]:
    names: set[str] = set()
    values: dict[str, str] = {}
    duplicates: set[str] = set()
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        match = re.match(r"\s*(FF_V2_[A-Z0-9_]+)\s*=\s*([^#\s]+)", line)
        if match:
            name, value = match.groups()
            if name in names:
                duplicates.add(name)
            names.add(name)
            values[name] = value.lower()
    return names, values, duplicates


def _yaml_flag_names(path: Path) -> set[str]:
    return set(_yaml_flag_values(path))


def _yaml_flag_values(path: Path) -> dict[str, object]:
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    flags = payload.get("feature_flags", {})
    if not isinstance(flags, dict):
        return {}
    return {f"FF_V2_{str(name).upper()}": value for name, value in flags.items()}


def _has_chinese_comment(path: Path, flag_name: str) -> bool:
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    for index, line in enumerate(lines):
        if re.match(rf"\s*{re.escape(flag_name)}\s*=", line):
            comments: list[str] = []
            cursor = index - 1
            while cursor >= 0 and lines[cursor].lstrip().startswith("#"):
                comments.append(lines[cursor])
                cursor -= 1
            return _comment_is_complete(comments)
    return False


def _has_chinese_yaml_comment(path: Path, flag_name: str) -> bool:
    key = flag_name.removeprefix("FF_V2_").lower()
    lines = path.read_text(encoding="utf-8").splitlines()
    for index, line in enumerate(lines):
        if re.match(rf"\s{{2}}{re.escape(key)}\s*:", line):
            comments: list[str] = []
            cursor = index - 1
            while cursor >= 0 and lines[cursor].lstrip().startswith("#"):
                comments.append(lines[cursor])
                cursor -= 1
            return _comment_is_complete(comments)
    return False


def _comment_is_complete(comments: list[str]) -> bool:
    text = " ".join(comments)
    return (
        re.search(r"[\u4e00-\u9fff]", text) is not None
        and "依赖" in text
        and ("数据" in text or "客户" in text)
        and ("关闭" in text or "回滚" in text)
    )


def _configuration_checks() -> list[Check]:
    expected = {f"FF_V2_{name.upper()}" for name in FeatureFlags.model_fields}
    paths = {
        "root_env": REPO_ROOT / ".env",
        "env_example": REPO_ROOT / ".env.example",
        "yaml_local": API_ROOT / "config" / "application.local.yaml",
        "yaml_example": API_ROOT / "config" / "application.example.yaml",
    }
    root_names, root_values, root_duplicates = _env_entries(paths["root_env"])
    example_names, example_values, example_duplicates = _env_entries(
        paths["env_example"]
    )
    yaml_local_values = _yaml_flag_values(paths["yaml_local"])
    yaml_example_values = _yaml_flag_values(paths["yaml_example"])
    observed = {
        "root_env": root_names,
        "env_example": example_names,
        "yaml_local": set(yaml_local_values),
        "yaml_example": set(yaml_example_values),
    }
    checks = [
        Check(
            f"config_sync_{name}",
            "PASS" if names == expected else "FAIL",
            f"expected={len(expected)}, observed={len(names)}, missing={sorted(expected - names)}, extra={sorted(names - expected)}",
        )
        for name, names in observed.items()
    ]
    checks.extend(
        [
            Check(
                "config_env_duplicates",
                "PASS" if not root_duplicates and not example_duplicates else "FAIL",
                f"root_duplicates={sorted(root_duplicates)}, example_duplicates={sorted(example_duplicates)}",
            ),
            Check(
                "qr_typed_defaults_false",
                "PASS"
                if all(
                    FeatureFlags.model_fields[
                        name.removeprefix("FF_V2_").lower()
                    ].default
                    is False
                    for name in QR_FLAGS
                )
                else "FAIL",
                "every QR typed feature-flag default must be false",
            ),
            Check(
                "template_defaults_false",
                "PASS"
                if all(example_values.get(name) == "false" for name in expected)
                and all(yaml_example_values.get(name) is False for name in expected)
                else "FAIL",
                "all example feature flags must be boolean false; values deliberately not printed",
            ),
            Check(
                "local_qr_intent_true",
                "PASS"
                if all(root_values.get(name) == "true" for name in QR_FLAGS)
                and all(yaml_local_values.get(name) is True for name in QR_FLAGS)
                else "FAIL",
                "all QR switches must be boolean true in the isolated local verification profile",
            ),
            Check(
                "boolean_flag_values",
                "PASS"
                if all(value in {"true", "false"} for value in root_values.values())
                and all(value in {"true", "false"} for value in example_values.values())
                and all(type(value) is bool for value in yaml_local_values.values())
                and all(type(value) is bool for value in yaml_example_values.values())
                else "FAIL",
                "feature flag values must be strict booleans on every configuration surface",
            ),
        ]
    )
    for path in (paths["root_env"], paths["env_example"]):
        checks.append(
            Check(
                f"chinese_comments_{path.name}",
                "PASS"
                if path.exists()
                and all(_has_chinese_comment(path, flag) for flag in QR_FLAGS)
                else "FAIL",
                "all QR switches must have an immediately adjacent Chinese purpose/rollback comment",
            )
        )
    for path in (paths["yaml_local"], paths["yaml_example"]):
        checks.append(
            Check(
                f"chinese_comments_{path.name}",
                "PASS"
                if all(_has_chinese_yaml_comment(path, flag) for flag in QR_FLAGS)
                else "FAIL",
                "all QR YAML mirrors need an immediately adjacent Chinese purpose/rollback comment",
            )
        )
    return checks


def _artifact_checks() -> list[Check]:
    missing = [item for item in REQUIRED_ARTIFACTS if not (REPO_ROOT / item).is_file()]
    frozen_path = REPO_ROOT / FROZEN_EVAL_PATH
    frozen_hash = _canonical_file_sha256(frozen_path) if frozen_path.is_file() else None
    return [
        Check(
            "required_artifacts",
            "PASS" if not missing else "FAIL",
            f"present={len(REQUIRED_ARTIFACTS) - len(missing)}/{len(REQUIRED_ARTIFACTS)}, missing={missing}",
        ),
        Check(
            "frozen_eval_hash",
            "PASS" if frozen_hash == FROZEN_EVAL_SHA256 else "FAIL",
            f"expected={FROZEN_EVAL_SHA256}, actual={frozen_hash}",
        ),
    ]


def _canonical_file_sha256(path: Path) -> str:
    payload = path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(payload).hexdigest()


def _validation_snapshot_check(path: Path) -> Check:
    if not path.is_file():
        return Check(
            "local_validation_snapshot",
            "SKIP",
            "local read-only analytics validation snapshot is absent; backend full gate cannot pass",
        )
    try:
        uri = f"file:{path.resolve().as_posix()}?mode=ro"
        with sqlite3.connect(uri, uri=True) as connection:
            tables = {
                str(row[0])
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                ).fetchall()
            }
            required_tables = {
                "sales_orders",
                "sales_rejected_rows",
                "lf_ceshi_snapshot_meta",
            }
            if not required_tables <= tables:
                raise ValueError(f"missing tables: {sorted(required_tables - tables)}")
            row_count = int(
                connection.execute("SELECT COUNT(*) FROM sales_orders").fetchone()[0]
            )
            rejected_count = int(
                connection.execute(
                    "SELECT COUNT(*) FROM sales_rejected_rows"
                ).fetchone()[0]
            )
            if row_count < 1:
                raise ValueError("sales_orders must not be empty")
    except (OSError, sqlite3.Error, TypeError, ValueError) as exc:
        return Check(
            "local_validation_snapshot",
            "FAIL",
            f"local snapshot is unreadable or structurally invalid: {type(exc).__name__}",
        )
    return Check(
        "local_validation_snapshot",
        "PASS",
        f"read_only=true, sales_orders={row_count}, rejected_rows={rejected_count}",
    )


def _comparison_checks(
    path: Path,
) -> tuple[list[Check], dict[str, int], dict[str, int]]:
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
            {},
        )
    raw_lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line]
    valid_records: list[RoutePlanComparisonRecord] = []
    unsafe: list[int] = []
    seen_ids: set[str] = set()
    for index, line in enumerate(raw_lines, start=1):
        try:
            record = json.loads(line)
            keys = set(record) if isinstance(record, dict) else set()
            if keys != SAFE_COMPARISON_KEYS or any(
                any(part in key.lower() for part in FORBIDDEN_KEY_PARTS) for key in keys
            ):
                raise ValueError("comparison record fields do not match the contract")
            validated = RoutePlanComparisonRecord.model_validate(record)
            if validated.comparison_id in seen_ids:
                raise ValueError("duplicate comparison_id")
            seen_ids.add(validated.comparison_id)
            valid_records.append(validated)
        except (TypeError, ValueError, json.JSONDecodeError):
            unsafe.append(index)
    outcomes = Counter(record.outcome for record in valid_records)
    reasons = Counter(code for record in valid_records for code in record.reason_codes)
    return (
        [
            Check(
                "comparison_records",
                "PASS" if raw_lines and not unsafe else "FAIL",
                f"records={len(raw_lines)}, valid={len(valid_records)}, unsafe_record_indexes={sorted(set(unsafe))}",
            )
        ],
        dict(sorted(outcomes.items())),
        dict(sorted(reasons.items())),
    )


def _comparison_volume_check(valid_count: int, minimum: int | None) -> Check:
    if minimum is None:
        return Check(
            "comparison_volume",
            "SKIP",
            "owner-defined minimum comparison count was not supplied",
        )
    if minimum < 1:
        return Check(
            "comparison_volume",
            "FAIL",
            "minimum comparison count must be a positive integer",
        )
    return Check(
        "comparison_volume",
        "PASS" if valid_count >= minimum else "SKIP",
        f"valid={valid_count}, owner_minimum={minimum}",
    )


def run(comparison_log: Path, minimum_comparison_records: int | None = None) -> dict:
    comparison_checks, outcomes, reason_codes = _comparison_checks(comparison_log)
    valid_count = sum(outcomes.values())
    checks = (
        _configuration_checks()
        + _artifact_checks()
        + [_validation_snapshot_check(REPO_ROOT / VALIDATION_SNAPSHOT_PATH)]
        + comparison_checks
        + [_comparison_volume_check(valid_count, minimum_comparison_records)]
    )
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
        "comparison_reason_codes": reason_codes,
        "comparison_minimum_required": minimum_comparison_records,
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
    parser.add_argument(
        "--minimum-comparison-records",
        type=int,
        default=None,
        help="Owner-approved minimum safe comparison sample count; omit to keep the gate incomplete.",
    )
    args = parser.parse_args()
    payload = run(args.comparison_log, args.minimum_comparison_records)
    _write_report(payload, args.output_dir)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if payload["automated_gate"] == "PASS":
        return 0
    return 2 if payload["automated_gate"] == "INCOMPLETE" else 1


if __name__ == "__main__":
    raise SystemExit(main())
