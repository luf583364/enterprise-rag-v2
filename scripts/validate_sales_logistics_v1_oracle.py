#!/usr/bin/env python3
"""Aggregate-only Oracle reconciliation for Sales & Logistics Analytics V1.

The script accepts no SQL, table, column, or date input. It executes only the
five frozen catalog templates and two independent, server-owned reconciliation
queries for the owner-approved periods. Both Oracle sessions are explicitly
read-only and are rolled back on exit.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import sys
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[1]
API_ROOT = REPO_ROOT / "apps" / "api"
for path in (REPO_ROOT, API_ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from app.core.app_config import get_app_config  # noqa: E402
from app.domain.db.catalog import (  # noqa: E402
    _LF_LOGISTICS_SQL_TEMPLATES,
    _LF_OUTBOUND_DATE_PARSE_EXPRESSION,
    _LF_SALES_SQL_TEMPLATES,
)
from scripts.audit_sales_logistics_readonly import (  # noqa: E402
    connect_readonly,
    init_oracle_client,
    resolve_slot,
)


PERIODS = (
    ("2024", date(2024, 1, 1), date(2025, 1, 1)),
    ("2025", date(2025, 1, 1), date(2026, 1, 1)),
    ("2025-06", date(2025, 6, 1), date(2025, 7, 1)),
)

SALES_RECONCILIATION_SQL = """
WITH header_variants AS (
    SELECT DISTINCT ORDER_NUM, ORDER_DATE, ORDER_TYPE, STATE_NAME,
           BUY_COMPANY_NAME, TOTAL_AMOUNT, REAL_TOTAL_PRICE
    FROM DISSUSER.LF_CESHI
), variant_counts AS (
    SELECT ORDER_NUM, COUNT(*) AS variant_count
    FROM header_variants
    WHERE ORDER_NUM IS NOT NULL
    GROUP BY ORDER_NUM
), consistent_orders AS (
    SELECT h.ORDER_NUM, h.ORDER_DATE, h.TOTAL_AMOUNT, h.REAL_TOTAL_PRICE,
           h.STATE_NAME
    FROM header_variants h
    JOIN variant_counts v ON v.ORDER_NUM = h.ORDER_NUM
    WHERE v.variant_count = 1
)
SELECT CAST(COUNT(*) AS NUMBER(38,0)) AS sales_order_count,
       CAST(SUM(TOTAL_AMOUNT) AS NUMBER(38,4)) AS sales_amount_total,
       CAST(SUM(REAL_TOTAL_PRICE) AS NUMBER(38,4)) AS sales_actual_payable_total
FROM consistent_orders
WHERE STATE_NAME IN ('已定流向', '已完结')
  AND ORDER_DATE >= :period_start
  AND ORDER_DATE < :period_end_exclusive
""".strip()

LOGISTICS_RECONCILIATION_SQL = f"""
WITH shipment_variants AS (
    SELECT DISTINCT EXPRESS_NUM, ORDER_NUM, TRANSPORT_TONNE, LEAVE_OUT_DATE,
           EXP_COMPANY, EXP_FREIGHT, STATE_NAME
    FROM EXPUSER.LF_CESHI
), variant_counts AS (
    SELECT EXPRESS_NUM, COUNT(*) AS variant_count
    FROM shipment_variants
    WHERE EXPRESS_NUM IS NOT NULL
    GROUP BY EXPRESS_NUM
), consistent_shipments AS (
    SELECT s.EXPRESS_NUM, s.TRANSPORT_TONNE, TRIM(s.LEAVE_OUT_DATE) AS outbound_text,
           s.STATE_NAME
    FROM shipment_variants s
    JOIN variant_counts v ON v.EXPRESS_NUM = s.EXPRESS_NUM
    WHERE v.variant_count = 1
), parsed_shipments AS (
    SELECT EXPRESS_NUM, TRANSPORT_TONNE,
           {_LF_OUTBOUND_DATE_PARSE_EXPRESSION} AS outbound_date,
           CASE STATE_NAME
               WHEN '运输中' THEN 6
               WHEN '已送达' THEN 7
               WHEN '已完结' THEN 8
           END AS state_code
    FROM consistent_shipments
)
SELECT CAST(COUNT(*) AS NUMBER(38,0)) AS shipment_count,
       CAST(SUM(TRANSPORT_TONNE) AS NUMBER(38,4)) AS delivery_quantity_total
FROM parsed_shipments
WHERE state_code IN (6, 7, 8)
  AND outbound_date IS NOT NULL
  AND outbound_date <> DATE '1900-01-01'
  AND outbound_date >= :period_start
  AND outbound_date < :period_end_exclusive
""".strip()


def _catalog_total(connection: Any, sql: str, start: date, end: date) -> Decimal:
    cursor = connection.cursor()
    try:
        cursor.execute(sql, period_start=start, period_end_exclusive=end)
        return sum((Decimal(str(row[1])) for row in cursor), Decimal("0"))
    finally:
        cursor.close()


def _manual_row(connection: Any, sql: str, start: date, end: date) -> tuple[Decimal, ...]:
    cursor = connection.cursor()
    try:
        cursor.execute(sql, period_start=start, period_end_exclusive=end)
        row = cursor.fetchone()
        if row is None:
            raise RuntimeError("reconciliation query returned no aggregate row")
        return tuple(Decimal(str(value or 0)) for value in row)
    finally:
        cursor.close()


def _exact(value: Decimal) -> str:
    return format(value, "f")


def _period_result(
    sales_connection: Any,
    logistics_connection: Any,
    start: date,
    end: date,
) -> dict[str, Any]:
    catalog = {
        "sales_order_count": _catalog_total(
            sales_connection,
            _LF_SALES_SQL_TEMPLATES["sales_order_count_by_month"],
            start,
            end,
        ),
        "sales_amount_total": _catalog_total(
            sales_connection,
            _LF_SALES_SQL_TEMPLATES["sales_amount_total_by_month"],
            start,
            end,
        ),
        "sales_actual_payable_total": _catalog_total(
            sales_connection,
            _LF_SALES_SQL_TEMPLATES["sales_actual_payable_by_month"],
            start,
            end,
        ),
        "shipment_count": _catalog_total(
            logistics_connection,
            _LF_LOGISTICS_SQL_TEMPLATES["shipment_count_by_outbound_month"],
            start,
            end,
        ),
        "delivery_quantity_total": _catalog_total(
            logistics_connection,
            _LF_LOGISTICS_SQL_TEMPLATES["delivery_quantity_total_by_outbound_month"],
            start,
            end,
        ),
    }
    sales_manual = _manual_row(sales_connection, SALES_RECONCILIATION_SQL, start, end)
    logistics_manual = _manual_row(
        logistics_connection,
        LOGISTICS_RECONCILIATION_SQL,
        start,
        end,
    )
    manual = dict(
        zip(
            catalog,
            (*sales_manual, *logistics_manual),
            strict=True,
        )
    )
    checks = {metric_id: catalog[metric_id] == manual[metric_id] for metric_id in catalog}
    return {
        "period_start": start.isoformat(),
        "period_end_exclusive": end.isoformat(),
        "metrics": {
            metric_id: {
                "catalog": _exact(catalog[metric_id]),
                "manual": _exact(manual[metric_id]),
                "match": checks[metric_id],
            }
            for metric_id in catalog
        },
        "all_match": all(checks.values()),
    }


def main() -> int:
    import oracledb

    oracledb.defaults.fetch_decimals = True
    config = get_app_config()
    sales_slot = resolve_slot(config, "sales_db")
    logistics_slot = resolve_slot(config, "express_db")
    init_oracle_client(oracledb, (sales_slot, logistics_slot))
    with connect_readonly(oracledb, sales_slot) as sales_connection:
        with connect_readonly(oracledb, logistics_slot) as logistics_connection:
            periods = {
                label: _period_result(sales_connection, logistics_connection, start, end)
                for label, start, end in PERIODS
            }
    result = {
        "validation": "sales-logistics-analytics-v1-oracle-reconciliation",
        "readonly": True,
        "catalog_query_ids": sorted((*_LF_SALES_SQL_TEMPLATES, *_LF_LOGISTICS_SQL_TEMPLATES)),
        "periods": periods,
        "all_match": all(item["all_match"] for item in periods.values()),
    }
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["all_match"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
