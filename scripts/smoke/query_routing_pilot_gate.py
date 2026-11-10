"""Offline Query Routing configuration and contract gate.

The retired RoutePlan Shadow/Comparison sidecar is intentionally absent.  This
gate reads only committed contracts and feature-flag names/booleans; it never
reads credentials, customer queries, replay payloads, databases, or model logs.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from dataclasses import asdict, dataclass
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
    "FF_V2_ROUTE_PLAN_V1",
    "FF_V2_QUERY_UNDERSTANDING_BRAIN_V1",
}
ENUM_FLAGS = {
    "FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE": {
        "allowed": {"legacy", "shadow", "enforce"},
        "safe_example": "legacy",
    }
}
FROZEN_EVAL_PATH = "tests/evaluation/route_plan_frozen_eval_v1.jsonl"
FROZEN_EVAL_SHA256 = "e2578d8388900728183de5442dee51d88c29921bccc63923b0476cca3eee28a9"
REQUIRED_ARTIFACTS = (
    "docs/api/query_envelope_v1.md",
    "docs/api/route_plan_v1.md",
    "apps/api/app/application/query_routing/route_plan_service.py",
    "apps/api/app/application/conversation/legacy_execution_intent_adapter.py",
    "apps/api/alembic/versions/20260721_0016_pending_route_state.py",
    FROZEN_EVAL_PATH,
    "tests/evaluation/query_understanding_cases_v1.jsonl",
)


@dataclass(frozen=True)
class Check:
    check_id: str
    status: str
    evidence: str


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


def _yaml_flag_values(path: Path) -> dict[str, object]:
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    flags = payload.get("feature_flags", {})
    if not isinstance(flags, dict):
        return {}
    return {f"FF_V2_{str(name).upper()}": value for name, value in flags.items()}


def _configuration_checks() -> list[Check]:
    expected = {f"FF_V2_{name.upper()}" for name in FeatureFlags.model_fields}
    boolean_flags = expected - set(ENUM_FLAGS)
    env_paths = (REPO_ROOT / ".env", REPO_ROOT / ".env.example")
    yaml_paths = (
        API_ROOT / "config" / "application.local.yaml",
        API_ROOT / "config" / "application.example.yaml",
    )
    root_names, root_values, root_duplicates = _env_entries(env_paths[0])
    example_names, example_values, example_duplicates = _env_entries(env_paths[1])
    local_yaml = _yaml_flag_values(yaml_paths[0])
    example_yaml = _yaml_flag_values(yaml_paths[1])
    surfaces = {
        "root_env": root_names,
        "env_example": example_names,
        "yaml_local": set(local_yaml),
        "yaml_example": set(example_yaml),
    }
    checks = [
        Check(
            f"config_sync_{name}",
            "PASS" if names == expected else "FAIL",
            f"expected={len(expected)}, observed={len(names)}",
        )
        for name, names in surfaces.items()
    ]
    checks.extend(
        (
            Check(
                "config_env_duplicates",
                "PASS" if not root_duplicates and not example_duplicates else "FAIL",
                "feature flag names must be unique",
            ),
            Check(
                "query_routing_defaults_false",
                "PASS"
                if all(
                    FeatureFlags.model_fields[
                        name.removeprefix("FF_V2_").lower()
                    ].default
                    is False
                    for name in QR_FLAGS
                )
                else "FAIL",
                "typed Query Routing flags default false",
            ),
            Check(
                "query_routing_local_true",
                "PASS"
                if all(root_values.get(name) == "true" for name in QR_FLAGS)
                and all(local_yaml.get(name) is True for name in QR_FLAGS)
                else "FAIL",
                "isolated local Query Routing flags are true; values not printed",
            ),
            Check(
                "example_defaults_false",
                "PASS"
                if all(example_values.get(name) == "false" for name in boolean_flags)
                and all(example_yaml.get(name) is False for name in boolean_flags)
                and all(
                    example_values.get(name) == spec["safe_example"]
                    and example_yaml.get(name) == spec["safe_example"]
                    for name, spec in ENUM_FLAGS.items()
                )
                else "FAIL",
                "example switches use safe typed defaults",
            ),
            Check(
                "strict_typed_values",
                "PASS"
                if all(root_values.get(name) in {"true", "false"} for name in boolean_flags)
                and all(example_values.get(name) in {"true", "false"} for name in boolean_flags)
                and all(type(local_yaml.get(name)) is bool for name in boolean_flags)
                and all(type(example_yaml.get(name)) is bool for name in boolean_flags)
                and all(
                    root_values.get(name) in spec["allowed"]
                    and example_values.get(name) in spec["allowed"]
                    and local_yaml.get(name) in spec["allowed"]
                    and example_yaml.get(name) in spec["allowed"]
                    for name, spec in ENUM_FLAGS.items()
                )
                else "FAIL",
                "all mirrored feature flag values satisfy their typed domains",
            ),
        )
    )
    return checks


def _canonical_file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _artifact_checks() -> list[Check]:
    missing = [item for item in REQUIRED_ARTIFACTS if not (REPO_ROOT / item).is_file()]
    frozen_path = REPO_ROOT / FROZEN_EVAL_PATH
    actual_hash = _canonical_file_sha256(frozen_path) if frozen_path.is_file() else ""
    return [
        Check(
            "required_artifacts",
            "PASS" if not missing else "FAIL",
            f"present={len(REQUIRED_ARTIFACTS) - len(missing)}/{len(REQUIRED_ARTIFACTS)}",
        ),
        Check(
            "route_plan_frozen_hash",
            "PASS" if actual_hash == FROZEN_EVAL_SHA256 else "FAIL",
            "frozen RoutePlan catalogue hash is owner-reviewed",
        ),
        Check(
            "retired_sidecars_absent",
            "PASS"
            if not any(
                (REPO_ROOT / item).exists()
                for item in (
                    "apps/api/app/domain/query_routing/comparison.py",
                    "apps/api/app/application/route_plan_shadow_service.py",
                )
            )
            else "FAIL",
            "RoutePlan Shadow/Comparison sidecars remain retired",
        ),
    ]


def run() -> dict[str, object]:
    checks = _configuration_checks() + _artifact_checks()
    return {
        "automated_gate": "PASS" if all(item.status == "PASS" for item in checks) else "FAIL",
        "owner_gate": "PENDING",
        "customer_database_accessed": False,
        "comparison_or_shadow_read": False,
        "checks": [asdict(item) for item in checks],
    }


def main() -> int:
    payload = run()
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if payload["automated_gate"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
