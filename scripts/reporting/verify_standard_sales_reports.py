#!/usr/bin/env python3
"""Read-only reconciliation for governed standard day/week/month report windows."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
import json
from pathlib import Path
import sys
from typing import Any
from zoneinfo import ZoneInfo


REPO_ROOT = Path(__file__).resolve().parents[2]
API_ROOT = REPO_ROOT / "apps" / "api"
for path in (REPO_ROOT, API_ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from app.application.data_services.lf_runtime_closure import (  # noqa: E402
    LF_LOGISTICS_BINDING_REF,
    LF_LOGISTICS_PROFILE_REF,
    LF_SALES_BINDING_REF,
    LF_SALES_PROFILE_REF,
    lf_runtime_versions_for_query,
)
from app.application.observability.release_service import list_releases  # noqa: E402
from app.core.app_config import get_app_config  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.domain.query_routing.hashing import canonical_sha256  # noqa: E402
from app.domain.reporting.report_period_policy import resolve_report_period  # noqa: E402
from app.domain.db.catalog import (  # noqa: E402
    _LF_LOGISTICS_SQL_TEMPLATES,
    _LF_SALES_SQL_TEMPLATES,
)
from scripts.audit_sales_logistics_readonly import (  # noqa: E402
    connect_readonly,
    init_oracle_client,
    resolve_slot,
)
from scripts.validate_sales_logistics_v1_oracle import (  # noqa: E402
    LOGISTICS_RECONCILIATION_SQL,
    SALES_RECONCILIATION_SQL,
    _catalog_total,
    _manual_row,
)

DEFAULT_AS_OF = datetime(2025, 12, 1, 8, 0, tzinfo=ZoneInfo("Asia/Shanghai"))


@dataclass(frozen=True, slots=True)
class _FamilyConfig:
    source_id: str
    db_slot: str
    query_ids: tuple[str, ...]
    metric_ids: tuple[str, ...]
    sql_templates: dict[str, str]
    reconciliation_sql: str
    profile_ref: Any
    binding_ref: Any
    schema_version: str


_FAMILIES = {
    "sales": _FamilyConfig(
        source_id="sales_lf_2024_2025",
        db_slot="sales_db",
        query_ids=(
            "sales_order_count_by_month",
            "sales_amount_total_by_month",
            "sales_actual_payable_by_month",
        ),
        metric_ids=(
            "sales_order_count",
            "sales_amount_total",
            "sales_actual_payable_total",
        ),
        sql_templates=_LF_SALES_SQL_TEMPLATES,
        reconciliation_sql=SALES_RECONCILIATION_SQL,
        profile_ref=LF_SALES_PROFILE_REF,
        binding_ref=LF_SALES_BINDING_REF,
        schema_version="standard-sales-report-reconciliation.v1",
    ),
    "logistics": _FamilyConfig(
        source_id="logistics_lf_2024_2025",
        db_slot="express_db",
        query_ids=(
            "shipment_count_by_outbound_month",
            "delivery_quantity_total_by_outbound_month",
        ),
        metric_ids=("shipment_count", "delivery_quantity_total"),
        sql_templates=_LF_LOGISTICS_SQL_TEMPLATES,
        reconciliation_sql=LOGISTICS_RECONCILIATION_SQL,
        profile_ref=LF_LOGISTICS_PROFILE_REF,
        binding_ref=LF_LOGISTICS_BINDING_REF,
        schema_version="standard-logistics-report-reconciliation.v1",
    ),
}


def _exact(value: Decimal) -> str:
    return format(value, "f")


def _reconcile_window(
    connection: Any,
    *,
    family: _FamilyConfig,
    start: datetime,
    end: datetime,
) -> dict[str, Any]:
    catalog_values = tuple(
        _catalog_total(connection, family.sql_templates[query_id], start, end)
        for query_id in family.query_ids
    )
    manual_values = _manual_row(connection, family.reconciliation_sql, start, end)
    metrics = {
        metric_id: {
            "catalog": _exact(catalog),
            "approved_source_query": _exact(manual),
            "match": catalog == manual,
        }
        for metric_id, catalog, manual in zip(
            family.metric_ids,
            catalog_values,
            manual_values,
            strict=True,
        )
    }
    return {
        "start_at": start.isoformat(),
        "end_at_exclusive": end.isoformat(),
        "metrics": metrics,
        "all_match": all(item["match"] for item in metrics.values()),
    }


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--family",
        choices=tuple(_FAMILIES),
        default="sales",
        help="Governed report family to reconcile (default: sales).",
    )
    parser.add_argument(
        "--period",
        action="append",
        choices=("day", "week", "month"),
        dest="periods",
        help="Period granularity; repeat to verify more than one.",
    )
    parser.add_argument(
        "--as-of",
        default=DEFAULT_AS_OF.isoformat(),
        help="Timezone-aware instant used to choose previous completed periods.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Optional UTF-8 JSON file for a reproducible downstream acceptance run.",
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    as_of = datetime.fromisoformat(args.as_of)
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise SystemExit("--as-of must include an explicit timezone offset")
    periods = tuple(dict.fromkeys(args.periods or ("day", "week", "month")))
    family = _FAMILIES[args.family]

    import oracledb

    oracledb.defaults.fetch_decimals = True
    settings = Settings()
    app_config = get_app_config()
    db_slot = resolve_slot(app_config, family.db_slot)
    init_oracle_client(oracledb, (db_slot,))
    profile_version, source_binding_version = lf_runtime_versions_for_query(
        family.query_ids[0]
    )
    results: dict[str, Any] = {}
    with connect_readonly(oracledb, db_slot) as connection:
        for granularity in periods:
            policy = resolve_report_period(
                granularity=granularity,
                period_mode="completed",
                as_of=as_of,
                timezone="Asia/Shanghai",
            )
            primary = _reconcile_window(
                connection,
                family=family,
                start=policy.primary_window.start_at,
                end=policy.primary_window.end_at_exclusive,
            )
            comparison = _reconcile_window(
                connection,
                family=family,
                start=policy.comparison_window.start_at,
                end=policy.comparison_window.end_at_exclusive,
            )
            results[granularity] = {
                "period_mode": "completed",
                "primary": primary,
                "comparison": comparison,
                "all_match": primary["all_match"] and comparison["all_match"],
            }

    active_release = next(
        (item for item in list_releases(settings.release_manifest_dir) if item.active),
        None,
    )
    release_id = (
        active_release.release_id if active_release is not None else "unreleased"
    )
    result = {
        "schema_version": family.schema_version,
        "readonly": True,
        "family": args.family,
        "as_of": as_of.isoformat(),
        "source_id": family.source_id,
        "data_profile_version": profile_version,
        "data_profile_ref": family.profile_ref.model_dump(mode="json"),
        "source_binding_version": source_binding_version,
        "source_binding_ref": family.binding_ref.model_dump(mode="json"),
        "release_id": release_id,
        "release_ref": {
            "release_id": release_id,
            "manifest_hash": (
                active_release.manifest_hash if active_release is not None else None
            ),
        },
        "query_ids": family.query_ids,
        "periods": results,
        "all_match": all(item["all_match"] for item in results.values()),
    }
    result["record_hash"] = canonical_sha256(result)
    rendered = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0 if result["all_match"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
