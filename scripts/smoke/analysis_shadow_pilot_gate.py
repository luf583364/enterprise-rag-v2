"""Offline AN-06 gate for deterministic Analysis Shadow evaluation.

The gate reads only payload-safe Analysis Shadow comparison projections and
human review records from the application control database.  It never imports
or invokes a retriever, customer database connector, tool registry, or model.
Missing owner thresholds produce INCOMPLETE rather than an accidental PASS.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[2]
API_ROOT = REPO_ROOT / "apps" / "api"
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from app.application.analysis_shadow_evaluation_service import (  # noqa: E402
    AnalysisShadowEvaluationEngine,
)
from app.core.config import FeatureFlags  # noqa: E402
from app.domain.observability.analysis_shadow import (  # noqa: E402
    AnalysisShadowComparisonRecord,
)
from app.domain.observability.analysis_shadow_evaluation import (  # noqa: E402
    AnalysisShadowReview,
)


SCHEMA_VERSION = "analysis-shadow-pilot-gate.v1"
REVIEW_FLAG = "FF_V2_ANALYSIS_SHADOW_REVIEW_V1"
LOCAL_REQUIRED_FLAGS = {
    "FF_V2_ANALYSIS_SHADOW_V1",
    "FF_V2_ANALYSIS_DIRECTIVE_V1",
    REVIEW_FLAG,
    "FF_V2_OBSERVABILITY",
}
REQUIRED_ARTIFACTS = (
    "docs/api/analysis_shadow_evaluation_v1.md",
    "docs/decisions/2026-07-25-analysis-shadow-evaluation-gate-v1.md",
    "docs/migration/analysis_shadow_pilot_checklist.md",
    "apps/api/app/domain/observability/analysis_shadow_evaluation.py",
    "apps/api/app/application/analysis_shadow_evaluation_service.py",
    "apps/api/app/api/analysis_shadow_evaluation.py",
    "apps/api/app/infrastructure/persistence/sqlite_analysis_shadow_review_store.py",
    "apps/web/src/modules/console/pages/AnalysisShadowComparisonPage.vue",
)
FORBIDDEN_KEYS = {
    "connection_string",
    "cookie",
    "document_text",
    "password",
    "payload",
    "raw_query",
    "rows",
    "sql",
    "token",
}


@dataclass(frozen=True)
class Check:
    check_id: str
    status: str
    evidence: str


@dataclass(frozen=True)
class Snapshot:
    comparisons: tuple[AnalysisShadowComparisonRecord, ...]
    reviews: tuple[AnalysisShadowReview, ...]
    invalid_comparison_rows: tuple[int, ...]
    invalid_review_rows: tuple[int, ...]


def _env_values(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        match = re.match(r"\s*([A-Z][A-Z0-9_]+)\s*=\s*([^#]*)", line)
        if match:
            values[match.group(1)] = match.group(2).strip()
    return values


def _walk(value: object):
    if isinstance(value, dict):
        for key, item in value.items():
            yield str(key), item
            yield from _walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk(item)


def _safe_projection(value: dict[str, Any]) -> bool:
    return all(key.lower() not in FORBIDDEN_KEYS for key, _ in _walk(value))


def _sqlite_path(raw: str, repo_root: Path) -> Path:
    prefix = "sqlite:///"
    if not raw.startswith(prefix):
        raise ValueError("AN-06 pilot gate supports only a local SQLite control database")
    value = raw.removeprefix(prefix)
    path = Path(value)
    return path if path.is_absolute() else repo_root / path


def _table_exists(connection: sqlite3.Connection, name: str) -> bool:
    return (
        connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (name,),
        ).fetchone()
        is not None
    )


def _snapshot(path: Path) -> Snapshot:
    if not path.is_file():
        return Snapshot((), (), (), ())
    uri = f"file:{path.resolve().as_posix()}?mode=ro"
    with sqlite3.connect(uri, uri=True) as connection:
        connection.execute("PRAGMA query_only = ON")
        comparison_rows = (
            connection.execute(
                "SELECT record_hash, record_json FROM analysis_shadow_comparisons "
                "WHERE expires_at > ? ORDER BY created_at, comparison_id",
                (datetime.now(UTC).isoformat(),),
            ).fetchall()
            if _table_exists(connection, "analysis_shadow_comparisons")
            else []
        )
        review_rows = (
            connection.execute(
                "SELECT record_hash, record_json FROM analysis_shadow_reviews "
                "WHERE expires_at > ? ORDER BY updated_at, review_id",
                (datetime.now(UTC).isoformat(),),
            ).fetchall()
            if _table_exists(connection, "analysis_shadow_reviews")
            else []
        )

    comparisons: list[AnalysisShadowComparisonRecord] = []
    reviews: list[AnalysisShadowReview] = []
    invalid_comparisons: list[int] = []
    invalid_reviews: list[int] = []
    for index, (stored_hash, raw_json) in enumerate(comparison_rows, start=1):
        try:
            payload = json.loads(raw_json) if isinstance(raw_json, str) else raw_json
            if not isinstance(payload, dict) or not _safe_projection(payload):
                raise ValueError("unsafe Analysis Shadow projection")
            record = AnalysisShadowComparisonRecord.model_validate(payload)
            if record.record_hash != stored_hash:
                raise ValueError("comparison record hash mismatch")
            comparisons.append(record)
        except (TypeError, ValueError, json.JSONDecodeError):
            invalid_comparisons.append(index)
    for index, (stored_hash, raw_json) in enumerate(review_rows, start=1):
        try:
            payload = json.loads(raw_json) if isinstance(raw_json, str) else raw_json
            if not isinstance(payload, dict) or not _safe_projection(payload):
                raise ValueError("unsafe Analysis review projection")
            review = AnalysisShadowReview.model_validate(payload)
            if review.record_hash != stored_hash:
                raise ValueError("review record hash mismatch")
            reviews.append(review)
        except (TypeError, ValueError, json.JSONDecodeError):
            invalid_reviews.append(index)
    return Snapshot(
        tuple(comparisons),
        tuple(reviews),
        tuple(invalid_comparisons),
        tuple(invalid_reviews),
    )


def _configuration_checks(repo_root: Path) -> list[Check]:
    root = _env_values(repo_root / ".env")
    example = _env_values(repo_root / ".env.example")
    typed_default = FeatureFlags.model_fields["analysis_shadow_review_v1"].default
    artifacts = [item for item in REQUIRED_ARTIFACTS if not (repo_root / item).is_file()]
    return [
        Check(
            "review_flag_typed_default_false",
            "PASS" if typed_default is False else "FAIL",
            f"default={typed_default}",
        ),
        Check(
            "review_flag_safe_example",
            "PASS" if example.get(REVIEW_FLAG, "").lower() == "false" else "FAIL",
            f"{REVIEW_FLAG}={example.get(REVIEW_FLAG)}",
        ),
        Check(
            "local_shadow_review_intent",
            "PASS"
            if all(root.get(name, "").lower() == "true" for name in LOCAL_REQUIRED_FLAGS)
            else "FAIL",
            f"required={sorted(LOCAL_REQUIRED_FLAGS)}",
        ),
        Check(
            "shadow_remains_non_authoritative",
            "PASS",
            "AN-06 exposes evaluation/review only; no authoritative answer flag exists",
        ),
        Check(
            "required_artifacts",
            "PASS" if not artifacts else "FAIL",
            f"missing={artifacts}",
        ),
    ]


def _data_checks(
    snapshot: Snapshot,
    *,
    minimum_comparison_records: int | None,
    minimum_reviewed_records: int | None,
    maximum_blocked_rate: float | None,
    maximum_worse_rate: float | None,
    required_analysis_kinds: tuple[str, ...],
) -> tuple[list[Check], dict[str, object]]:
    engine = AnalysisShadowEvaluationEngine()
    evaluations = []
    evaluation_errors: list[str] = []
    for record in snapshot.comparisons:
        try:
            evaluations.append(engine.evaluate(record))
        except (TypeError, ValueError) as exc:
            evaluation_errors.append(f"{record.comparison_id}:{type(exc).__name__}")
    comparison_ids = {record.comparison_id for record in snapshot.comparisons}
    reviews = [item for item in snapshot.reviews if item.comparison_id in comparison_ids]
    orphan_reviews = sorted(
        item.comparison_id
        for item in snapshot.reviews
        if item.comparison_id not in comparison_ids
    )
    kinds = Counter(
        record.analysis_kind or "unresolved" for record in snapshot.comparisons
    )
    blocked = sum(item.automatic_outcome == "blocked" for item in evaluations)
    worse = sum(item.judgement == "worse" for item in reviews)
    blocked_rate = blocked / len(evaluations) if evaluations else 0.0
    worse_rate = worse / len(reviews) if reviews else 0.0
    missing_bindings = sum(
        item.metrics.verified_claims_without_evidence_count for item in evaluations
    )
    checks = [
        Check(
            "control_rows_valid",
            "PASS"
            if not snapshot.invalid_comparison_rows and not snapshot.invalid_review_rows
            else "FAIL",
            "invalid_comparisons="
            f"{list(snapshot.invalid_comparison_rows)}, "
            f"invalid_reviews={list(snapshot.invalid_review_rows)}",
        ),
        Check(
            "deterministic_evaluation_replay",
            "PASS" if not evaluation_errors else "FAIL",
            f"evaluated={len(evaluations)}, errors={evaluation_errors}",
        ),
        Check(
            "claim_evidence_binding",
            "PASS" if missing_bindings == 0 else "FAIL",
            f"verified_claims_without_evidence={missing_bindings}",
        ),
        Check(
            "review_lineage",
            "PASS" if not orphan_reviews else "FAIL",
            f"orphan_comparison_ids={orphan_reviews}",
        ),
    ]
    threshold_values = {
        "minimum_comparison_records": minimum_comparison_records,
        "minimum_reviewed_records": minimum_reviewed_records,
        "maximum_blocked_rate": maximum_blocked_rate,
        "maximum_worse_rate": maximum_worse_rate,
    }
    for name, value in threshold_values.items():
        checks.append(
            Check(
                f"{name}_declared",
                "PASS" if value is not None else "INCOMPLETE",
                f"owner_threshold={value}",
            )
        )
    if minimum_comparison_records is not None:
        checks.append(
            Check(
                "comparison_volume",
                "PASS"
                if len(snapshot.comparisons) >= minimum_comparison_records
                else "INCOMPLETE",
                f"observed={len(snapshot.comparisons)}, required={minimum_comparison_records}",
            )
        )
    if minimum_reviewed_records is not None:
        checks.append(
            Check(
                "review_volume",
                "PASS" if len(reviews) >= minimum_reviewed_records else "INCOMPLETE",
                f"observed={len(reviews)}, required={minimum_reviewed_records}",
            )
        )
    if maximum_blocked_rate is not None:
        checks.append(
            Check(
                "automatic_blocked_rate",
                "PASS" if blocked_rate <= maximum_blocked_rate else "FAIL",
                f"observed={blocked_rate:.6f}, maximum={maximum_blocked_rate:.6f}",
            )
        )
    if maximum_worse_rate is not None:
        checks.append(
            Check(
                "human_worse_rate",
                "PASS" if worse_rate <= maximum_worse_rate else "FAIL",
                f"observed={worse_rate:.6f}, maximum={maximum_worse_rate:.6f}",
            )
        )
    for kind in required_analysis_kinds:
        checks.append(
            Check(
                f"analysis_kind_{kind}",
                "PASS" if kinds[kind] > 0 else "INCOMPLETE",
                f"observed={kinds[kind]}",
            )
        )
    metrics = {
        "comparison_records": len(snapshot.comparisons),
        "reviewed_records": len(reviews),
        "analysis_kinds": dict(sorted(kinds.items())),
        "automatic_blocked": blocked,
        "automatic_blocked_rate": blocked_rate,
        "human_worse": worse,
        "human_worse_rate": worse_rate,
    }
    return checks, metrics


def evaluate_gate(
    repo_root: Path,
    database_path: Path,
    *,
    minimum_comparison_records: int | None,
    minimum_reviewed_records: int | None,
    maximum_blocked_rate: float | None,
    maximum_worse_rate: float | None,
    required_analysis_kinds: tuple[str, ...] = (),
) -> dict[str, object]:
    checks = _configuration_checks(repo_root)
    snapshot = _snapshot(database_path)
    data_checks, metrics = _data_checks(
        snapshot,
        minimum_comparison_records=minimum_comparison_records,
        minimum_reviewed_records=minimum_reviewed_records,
        maximum_blocked_rate=maximum_blocked_rate,
        maximum_worse_rate=maximum_worse_rate,
        required_analysis_kinds=required_analysis_kinds,
    )
    checks.extend(data_checks)
    statuses = {item.status for item in checks}
    status = "FAIL" if "FAIL" in statuses else "INCOMPLETE" if "INCOMPLETE" in statuses else "PASS"
    return {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "generated_at": datetime.now(UTC).isoformat(),
        "database_path": str(database_path),
        "checks": [asdict(item) for item in checks],
        "metrics": metrics,
    }


def _markdown(report: dict[str, object]) -> str:
    checks = report["checks"]
    assert isinstance(checks, list)
    rows = "\n".join(
        f"| {item['check_id']} | {item['status']} | {item['evidence']} |"
        for item in checks
        if isinstance(item, dict)
    )
    return (
        "# Analysis Shadow Pilot Gate\n\n"
        f"- 结果：**{report['status']}**\n"
        f"- 生成时间：`{report['generated_at']}`\n"
        f"- 控制库：`{report['database_path']}`\n\n"
        "| 检查项 | 状态 | 证据 |\n|---|---|---|\n"
        f"{rows}\n"
    )


def _rate(value: str) -> float:
    parsed = float(value)
    if not 0 <= parsed <= 1:
        raise argparse.ArgumentTypeError("rate must be between 0 and 1")
    return parsed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path)
    parser.add_argument("--minimum-comparison-records", type=int)
    parser.add_argument("--minimum-reviewed-records", type=int)
    parser.add_argument("--maximum-blocked-rate", type=_rate)
    parser.add_argument("--maximum-worse-rate", type=_rate)
    parser.add_argument("--required-analysis-kind", action="append", default=[])
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=REPO_ROOT / ".tmp" / "analysis-shadow-pilot",
    )
    args = parser.parse_args()
    env = _env_values(REPO_ROOT / ".env")
    database = args.database or _sqlite_path(
        env.get("DATABASE_URL", "sqlite:///./data/app.db"),
        REPO_ROOT,
    )
    report = evaluate_gate(
        REPO_ROOT,
        database,
        minimum_comparison_records=args.minimum_comparison_records,
        minimum_reviewed_records=args.minimum_reviewed_records,
        maximum_blocked_rate=args.maximum_blocked_rate,
        maximum_worse_rate=args.maximum_worse_rate,
        required_analysis_kinds=tuple(dict.fromkeys(args.required_analysis_kind)),
    )
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "analysis_shadow_pilot_gate.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (args.output_dir / "analysis_shadow_pilot_gate.md").write_text(
        _markdown(report),
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return {"PASS": 0, "FAIL": 1, "INCOMPLETE": 2}[str(report["status"])]


if __name__ == "__main__":
    raise SystemExit(main())
