"""Publish the fixed LF 2024-2025 acceptance artifacts from aggregate-only Oracle reads.

The command accepts only an artifact root.  Physical sources, fields, SQL,
status labels, date parsing, expected source anchors, and policy semantics are
server-owned constants.  It has no mutation mode and never returns order or
shipment identifiers.
"""

from __future__ import annotations

import argparse
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
import json
from pathlib import Path
import sys
from typing import Any
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parents[1]
API_ROOT = REPO_ROOT / "apps" / "api"
for path in (REPO_ROOT, API_ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from app.application.data_services.analytics_data_profile_registry import (  # noqa: E402
    FileSystemAnalyticsDataProfileRegistry,
)
from app.application.data_services.analytics_data_quality_gate_registry import (  # noqa: E402
    FileSystemAnalyticsDataQualityGateRegistry,
)
from app.application.data_services.analytics_source_binding_registry import (  # noqa: E402
    FileSystemAnalyticsSourceBindingRegistry,
)
from app.application.data_services.lf_acceptance_publication import (  # noqa: E402
    LfLogisticsAggregateObservation,
    LfSalesAggregateObservation,
    build_lf_logistics_data_profile,
    build_lf_sales_data_profile,
)
from app.core.app_config import get_app_config  # noqa: E402
from app.domain.analytics.data_quality import (  # noqa: E402
    SalesLogisticsDataQualityPolicyV1,
    SentinelDateRuleV1,
    build_lf_logistics_shipment_profile_quality_gate,
    build_lf_sales_order_profile_quality_gate,
)
from app.domain.analytics.source_binding import (  # noqa: E402
    LF_LOGISTICS_SHIPMENT_SOURCE_BINDING_TEMPLATE_V2,
    LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2,
)
from app.domain.db.catalog import (  # noqa: E402
    LF_ACCEPTANCE_QUERY_IDS,
    LF_LOGISTICS_SOURCE_ID,
    LF_SALES_SOURCE_ID,
    build_lf_acceptance_analytics_catalog,
)
from app.domain.query_routing.hashing import canonical_sha256  # noqa: E402
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant  # noqa: E402
from scripts.audit_sales_logistics_readonly import (  # noqa: E402
    TableShape,
    connect_readonly,
    fetch_table_shapes,
    init_oracle_client,
    resolve_slot,
)

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

_SOURCE_TZ = ZoneInfo("Asia/Shanghai")
_EXPECTED_SALES_ROWS = 52_436
_EXPECTED_LOGISTICS_ROWS = 140_161
_EXPECTED_SALES_MIN = datetime(2024, 1, 2, 10, 18, 48, tzinfo=_SOURCE_TZ)
_EXPECTED_SALES_MAX = datetime(2025, 12, 31, 16, 42, 29, tzinfo=_SOURCE_TZ)
_EXPECTED_LOGISTICS_MIN_DATE = datetime(2024, 1, 1, tzinfo=_SOURCE_TZ).date()
_EXPECTED_LOGISTICS_MAX_DATE = datetime(2025, 12, 31, tzinfo=_SOURCE_TZ).date()
_PROBE_PERIOD_START = date(2024, 1, 1)
_PROBE_PERIOD_END_EXCLUSIVE = date(2026, 1, 1)

_SALES_OBSERVATION_SQL = r"""
WITH source_rows AS (
    SELECT ORDER_NUM, ORDER_DATE, ORDER_TYPE, STATE_NAME, BUY_COMPANY_NAME,
           TOTAL_AMOUNT, REAL_TOTAL_PRICE
    FROM DISSUSER.LF_CESHI
), header_variants AS (
    SELECT DISTINCT ORDER_NUM, ORDER_DATE, ORDER_TYPE, STATE_NAME, BUY_COMPANY_NAME,
                    TOTAL_AMOUNT, REAL_TOTAL_PRICE
    FROM source_rows
    WHERE ORDER_NUM IS NOT NULL
), group_quality AS (
    SELECT ORDER_NUM, COUNT(*) AS variant_count
    FROM header_variants
    GROUP BY ORDER_NUM
), logical_orders AS (
    SELECT DISTINCT v.ORDER_NUM, v.ORDER_DATE, v.ORDER_TYPE, v.STATE_NAME,
                    v.BUY_COMPANY_NAME, v.TOTAL_AMOUNT, v.REAL_TOTAL_PRICE
    FROM header_variants v
    JOIN group_quality q ON q.ORDER_NUM = v.ORDER_NUM
    WHERE q.variant_count = 1
), raw_stats AS (
    SELECT COUNT(*) AS row_count,
           COUNT(DISTINCT ORDER_NUM) AS distinct_order_count,
           SUM(CASE WHEN ORDER_NUM IS NULL THEN 1 ELSE 0 END) AS null_order_num_count
    FROM source_rows
), group_stats AS (
    SELECT COUNT(*) AS logical_candidate_count,
           SUM(CASE WHEN variant_count > 1 THEN 1 ELSE 0 END) AS conflict_group_count,
           SUM(CASE WHEN variant_count = 1 THEN 1 ELSE 0 END) AS eligible_group_count
    FROM group_quality
), logical_stats AS (
    SELECT COUNT(ORDER_DATE) AS non_null_order_date_count,
           MIN(ORDER_DATE) AS min_order_date,
           MAX(ORDER_DATE) AS max_order_date,
           SUM(CASE WHEN STATE_NAME IN ('已定流向', '已完结') THEN 1 ELSE 0 END)
               AS formal_status_order_count,
           SUM(CASE WHEN STATE_NAME NOT IN ('已定流向', '已完结')
                         OR STATE_NAME IS NULL THEN 1 ELSE 0 END)
               AS excluded_status_order_count,
           SUM(CASE WHEN TOTAL_AMOUNT IS NULL THEN 1 ELSE 0 END)
               AS null_total_amount_count,
           SUM(CASE WHEN REAL_TOTAL_PRICE IS NULL THEN 1 ELSE 0 END)
               AS null_actual_payable_count,
           SUM(CASE WHEN TOTAL_AMOUNT < 0 THEN 1 ELSE 0 END)
               AS negative_total_amount_count,
           SUM(CASE WHEN REAL_TOTAL_PRICE < 0 THEN 1 ELSE 0 END)
               AS negative_actual_payable_count
    FROM logical_orders
)
SELECT r.row_count, r.distinct_order_count, r.null_order_num_count,
       r.row_count - r.null_order_num_count - r.distinct_order_count
           AS joined_duplicate_row_count,
       g.conflict_group_count, g.eligible_group_count,
       l.non_null_order_date_count, l.min_order_date, l.max_order_date,
       l.formal_status_order_count, l.excluded_status_order_count,
       l.null_total_amount_count, l.null_actual_payable_count,
       l.negative_total_amount_count, l.negative_actual_payable_count
FROM raw_stats r CROSS JOIN group_stats g CROSS JOIN logical_stats l
""".strip()

_LOGISTICS_OBSERVATION_SQL = r"""
WITH source_rows AS (
    SELECT EXPRESS_NUM, ORDER_NUM, TRANSPORT_TONNE, LEAVE_OUT_DATE,
           DELIVERY_TIME, OUT_TIME, EXP_COMPANY, EXP_FREIGHT, STATE_NAME
    FROM EXPUSER.LF_CESHI
), shipment_variants AS (
    SELECT DISTINCT EXPRESS_NUM, ORDER_NUM, TRANSPORT_TONNE, LEAVE_OUT_DATE,
                    EXP_COMPANY, EXP_FREIGHT, STATE_NAME
    FROM source_rows
    WHERE EXPRESS_NUM IS NOT NULL
), group_quality AS (
    SELECT EXPRESS_NUM,
           COUNT(DISTINCT ORDER_NUM)
               + CASE WHEN COUNT(ORDER_NUM) < COUNT(*) THEN 1 ELSE 0 END AS v_order_num,
           COUNT(DISTINCT TRANSPORT_TONNE)
               + CASE WHEN COUNT(TRANSPORT_TONNE) < COUNT(*) THEN 1 ELSE 0 END AS v_tonne,
           COUNT(DISTINCT LEAVE_OUT_DATE)
               + CASE WHEN COUNT(LEAVE_OUT_DATE) < COUNT(*) THEN 1 ELSE 0 END AS v_leave,
           COUNT(DISTINCT EXP_COMPANY)
               + CASE WHEN COUNT(EXP_COMPANY) < COUNT(*) THEN 1 ELSE 0 END AS v_company,
           COUNT(DISTINCT EXP_FREIGHT)
               + CASE WHEN COUNT(EXP_FREIGHT) < COUNT(*) THEN 1 ELSE 0 END AS v_freight,
           COUNT(DISTINCT STATE_NAME)
               + CASE WHEN COUNT(STATE_NAME) < COUNT(*) THEN 1 ELSE 0 END AS v_state
    FROM source_rows
    WHERE EXPRESS_NUM IS NOT NULL
    GROUP BY EXPRESS_NUM
), classified_groups AS (
    SELECT EXPRESS_NUM,
           CASE WHEN v_order_num > 1 OR v_tonne > 1 OR v_leave > 1
                     OR v_company > 1 OR v_freight > 1 OR v_state > 1
                THEN 1 ELSE 0 END AS conflict_flag
    FROM group_quality
), logical_shipments AS (
    SELECT DISTINCT v.EXPRESS_NUM, v.ORDER_NUM, v.TRANSPORT_TONNE,
                    v.LEAVE_OUT_DATE, v.EXP_COMPANY, v.EXP_FREIGHT, v.STATE_NAME
    FROM shipment_variants v
    JOIN classified_groups q ON q.EXPRESS_NUM = v.EXPRESS_NUM
    WHERE q.conflict_flag = 0
), normalized_dates AS (
    SELECT s.*,
           CASE
               WHEN REGEXP_LIKE(TRIM(LEAVE_OUT_DATE),
                    '^[[:digit:]]{4}-[[:digit:]]{2}-[[:digit:]]{2}$')
                   THEN TRIM(LEAVE_OUT_DATE) || ' 00:00:00'
               WHEN REGEXP_LIKE(TRIM(LEAVE_OUT_DATE),
                    '^[[:digit:]]{4}-[[:digit:]]{2}-[[:digit:]]{2} [[:digit:]]{2}:[[:digit:]]{2}:[[:digit:]]{2}$')
                   THEN TRIM(LEAVE_OUT_DATE)
               WHEN REGEXP_LIKE(TRIM(LEAVE_OUT_DATE),
                    '^[[:digit:]]{4}/[[:digit:]]{2}/[[:digit:]]{2} [[:digit:]]{2}:[[:digit:]]{2}:[[:digit:]]{2}$')
                   THEN REPLACE(TRIM(LEAVE_OUT_DATE), '/', '-')
               ELSE NULL
           END AS canonical_leave_out_text
    FROM logical_shipments s
), date_components AS (
    SELECT n.*,
           TO_NUMBER(SUBSTR(canonical_leave_out_text, 1, 4)) AS yyyy,
           TO_NUMBER(SUBSTR(canonical_leave_out_text, 6, 2)) AS mm,
           TO_NUMBER(SUBSTR(canonical_leave_out_text, 9, 2)) AS dd,
           TO_NUMBER(SUBSTR(canonical_leave_out_text, 12, 2)) AS hh24,
           TO_NUMBER(SUBSTR(canonical_leave_out_text, 15, 2)) AS mi,
           TO_NUMBER(SUBSTR(canonical_leave_out_text, 18, 2)) AS ss
    FROM normalized_dates n
    WHERE canonical_leave_out_text IS NOT NULL
), valid_components AS (
    SELECT c.*,
           CASE WHEN yyyy BETWEEN 1 AND 9999
                     AND mm BETWEEN 1 AND 12
                     AND dd BETWEEN 1 AND CASE
                         WHEN mm IN (1, 3, 5, 7, 8, 10, 12) THEN 31
                         WHEN mm IN (4, 6, 9, 11) THEN 30
                         WHEN MOD(yyyy, 400) = 0 OR
                              (MOD(yyyy, 4) = 0 AND MOD(yyyy, 100) <> 0) THEN 29
                         ELSE 28 END
                     AND hh24 BETWEEN 0 AND 23
                     AND mi BETWEEN 0 AND 59
                     AND ss BETWEEN 0 AND 59
                THEN 1 ELSE 0 END AS calendar_valid
    FROM date_components c
), parsed_dates AS (
    SELECT n.*,
           CASE WHEN v.calendar_valid = 1
                THEN TO_DATE(v.canonical_leave_out_text, 'YYYY-MM-DD HH24:MI:SS')
                ELSE NULL END AS parsed_leave_out_date,
           CASE WHEN n.canonical_leave_out_text IS NOT NULL
                          AND NVL(v.calendar_valid, 0) = 0 THEN 1 ELSE 0 END
               AS invalid_calendar_flag
    FROM normalized_dates n
    LEFT JOIN valid_components v ON v.EXPRESS_NUM = n.EXPRESS_NUM
), raw_stats AS (
    SELECT COUNT(*) AS row_count,
           COUNT(DISTINCT EXPRESS_NUM) AS distinct_shipment_count,
           SUM(CASE WHEN EXPRESS_NUM IS NULL THEN 1 ELSE 0 END) AS null_express_num_count,
           SUM(CASE WHEN NVL(OUT_TIME, '~NULL~') <> NVL(LEAVE_OUT_DATE, '~NULL~')
                    THEN 1 ELSE 0 END) AS out_time_mismatch_count,
           SUM(CASE WHEN DELIVERY_TIME IS NULL OR TRIM(DELIVERY_TIME) IS NULL
                    THEN 1 ELSE 0 END) AS receipt_upload_date_null_count
    FROM source_rows
), group_stats AS (
    SELECT SUM(conflict_flag) AS conflict_group_count,
           SUM(CASE WHEN conflict_flag = 0 THEN 1 ELSE 0 END) AS eligible_group_count
    FROM classified_groups
), logical_stats AS (
    SELECT SUM(CASE WHEN parsed_leave_out_date IS NOT NULL
                          AND TRUNC(parsed_leave_out_date) <> DATE '1900-01-01'
                    THEN 1 ELSE 0 END) AS non_null_leave_out_date_count,
           MIN(CASE WHEN parsed_leave_out_date IS NOT NULL
                          AND TRUNC(parsed_leave_out_date) <> DATE '1900-01-01'
                    THEN parsed_leave_out_date END) AS min_leave_out_date,
           MAX(CASE WHEN parsed_leave_out_date IS NOT NULL
                          AND TRUNC(parsed_leave_out_date) <> DATE '1900-01-01'
                    THEN parsed_leave_out_date END) AS max_leave_out_date,
           SUM(CASE WHEN LEAVE_OUT_DATE IS NOT NULL
                          AND parsed_leave_out_date IS NULL THEN 1 ELSE 0 END)
               AS invalid_leave_out_date_count,
           SUM(CASE WHEN TRUNC(parsed_leave_out_date) = DATE '1900-01-01'
                    THEN 1 ELSE 0 END) AS invalid_date_sentinel_count,
           SUM(CASE WHEN TRANSPORT_TONNE IS NULL THEN 1 ELSE 0 END)
               AS null_transport_tonne_count,
           SUM(CASE WHEN TRANSPORT_TONNE < 0 THEN 1 ELSE 0 END)
               AS negative_transport_tonne_count,
           COUNT(DISTINCT CASE WHEN ORDER_NUM IS NOT NULL
                                    AND INSTR(ORDER_NUM, ',') > 0
                                    AND REGEXP_COUNT(UPPER(ORDER_NUM),
                                        'RD[[:digit:]]{8,16}') > 1
                               THEN ORDER_NUM END) AS multivalue_cell_count
    FROM parsed_dates
)
SELECT r.row_count, r.distinct_shipment_count, r.null_express_num_count,
       r.row_count - r.null_express_num_count - r.distinct_shipment_count
           AS joined_duplicate_row_count,
       g.conflict_group_count, g.eligible_group_count,
       l.non_null_leave_out_date_count, l.min_leave_out_date, l.max_leave_out_date,
       l.invalid_leave_out_date_count, l.invalid_date_sentinel_count,
       l.null_transport_tonne_count, l.negative_transport_tonne_count,
       l.multivalue_cell_count, r.receipt_upload_date_null_count,
       r.out_time_mismatch_count
FROM raw_stats r CROSS JOIN group_stats g CROSS JOIN logical_stats l
""".strip()


def _fetch_one(connection: Any, sql: str) -> tuple[Any, ...]:
    cursor = connection.cursor()
    try:
        cursor.execute(sql)
        row = cursor.fetchone()
        if row is None or cursor.fetchone() is not None:
            raise RuntimeError("LF aggregate observation must return exactly one row")
        return tuple(row)
    finally:
        cursor.close()


def _shape(connection: Any, owner: str, table: str) -> TableShape:
    matches = [
        shape
        for shape in fetch_table_shapes(connection)
        if shape.owner == owner and shape.name == table
    ]
    if len(matches) != 1:
        raise RuntimeError("LF physical table shape is unavailable or ambiguous")
    return matches[0]


def _schema_fingerprint(shape: TableShape) -> str:
    return canonical_sha256(
        {
            "owner": shape.owner,
            "table": shape.name,
            "columns": [
                {
                    "name": column.name,
                    "data_type": column.data_type,
                    "nullable": column.nullable,
                    "position": column.position,
                    "char_length": column.char_length,
                    "precision": column.precision,
                    "scale": column.scale,
                }
                for column in shape.columns
            ],
        }
    )


def _source_datetime(value: object) -> datetime:
    if not isinstance(value, datetime):
        raise RuntimeError("LF Oracle date aggregate returned an invalid type")
    return value if value.tzinfo is not None else value.replace(tzinfo=_SOURCE_TZ)


def _strict_count(value: object) -> int:
    if isinstance(value, bool):
        raise RuntimeError("LF Oracle aggregate count is invalid")
    if isinstance(value, int):
        result = value
    elif isinstance(value, Decimal) and value == value.to_integral_value():
        result = int(value)
    else:
        raise RuntimeError("LF Oracle aggregate count is invalid")
    if result < 0:
        raise RuntimeError("LF Oracle aggregate count is invalid")
    return result


def _sales_observation(
    connection: Any,
    *,
    observed_at: datetime,
) -> LfSalesAggregateObservation:
    row = _fetch_one(connection, _SALES_OBSERVATION_SQL)
    if len(row) != 15:
        raise RuntimeError("LF sales aggregate result width is invalid")
    values = [_strict_count(value) for value in (*row[:7], *row[9:])]
    observation = LfSalesAggregateObservation(
        observed_at=observed_at,
        schema_fingerprint=_schema_fingerprint(_shape(connection, "DISSUSER", "LF_CESHI")),
        row_count=values[0],
        distinct_order_count=values[1],
        null_order_num_count=values[2],
        joined_duplicate_row_count=values[3],
        conflict_group_count=values[4],
        eligible_logical_fact_count=values[5],
        non_null_order_date_count=values[6],
        min_order_date=_source_datetime(row[7]),
        max_order_date=_source_datetime(row[8]),
        formal_status_order_count=values[7],
        excluded_status_order_count=values[8],
        null_total_amount_count=values[9],
        null_actual_payable_count=values[10],
        negative_total_amount_count=values[11],
        negative_actual_payable_count=values[12],
    )
    if (
        observation.row_count != _EXPECTED_SALES_ROWS
        or observation.min_order_date != _EXPECTED_SALES_MIN
        or observation.max_order_date != _EXPECTED_SALES_MAX
    ):
        raise RuntimeError("LF sales source no longer matches the Owner acceptance anchor")
    return observation


def _logistics_observation(
    connection: Any,
    *,
    observed_at: datetime,
) -> LfLogisticsAggregateObservation:
    row = _fetch_one(connection, _LOGISTICS_OBSERVATION_SQL)
    if len(row) != 16:
        raise RuntimeError("LF logistics aggregate result width is invalid")
    values = [_strict_count(value) for value in (*row[:7], *row[9:])]
    observation = LfLogisticsAggregateObservation(
        observed_at=observed_at,
        schema_fingerprint=_schema_fingerprint(_shape(connection, "EXPUSER", "LF_CESHI")),
        row_count=values[0],
        distinct_shipment_count=values[1],
        null_express_num_count=values[2],
        joined_duplicate_row_count=values[3],
        conflict_group_count=values[4],
        eligible_logical_fact_count=values[5],
        non_null_leave_out_date_count=values[6],
        min_leave_out_date=_source_datetime(row[7]),
        max_leave_out_date=_source_datetime(row[8]),
        invalid_leave_out_date_count=values[7],
        invalid_date_sentinel_count=values[8],
        null_transport_tonne_count=values[9],
        negative_transport_tonne_count=values[10],
        order_num_multivalue_cell_count=values[11],
        receipt_upload_date_null_count=values[12],
        out_time_mismatch_count=values[13],
    )
    if (
        observation.row_count != _EXPECTED_LOGISTICS_ROWS
        or observation.min_leave_out_date.date() != _EXPECTED_LOGISTICS_MIN_DATE
        or observation.max_leave_out_date.date() != _EXPECTED_LOGISTICS_MAX_DATE
    ):
        raise RuntimeError("LF logistics source no longer matches the Owner acceptance anchor")
    return observation


def _probe_grant(
    *,
    source_id: str,
    profile_version: str,
    source_binding_version: str,
    issued_at: datetime,
) -> AuthorizedScopeGrant:
    return AuthorizedScopeGrant.model_validate(
        {
            "grant_id": f"grant:lf-acceptance-probe:{source_id}",
            "request_id": f"request:lf-acceptance-probe:{source_id}",
            "trace_id": f"request:lf-acceptance-probe:{source_id}",
            "actor_id": "owner-approved-offline-publisher",
            "role": "data-auditor",
            "workspace": "business",
            "capability_registry_version": "capability-registry.v1",
            "data_profile_version": profile_version,
            "source_binding_version": source_binding_version,
            "requested_goal_types": ("business.descriptive_analysis",),
            "authorized_goal_types": ("business.descriptive_analysis",),
            "authorized_capability_ids": ("descriptive_analytics",),
            "authorized_source_ids": (source_id,),
            "authorized_entity_ids": (),
            "row_policy_refs": (f"row-policy:{source_id}.v1",),
            "field_policy_refs": (f"field-policy:{source_id}.v1",),
            "scope_outcome": "full",
            "issued_at": issued_at,
            "expires_at": issued_at + timedelta(minutes=30),
        }
    )


def _column_probe(description: tuple[Any, ...], values: tuple[Any, ...]) -> dict[str, object]:
    type_code = description[1]
    return {
        "name": str(description[0]),
        "db_type": str(getattr(type_code, "name", type_code)),
        "display_size": description[2],
        "internal_size": description[3],
        "precision": description[4],
        "scale": description[5],
        "nullable": description[6],
        "python_types": sorted({type(value).__name__ for value in values}),
    }


def _probe_query_catalog(
    *,
    catalog: Any,
    sales_connection: Any,
    logistics_connection: Any,
) -> tuple[dict[str, object], ...]:
    probes: list[dict[str, object]] = []
    for query_id in LF_ACCEPTANCE_QUERY_IDS:
        connection = (
            sales_connection
            if catalog.execution_db_slot(query_id) == "sales_db"
            else logistics_connection
        )
        cursor = connection.cursor()
        try:
            cursor.execute(
                catalog.execution_sql_template(query_id),
                period_start=_PROBE_PERIOD_START,
                period_end_exclusive=_PROBE_PERIOD_END_EXCLUSIVE,
            )
            rows = tuple(cursor.fetchall())
            descriptions = tuple(cursor.description or ())
        finally:
            cursor.close()
        columns = tuple(
            _column_probe(
                description,
                tuple(row[index] for row in rows),
            )
            for index, description in enumerate(descriptions)
        )
        probes.append(
            {
                "query_id": query_id,
                "period_start": _PROBE_PERIOD_START.isoformat(),
                "period_end_exclusive": _PROBE_PERIOD_END_EXCLUSIVE.isoformat(),
                "row_count": len(rows),
                "columns": columns,
            }
        )
    return tuple(probes)


def publish_lf_acceptance_sources(*, artifact_root: Path) -> dict[str, object]:
    """Observe once, publish exact artifacts, and return refs plus aggregate counts."""

    config = get_app_config()
    sales_slot = resolve_slot(config, "sales_db")
    logistics_slot = resolve_slot(config, "express_db")
    import oracledb

    oracledb.defaults.fetch_decimals = True
    init_oracle_client(oracledb, (sales_slot, logistics_slot))
    observed_at = datetime.now(UTC)
    with connect_readonly(oracledb, sales_slot) as sales_connection:
        with connect_readonly(oracledb, logistics_slot) as logistics_connection:
            sales_observation = _sales_observation(
                sales_connection,
                observed_at=observed_at,
            )
            logistics_observation = _logistics_observation(
                logistics_connection,
                observed_at=observed_at,
            )

    profiles = FileSystemAnalyticsDataProfileRegistry(artifact_root / "data-profiles")
    bindings = FileSystemAnalyticsSourceBindingRegistry(artifact_root / "source-bindings")
    gates = FileSystemAnalyticsDataQualityGateRegistry(artifact_root / "quality-gates")
    sales_profile = build_lf_sales_data_profile(sales_observation)
    logistics_profile = build_lf_logistics_data_profile(logistics_observation)
    sales_profile_ref = profiles.publish(sales_profile)
    logistics_profile_ref = profiles.publish(logistics_profile)

    sales_binding = LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2.publish(
        profile=sales_profile,
        status="enabled",
    )
    logistics_binding = LF_LOGISTICS_SHIPMENT_SOURCE_BINDING_TEMPLATE_V2.publish(
        profile=logistics_profile,
        status="enabled",
    )
    sales_binding_ref = bindings.publish(sales_binding)
    logistics_binding_ref = bindings.publish(logistics_binding)

    sales_policy = SalesLogisticsDataQualityPolicyV1.create(
        policy_id="data-quality-policy:sales-lf-2024-2025",
        revision=1,
        policy_version="sales-lf-2024-2025.v1",
        sentinel_date_rules=(),
    )
    logistics_policy = SalesLogisticsDataQualityPolicyV1.create(
        policy_id="data-quality-policy:logistics-lf-2024-2025",
        revision=1,
        policy_version="logistics-lf-2024-2025.v1",
        sentinel_date_rules=(
            SentinelDateRuleV1(
                rule_id="invalid-date-sentinel-1900-01-01",
                suspected_value=datetime(1900, 1, 1, tzinfo=UTC),
                affected_time_role_ids=("shipment_leave_out_period",),
                disposition="reject_time_aggregation",
                limitation_code="INVALID_DATE_SENTINEL",
            ),
        ),
    )
    sales_gate = build_lf_sales_order_profile_quality_gate(
        gate_id="data-quality-gate:sales-lf-2024-2025",
        revision=1,
        profile=sales_profile,
        policy=sales_policy,
    )
    logistics_gate = build_lf_logistics_shipment_profile_quality_gate(
        gate_id="data-quality-gate:logistics-lf-2024-2025",
        revision=1,
        profile=logistics_profile,
        policy=logistics_policy,
    )
    sales_gate_ref = gates.publish(sales_gate)
    logistics_gate_ref = gates.publish(logistics_gate)

    catalog = build_lf_acceptance_analytics_catalog(
        sales_profile=sales_profile,
        logistics_profile=logistics_profile,
        sales_data_quality_gate=sales_gate,
        logistics_data_quality_gate=logistics_gate,
        sales_grant=_probe_grant(
            source_id=LF_SALES_SOURCE_ID,
            profile_version=sales_profile.profile_version,
            source_binding_version=sales_profile.source_binding_version,
            issued_at=observed_at,
        ),
        logistics_grant=_probe_grant(
            source_id=LF_LOGISTICS_SOURCE_ID,
            profile_version=logistics_profile.profile_version,
            source_binding_version=logistics_profile.source_binding_version,
            issued_at=observed_at,
        ),
    )
    with connect_readonly(oracledb, sales_slot) as sales_connection:
        with connect_readonly(oracledb, logistics_slot) as logistics_connection:
            query_probes = _probe_query_catalog(
                catalog=catalog,
                sales_connection=sales_connection,
                logistics_connection=logistics_connection,
            )
    query_catalog = tuple(
        {
            "query_id": item.id,
            "query_version": item.query_version,
            "source_id": item.authorized_source_id,
            "sql_template_hash": item.sql_template_hash,
        }
        for item in catalog.analytics_all()
    )

    return {
        "source_observed_at": observed_at.isoformat(),
        "sales": {
            "source_id": "sales_lf_2024_2025",
            "profile_ref": sales_profile_ref.model_dump(mode="json"),
            "binding_ref": sales_binding_ref.model_dump(mode="json"),
            "gate_ref": sales_gate_ref.model_dump(mode="json"),
            "schema_fingerprint": sales_profile.schema_fingerprint,
            "data_as_of": sales_profile.data_as_of.isoformat(),
            "raw_row_count": sales_observation.row_count,
            "logical_fact_count": sales_observation.eligible_logical_fact_count,
            "conflict_count": sales_observation.conflict_group_count,
        },
        "logistics": {
            "source_id": "logistics_lf_2024_2025",
            "profile_ref": logistics_profile_ref.model_dump(mode="json"),
            "binding_ref": logistics_binding_ref.model_dump(mode="json"),
            "gate_ref": logistics_gate_ref.model_dump(mode="json"),
            "schema_fingerprint": logistics_profile.schema_fingerprint,
            "data_as_of": logistics_profile.data_as_of.isoformat(),
            "raw_row_count": logistics_observation.row_count,
            "logical_fact_count": logistics_observation.eligible_logical_fact_count,
            "joined_duplicate_row_count": logistics_observation.joined_duplicate_row_count,
            "conflict_count": logistics_observation.conflict_group_count,
            "order_num_multivalue_cell_count": (
                logistics_observation.order_num_multivalue_cell_count
            ),
        },
        "cross_source_data_as_of": "2025-12-31",
        "query_catalog": query_catalog,
        "query_probes": query_probes,
        "runtime_selection_updated": False,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", type=Path, required=True)
    args = parser.parse_args(argv)
    result = publish_lf_acceptance_sources(artifact_root=args.artifact_root)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
