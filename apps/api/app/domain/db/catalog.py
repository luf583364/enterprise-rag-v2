"""Governed Query Catalog.

The catalog is the allowlist of business DB capabilities. It replaces ad-hoc
SQL templates: slot extraction chooses intent, the catalog chooses an approved
query, and the builder only binds parameters.
"""

from __future__ import annotations

from collections.abc import Iterable
from hashlib import sha256
import re
from dataclasses import dataclass

from app.core.app_config import AppConfig, QueryCatalogItemConfig, get_app_config
from app.domain.agent_run.execution_result import ScopeGrantRef
from app.domain.agent_run.governed_analytics_query_spec import QueryExecutionBudgetV1
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.analytics.sales_provider import PROVIDER_ERROR_MESSAGES
from app.domain.analytics.data_profile import (
    LF_ANALYTICS_PERIOD_OUTSIDE_SOURCE_COVERAGE,
    LF_ACCEPTANCE_PROFILE_FAMILY,
    OR_EP_OPERATIONAL_PROFILE_FAMILY,
    SingleSourceDataProfileV1,
)
from app.domain.analytics.data_quality import SalesLogisticsDataQualityGateV1
from app.domain.analytics.dimension_registry import (
    DA7A_FIRST_SLICE_DIMENSION_IDS,
    P0_FIRST_SLICE_DIMENSION_IDS,
)
from app.domain.analytics.metric_registry import (
    ACTUAL_OUTBOUND_VALIDITY_V1,
    DELIVERY_QUANTITY_TOTAL_V1,
    LOCKED_SALES_ORDER_ONLY_V1,
    SALES_ORDER_METRIC_VALIDITY_V1,
    SOURCE_CURRENCY_UNCONFIRMED_LIMITATION,
    lf_governed_metric_by_id,
)
from app.domain.analytics.source_binding import (
    LF_LOGISTICS_SHIPMENT_SOURCE_BINDING_TEMPLATE_V2,
    LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2,
    P0_EP_EXPRESSORDER_SOURCE_BINDING_TEMPLATE_V2,
    P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2,
)
from app.domain.db.slots import DbQueryType, DbSlots
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant

_FORBIDDEN_SQL_RE = re.compile(
    r"\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|merge|call|exec)\b",
    re.IGNORECASE,
)
_SELECT_STAR_RE = re.compile(r"\bselect\s+\*", re.IGNORECASE)
_OUTER_SELECT_STAR_RE = re.compile(r"^\s*select\s+\*\s+from\s*\(", re.IGNORECASE | re.DOTALL)
_LIMIT_RE = re.compile(r"\blimit\b", re.IGNORECASE)
_QUERY_START_RE = re.compile(r"^\s*(?:select|with)\b", re.IGNORECASE)

# Lookup catalog items predate typed execution budgets. These conservative
# values remain the server-owned compatibility defaults for every config-built
# lookup unless a fixed, programmatic catalog entry declares tighter bounds.
DEFAULT_LOOKUP_QUERY_TIMEOUT_MS = 5_000
DEFAULT_LOOKUP_QUERY_BYTE_BUDGET = 1_048_576

P0_SALES_MONTHLY_QUERY_ID = "analytics.sales_order.monthly_summary.v1"
P0_SALES_MONTHLY_QUERY_VERSION = "v1"
P0_SALES_SOURCE_ID = "or-sales-operational"
P0_SALES_DEFAULT_METRIC_IDS = (
    "sales_order_count",
    "sales_amount_total",
    "sales_actual_payable_total",
)
P0_SALES_LOCKED_COMPANION_METRIC_IDS = (
    "locked_sales_order_count",
    "locked_sales_amount_total",
    "locked_sales_actual_payable_total",
)
P0_SALES_METRIC_IDS = (
    *P0_SALES_DEFAULT_METRIC_IDS,
    *P0_SALES_LOCKED_COMPANION_METRIC_IDS,
)
P0_SALES_RESULT_FIELDS = (
    "period_month",
    *P0_SALES_METRIC_IDS,
)
_P0_SALES_EXECUTION_RESULT_MAP = (
    ("period_month", "p0_month"),
    ("sales_order_count", "p0_m01"),
    ("sales_amount_total", "p0_m02"),
    ("sales_actual_payable_total", "p0_m03"),
    ("locked_sales_order_count", "p0_m04"),
    ("locked_sales_amount_total", "p0_m05"),
    ("locked_sales_actual_payable_total", "p0_m06"),
)
P0_SALES_LOCKED_RESULT_FIELDS = P0_SALES_LOCKED_COMPANION_METRIC_IDS
P0_SALES_PARAMETER_NAMES = ("period_start", "period_end_exclusive")
P0_SALES_DIMENSION_IDS = ("sales_month",)
ORACLE_SALES_PROFILE_QUERY_ID = "analytics.sales_order.profile_observation.v1"
ORACLE_SALES_PROFILE_RESULT_FIELDS = (
    "row_count",
    "distinct_order_id_count",
    "null_order_id_count",
    "duplicate_order_id_count",
    "non_null_order_date_count",
    "min_order_date",
    "max_order_date",
    "schema_descriptor",
)
ORACLE_SALES_ITEM_PROFILE_QUERY_ID = "analytics.sales_order_item.profile_observation.v1"
ORACLE_SALES_ITEM_PROFILE_RESULT_FIELDS = (
    "row_count",
    "distinct_order_item_id_count",
    "null_order_item_id_count",
    "duplicate_order_item_id_count",
    "null_order_id_count",
    "parent_order_match_count",
    "orphan_order_id_count",
    "ambiguous_parent_match_count",
    "non_null_parent_order_date_count",
    "min_parent_order_date",
    "max_parent_order_date",
    "null_sale_count_count",
    "negative_sale_count_count",
    "item_schema_descriptor",
    "parent_order_schema_descriptor",
)
DA7A_LOGISTICS_MONTHLY_QUERY_ID = "analytics.logistics_shipment.monthly_outbound.v1"
DA7A_LOGISTICS_MONTHLY_QUERY_VERSION = "v1"
DA7A_LOGISTICS_SOURCE_ID = "ep-logistics-operational"
DA7A_LOGISTICS_METRIC_IDS = (DELIVERY_QUANTITY_TOTAL_V1.metric_id,)
DA7A_LOGISTICS_DIMENSION_IDS = DA7A_FIRST_SLICE_DIMENSION_IDS
DA7A_LOGISTICS_RESULT_FIELDS = ("period_month", *DA7A_LOGISTICS_METRIC_IDS)
DA7A_LOGISTICS_PARAMETER_NAMES = ("period_start", "period_end_exclusive")
_DA7A_LOGISTICS_EXECUTION_RESULT_MAP = (
    ("period_month", "l7_month"),
    ("delivery_quantity_total", "l7_m01"),
)
_DA7A_LOGISTICS_EXECUTION_DB_SLOT = "express_db"

LF_SALES_SOURCE_ID = "sales_lf_2024_2025"
LF_LOGISTICS_SOURCE_ID = "logistics_lf_2024_2025"
LF_ACCEPTANCE_QUERY_VERSION = "v1"
LF_ACCEPTANCE_PARAMETER_NAMES = ("period_start", "period_end_exclusive")
LF_ACCEPTANCE_RESULT_FIELDS = ("period_month", "metric_value")
LF_ACCEPTANCE_EXECUTION_RESULT_MAP = (
    ("period_month", "lf_month"),
    ("metric_value", "lf_value"),
)
LF_RUNTIME_SCOPE_FAILURE_CODES = frozenset(
    {
        "LF_RUNTIME_SCOPE_INVALID",
        "LF_RUNTIME_SCOPE_CONTRACT_INVALID",
        "LF_RUNTIME_SCOPE_REQUEST_MISMATCH",
        "LF_RUNTIME_SCOPE_EXPIRED",
        "LF_RUNTIME_SCOPE_SOURCE_MISMATCH",
        "LF_RUNTIME_SCOPE_ENTITY_UNSUPPORTED",
        "LF_RUNTIME_SCOPE_PROFILE_VERSION_MISMATCH",
        "LF_RUNTIME_SCOPE_BINDING_VERSION_MISMATCH",
        "LF_RUNTIME_SCOPE_CAPABILITY_DENIED",
        "LF_RUNTIME_SCOPE_ROW_POLICY_INVALID",
        "LF_RUNTIME_SCOPE_FIELD_POLICY_INVALID",
    }
)
LF_RUNTIME_FAILURE_CODES = LF_RUNTIME_SCOPE_FAILURE_CODES | frozenset(
    {
        LF_ANALYTICS_PERIOD_OUTSIDE_SOURCE_COVERAGE,
        "LF_RUNTIME_ARTIFACT_INVALID",
        "LF_RUNTIME_QUERY_NOT_APPROVED",
        "LF_RUNTIME_SCHEMA_FINGERPRINT_MISMATCH",
        "LF_RUNTIME_SCHEMA_PREFLIGHT_FAILED",
        "LF_RUNTIME_POLICY_SCOPE_INVALID",
        "SALES_PROVIDER_SNAPSHOT_NOT_READY",
        "SALES_PROVIDER_SERVICE_UNAVAILABLE",
        "SALES_PROVIDER_SCOPE_UNSUPPORTED",
    }
)
LF_ANALYTICS_GOAL_TYPES = frozenset({"business.descriptive_analysis", "business.comparison"})
LF_ANALYTICS_EXECUTION_FAILURE_CODES = (
    LF_RUNTIME_FAILURE_CODES
    | PROVIDER_ERROR_MESSAGES.keys()
    | frozenset(
        {
            "LF_ANALYTICS_BIND_FAILED",
            "LF_ANALYTICS_EXECUTION_NOT_BOUND",
            "LF_ANALYTICS_METRIC_NOT_APPROVED",
            "LF_ANALYTICS_PREFLIGHT_TIMEOUT",
            "LF_ANALYTICS_PREFLIGHT_BUSY",
            "GOVERNED_ANALYTICS_RESULT_REJECTED",
        }
    )
)

LF_ACCEPTANCE_QUERY_IDS = (
    "sales_order_count_by_month",
    "sales_amount_total_by_month",
    "sales_actual_payable_by_month",
    "shipment_count_by_outbound_month",
    "delivery_quantity_total_by_outbound_month",
)
_LF_SALES_QUERY_IDS = LF_ACCEPTANCE_QUERY_IDS[:3]
_LF_LOGISTICS_QUERY_IDS = LF_ACCEPTANCE_QUERY_IDS[3:]
LF_LOGISTICS_METRIC_IDS = ("shipment_count", "delivery_quantity_total")
_LF_SALES_EXECUTION_DB_SLOT = "sales_db"
_LF_LOGISTICS_EXECUTION_DB_SLOT = "express_db"
ORACLE_LOGISTICS_PROFILE_QUERY_ID = "analytics.logistics_shipment.profile_observation.v1"
ORACLE_LOGISTICS_PROFILE_RESULT_FIELDS = (
    "row_count",
    "distinct_shipment_id_count",
    "null_shipment_id_count",
    "duplicate_shipment_id_count",
    "non_null_leave_out_date_count",
    "min_leave_out_date",
    "max_leave_out_date",
    "non_null_transport_tonne_count",
    "min_transport_tonne",
    "max_transport_tonne",
    "schema_descriptor",
)

# Server-owned, owner-reviewed Oracle template. It is kept outside the public
# catalog descriptor so Routing/model-facing consumers cannot observe physical
# tables or columns. Runtime wiring is intentionally deferred to a later batch.
_P0_SALES_MONTHLY_SQL = """
SELECT p0_month,
       p0_m01,
       p0_m02,
       p0_m03,
       p0_m04,
       p0_m05,
       p0_m06
FROM (
    SELECT TO_CHAR(order_month, 'YYYY-MM') AS p0_month,
           SUM(CASE WHEN order_state IN (4, 5) THEN 1 ELSE 0 END) AS p0_m01,
           SUM(CASE WHEN order_state IN (4, 5) THEN total_amount ELSE 0 END) AS p0_m02,
           SUM(CASE WHEN order_state IN (4, 5) THEN actual_payable_amount ELSE 0 END) AS p0_m03,
           SUM(CASE WHEN order_state = 7 THEN 1 ELSE 0 END) AS p0_m04,
           SUM(CASE WHEN order_state = 7 THEN total_amount ELSE 0 END) AS p0_m05,
           SUM(CASE WHEN order_state = 7 THEN actual_payable_amount ELSE 0 END) AS p0_m06
    FROM (
        SELECT source_order_id,
               TRUNC(order_date, 'MM') AS order_month,
               order_state,
               total_amount,
               actual_payable_amount
        FROM (
            SELECT o.ORDERID AS source_order_id,
                   o.ORDERDATE AS order_date,
                   o.ORDERSTATE AS order_state,
                   o.TOTALAMOUNT AS total_amount,
                   o.REALTOTALPRICE AS actual_payable_amount,
                   ROW_NUMBER() OVER (
                       PARTITION BY o.ORDERID
                       ORDER BY o.ORDERDATE DESC NULLS LAST
                   ) AS dedupe_rank
            FROM DISSUSER.OR_ORDER o
            WHERE o.ORDERSTATE IN (4, 5, 7)
              AND o.ORDERDATE >= :period_start
              AND o.ORDERDATE < :period_end_exclusive
        )
        WHERE dedupe_rank = 1
    )
    GROUP BY order_month
    ORDER BY order_month
)
WHERE ROWNUM <= 120
""".strip()
_P0_SALES_EXECUTION_DB_SLOT = "sales_db"
_DA7A_LOGISTICS_MONTHLY_SQL = """
SELECT l7_month,
       l7_m01
FROM (
    SELECT TO_CHAR(leave_out_month, 'YYYY-MM') AS l7_month,
           SUM(transport_tonne) AS l7_m01
    FROM (
        SELECT TRUNC(leave_out_date, 'MM') AS leave_out_month,
               transport_tonne
        FROM (
            SELECT e.EXPRESSORDERID AS source_shipment_id,
                   e.LEAVEOUTDATE AS leave_out_date,
                   e.TRANSPORTTONNE AS transport_tonne,
                   ROW_NUMBER() OVER (
                       PARTITION BY e.EXPRESSORDERID
                       ORDER BY e.LEAVEOUTDATE DESC NULLS LAST
                   ) AS dedupe_rank
            FROM EXPUSER.EP_EXPRESSORDER e
            WHERE e.STATE IN (6, 7, 8)
              AND e.LEAVEOUTDATE IS NOT NULL
              AND e.LEAVEOUTDATE >= :period_start
              AND e.LEAVEOUTDATE < :period_end_exclusive
        )
        WHERE dedupe_rank = 1
    )
    GROUP BY leave_out_month
    ORDER BY leave_out_month
)
WHERE ROWNUM <= 120
""".strip()


LF_SALES_FACT_CTES = """WITH header_variants (
    order_num,
    order_date,
    order_type,
    state_name,
    buy_company_name,
    total_amount,
    real_total_price
) AS (
    SELECT DISTINCT
           s.ORDER_NUM,
           s.ORDER_DATE,
           s.ORDER_TYPE,
           s.STATE_NAME,
           s.BUY_COMPANY_NAME,
           s.TOTAL_AMOUNT,
           s.REAL_TOTAL_PRICE
    FROM DISSUSER.LF_CESHI s
),
variant_counts (order_num, variant_count) AS (
    SELECT order_num,
           COUNT(*)
    FROM header_variants
    WHERE order_num IS NOT NULL
    GROUP BY order_num
),
consistent_orders (
    order_num,
    order_date,
    order_type,
    state_name,
    buy_company_name,
    total_amount,
    real_total_price
) AS (
    SELECT h.order_num,
           h.order_date,
           h.order_type,
           h.state_name,
           h.buy_company_name,
           h.total_amount,
           h.real_total_price
    FROM header_variants h
    JOIN variant_counts v ON v.order_num = h.order_num
    WHERE v.variant_count = 1
)"""


def _build_lf_sales_monthly_sql(metric_expression: str) -> str:
    """Build one fixed LF sales template from a server-owned metric expression."""
    return f"""{LF_SALES_FACT_CTES}
SELECT lf_month AS lf_month,
       lf_value AS lf_value
FROM (
    SELECT TO_CHAR(TRUNC(order_date, 'MM'), 'YYYY-MM') lf_month,
           {metric_expression} lf_value
    FROM consistent_orders
    WHERE state_name IN ('已定流向', '已完结')
      AND order_date >= :period_start
      AND order_date < :period_end_exclusive
    GROUP BY TRUNC(order_date, 'MM')
    ORDER BY TRUNC(order_date, 'MM')
)
WHERE ROWNUM <= 120
""".strip()


_LF_SALES_SQL_TEMPLATES = {
    "sales_order_count_by_month": _build_lf_sales_monthly_sql("CAST(COUNT(*) AS NUMBER(38,0))"),
    "sales_amount_total_by_month": _build_lf_sales_monthly_sql(
        "CAST(SUM(total_amount) AS NUMBER(38,4))"
    ),
    "sales_actual_payable_by_month": _build_lf_sales_monthly_sql(
        "CAST(SUM(real_total_price) AS NUMBER(38,4))"
    ),
}


# Oracle 11g compatible conversion.  The outer CASE proves the shape and all
# digit positions before the inner CASE evaluates TO_NUMBER/TO_DATE.  The
# inner CASE validates calendar days (including leap years) and time ranges,
# so conversion never relies on DEFAULT ON CONVERSION ERROR or
# VALIDATE_CONVERSION, which are unavailable on the acceptance database.
_LF_OUTBOUND_DATE_PARSE_EXPRESSION = """
CASE
    WHEN (
        (LENGTH(outbound_text) = 10
         AND SUBSTR(outbound_text, 5, 1) = '-'
         AND SUBSTR(outbound_text, 8, 1) = '-')
        OR
        (LENGTH(outbound_text) = 19
         AND (
             (SUBSTR(outbound_text, 5, 1) = '-'
              AND SUBSTR(outbound_text, 8, 1) = '-')
             OR
             (SUBSTR(outbound_text, 5, 1) = '/'
              AND SUBSTR(outbound_text, 8, 1) = '/')
         )
         AND SUBSTR(outbound_text, 11, 1) = ' '
         AND SUBSTR(outbound_text, 14, 1) = ':'
         AND SUBSTR(outbound_text, 17, 1) = ':')
    )
    AND TRANSLATE(
        SUBSTR(outbound_text, 1, 4)
        || SUBSTR(outbound_text, 6, 2)
        || SUBSTR(outbound_text, 9, 2),
        '0123456789',
        '0000000000'
    ) = '00000000'
    AND (
        LENGTH(outbound_text) = 10
        OR TRANSLATE(
            SUBSTR(outbound_text, 12, 2)
            || SUBSTR(outbound_text, 15, 2)
            || SUBSTR(outbound_text, 18, 2),
            '0123456789',
            '0000000000'
        ) = '000000'
    )
    AND SUBSTR(outbound_text, 1, 4) BETWEEN '0001' AND '9999'
    THEN CASE
        WHEN SUBSTR(outbound_text, 6, 2) BETWEEN '01' AND '12'
         AND SUBSTR(outbound_text, 9, 2) BETWEEN '01' AND
             CASE
                 WHEN SUBSTR(outbound_text, 6, 2) IN ('04', '06', '09', '11')
                     THEN '30'
                 WHEN SUBSTR(outbound_text, 6, 2) = '02'
                     THEN CASE
                         WHEN MOD(TO_NUMBER(SUBSTR(outbound_text, 1, 4)), 400) = 0
                           OR (
                               MOD(TO_NUMBER(SUBSTR(outbound_text, 1, 4)), 4) = 0
                               AND MOD(TO_NUMBER(SUBSTR(outbound_text, 1, 4)), 100) <> 0
                           )
                             THEN '29'
                         ELSE '28'
                     END
                 ELSE '31'
             END
         AND (
             LENGTH(outbound_text) = 10
             OR (
                 SUBSTR(outbound_text, 12, 2) BETWEEN '00' AND '23'
                 AND SUBSTR(outbound_text, 15, 2) BETWEEN '00' AND '59'
                 AND SUBSTR(outbound_text, 18, 2) BETWEEN '00' AND '59'
             )
         )
        THEN TO_DATE(
            CASE
                WHEN LENGTH(outbound_text) = 10
                    THEN REPLACE(outbound_text, '/', '-') || ' 00:00:00'
                ELSE REPLACE(outbound_text, '/', '-')
            END,
            'YYYY-MM-DD HH24' || CHR(58) || 'MI' || CHR(58) || 'SS'
        )
    END
END
""".strip()


LF_LOGISTICS_FACT_CTES = """WITH shipment_variants (
    express_num,
    order_num,
    transport_tonne,
    leave_out_date,
    exp_company,
    exp_freight,
    state_name
) AS (
    SELECT DISTINCT
           l.EXPRESS_NUM,
           l.ORDER_NUM,
           l.TRANSPORT_TONNE,
           l.LEAVE_OUT_DATE,
           l.EXP_COMPANY,
           l.EXP_FREIGHT,
           l.STATE_NAME
    FROM EXPUSER.LF_CESHI l
),
variant_counts (express_num, variant_count) AS (
    SELECT express_num,
           COUNT(*)
    FROM shipment_variants
    WHERE express_num IS NOT NULL
    GROUP BY express_num
),
consistent_shipments (
    express_num,
    order_num,
    transport_tonne,
    outbound_text,
    exp_company,
    exp_freight,
    state_name
) AS (
    SELECT s.express_num,
           s.order_num,
           s.transport_tonne,
           TRIM(s.leave_out_date),
           s.exp_company,
           s.exp_freight,
           s.state_name
    FROM shipment_variants s
    JOIN variant_counts v ON v.express_num = s.express_num
    WHERE v.variant_count = 1
)"""


LF_PARSED_SHIPMENT_CTES = f"""{LF_LOGISTICS_FACT_CTES},
parsed_shipments (
    express_num,
    transport_tonne,
    outbound_date,
    state_code
) AS (
    SELECT express_num,
           transport_tonne,
           {_LF_OUTBOUND_DATE_PARSE_EXPRESSION},
           CASE state_name
               WHEN '运输中' THEN 6
               WHEN '已送达' THEN 7
               WHEN '已完结' THEN 8
           END
    FROM consistent_shipments
)"""


def _build_lf_logistics_monthly_sql(metric_expression: str) -> str:
    """Build one fixed LF logistics template from a server-owned expression."""
    return f"""{LF_PARSED_SHIPMENT_CTES}
SELECT lf_month AS lf_month,
       lf_value AS lf_value
FROM (
    SELECT TO_CHAR(TRUNC(outbound_date, 'MM'), 'YYYY-MM') lf_month,
           {metric_expression} lf_value
    FROM parsed_shipments
    WHERE state_code IN (6, 7, 8)
      AND outbound_date IS NOT NULL
      AND outbound_date <> DATE '1900-01-01'
      AND outbound_date >= :period_start
      AND outbound_date < :period_end_exclusive
    GROUP BY TRUNC(outbound_date, 'MM')
    ORDER BY TRUNC(outbound_date, 'MM')
)
WHERE ROWNUM <= 120
""".strip()


_LF_LOGISTICS_SQL_TEMPLATES = {
    "shipment_count_by_outbound_month": _build_lf_logistics_monthly_sql(
        "CAST(COUNT(*) AS NUMBER(38,0))"
    ),
    "delivery_quantity_total_by_outbound_month": _build_lf_logistics_monthly_sql(
        "CAST(SUM(transport_tonne) AS NUMBER(38,4))"
    ),
}
_ORACLE_SALES_PROFILE_SQL = """
SELECT COUNT(*) AS row_count,
       COUNT(DISTINCT o.ORDERID) AS distinct_order_id_count,
       SUM(CASE WHEN o.ORDERID IS NULL THEN 1 ELSE 0 END) AS null_order_id_count,
       COUNT(o.ORDERID) - COUNT(DISTINCT o.ORDERID) AS duplicate_order_id_count,
       COUNT(o.ORDERDATE) AS non_null_order_date_count,
       MIN(o.ORDERDATE) AS min_order_date,
       MAX(o.ORDERDATE) AS max_order_date,
       MAX(schema.schema_descriptor) AS schema_descriptor
FROM DISSUSER.OR_ORDER o
CROSS JOIN (
    SELECT LISTAGG(
        TO_CHAR(COLUMN_ID, 'TM9') || CHR(31) ||
        COLUMN_NAME || CHR(31) ||
        DATA_TYPE || CHR(31) ||
        TO_CHAR(DATA_LENGTH, 'TM9') || CHR(31) ||
        NVL(TO_CHAR(DATA_PRECISION, 'TM9'), '~') || CHR(31) ||
        NVL(TO_CHAR(DATA_SCALE, 'TM9'), '~') || CHR(31) ||
        NULLABLE,
        CHR(30)
    ) WITHIN GROUP (ORDER BY COLUMN_ID) AS schema_descriptor
    FROM ALL_TAB_COLUMNS
    WHERE OWNER = 'DISSUSER'
      AND TABLE_NAME = 'OR_ORDER'
) schema
""".strip()
_ORACLE_SALES_ITEM_PROFILE_SQL = """
WITH item_source AS (
    SELECT p.ORDERPRODUCTID AS source_order_item_id,
           p.ORDERID AS source_order_id,
           p.SALECOUNT AS sale_quantity
    FROM DISSUSER.OR_ORDERPRODUCT p
),
parent_orders AS (
    SELECT o.ORDERID AS source_order_id,
           COUNT(*) AS parent_row_count,
           COUNT(o.ORDERDATE) AS non_null_order_date_count,
           MIN(o.ORDERDATE) AS min_order_date,
           MAX(o.ORDERDATE) AS max_order_date
    FROM DISSUSER.OR_ORDER o
    GROUP BY o.ORDERID
),
item_observation AS (
    SELECT COUNT(*) AS row_count,
           COUNT(DISTINCT source_order_item_id) AS distinct_order_item_id_count,
           NVL(SUM(CASE WHEN source_order_item_id IS NULL THEN 1 ELSE 0 END), 0)
               AS null_order_item_id_count,
           COUNT(source_order_item_id) - COUNT(DISTINCT source_order_item_id)
               AS duplicate_order_item_id_count,
           NVL(SUM(CASE WHEN source_order_id IS NULL THEN 1 ELSE 0 END), 0)
               AS null_order_id_count,
           NVL(SUM(CASE WHEN sale_quantity IS NULL THEN 1 ELSE 0 END), 0)
               AS null_sale_count_count,
           NVL(SUM(CASE WHEN sale_quantity < 0 THEN 1 ELSE 0 END), 0)
               AS negative_sale_count_count
    FROM item_source
),
relation_observation AS (
    SELECT NVL(SUM(CASE
                   WHEN i.source_order_id IS NOT NULL AND o.source_order_id IS NOT NULL
                   THEN 1 ELSE 0
               END), 0) AS parent_order_match_count,
           NVL(SUM(CASE
                   WHEN i.source_order_id IS NOT NULL AND o.source_order_id IS NULL
                   THEN 1 ELSE 0
               END), 0) AS orphan_order_id_count,
           NVL(SUM(CASE WHEN o.parent_row_count > 1 THEN 1 ELSE 0 END), 0)
               AS ambiguous_parent_match_count,
           NVL(SUM(CASE
                   WHEN o.parent_row_count = 1 AND o.non_null_order_date_count = 1
                   THEN 1 ELSE 0
               END), 0) AS non_null_parent_order_date_count,
           MIN(CASE
                   WHEN o.parent_row_count = 1 AND o.non_null_order_date_count = 1
                   THEN o.min_order_date
               END) AS min_parent_order_date,
           MAX(CASE
                   WHEN o.parent_row_count = 1 AND o.non_null_order_date_count = 1
                   THEN o.max_order_date
               END) AS max_parent_order_date
    FROM item_source i
    LEFT JOIN parent_orders o ON o.source_order_id = i.source_order_id
)
SELECT item.row_count,
       item.distinct_order_item_id_count,
       item.null_order_item_id_count,
       item.duplicate_order_item_id_count,
       item.null_order_id_count,
       relation.parent_order_match_count,
       relation.orphan_order_id_count,
       relation.ambiguous_parent_match_count,
       relation.non_null_parent_order_date_count,
       relation.min_parent_order_date,
       relation.max_parent_order_date,
       item.null_sale_count_count,
       item.negative_sale_count_count,
       MAX(item_schema.schema_descriptor) AS item_schema_descriptor,
       MAX(parent_schema.schema_descriptor) AS parent_order_schema_descriptor
FROM item_observation item
CROSS JOIN relation_observation relation
CROSS JOIN (
    SELECT LISTAGG(
        TO_CHAR(COLUMN_ID, 'TM9') || CHR(31) ||
        COLUMN_NAME || CHR(31) ||
        DATA_TYPE || CHR(31) ||
        TO_CHAR(DATA_LENGTH, 'TM9') || CHR(31) ||
        NVL(TO_CHAR(DATA_PRECISION, 'TM9'), '~') || CHR(31) ||
        NVL(TO_CHAR(DATA_SCALE, 'TM9'), '~') || CHR(31) ||
        NULLABLE,
        CHR(30)
    ) WITHIN GROUP (ORDER BY COLUMN_ID) AS schema_descriptor
    FROM ALL_TAB_COLUMNS
    WHERE OWNER = 'DISSUSER'
      AND TABLE_NAME = 'OR_ORDERPRODUCT'
) item_schema
CROSS JOIN (
    SELECT LISTAGG(
        TO_CHAR(COLUMN_ID, 'TM9') || CHR(31) ||
        COLUMN_NAME || CHR(31) ||
        DATA_TYPE || CHR(31) ||
        TO_CHAR(DATA_LENGTH, 'TM9') || CHR(31) ||
        NVL(TO_CHAR(DATA_PRECISION, 'TM9'), '~') || CHR(31) ||
        NVL(TO_CHAR(DATA_SCALE, 'TM9'), '~') || CHR(31) ||
        NULLABLE,
        CHR(30)
    ) WITHIN GROUP (ORDER BY COLUMN_ID) AS schema_descriptor
    FROM ALL_TAB_COLUMNS
    WHERE OWNER = 'DISSUSER'
      AND TABLE_NAME = 'OR_ORDER'
) parent_schema
GROUP BY item.row_count,
         item.distinct_order_item_id_count,
         item.null_order_item_id_count,
         item.duplicate_order_item_id_count,
         item.null_order_id_count,
         relation.parent_order_match_count,
         relation.orphan_order_id_count,
         relation.ambiguous_parent_match_count,
         relation.non_null_parent_order_date_count,
         relation.min_parent_order_date,
         relation.max_parent_order_date,
         item.null_sale_count_count,
         item.negative_sale_count_count
""".strip()
_ORACLE_LOGISTICS_PROFILE_SQL = """
SELECT COUNT(*) AS row_count,
       COUNT(DISTINCT e.EXPRESSORDERID) AS distinct_shipment_id_count,
       SUM(CASE WHEN e.EXPRESSORDERID IS NULL THEN 1 ELSE 0 END) AS null_shipment_id_count,
       COUNT(e.EXPRESSORDERID) - COUNT(DISTINCT e.EXPRESSORDERID)
           AS duplicate_shipment_id_count,
       COUNT(CASE
           WHEN e.STATE IN (6, 7, 8) AND e.LEAVEOUTDATE IS NOT NULL
           THEN e.LEAVEOUTDATE
       END) AS non_null_leave_out_date_count,
       MIN(CASE
           WHEN e.STATE IN (6, 7, 8) AND e.LEAVEOUTDATE IS NOT NULL
           THEN e.LEAVEOUTDATE
       END) AS min_leave_out_date,
       MAX(CASE
           WHEN e.STATE IN (6, 7, 8) AND e.LEAVEOUTDATE IS NOT NULL
           THEN e.LEAVEOUTDATE
       END) AS max_leave_out_date,
       COUNT(CASE
           WHEN e.STATE IN (6, 7, 8) AND e.LEAVEOUTDATE IS NOT NULL
           THEN e.TRANSPORTTONNE
       END) AS non_null_transport_tonne_count,
       MIN(CASE
           WHEN e.STATE IN (6, 7, 8) AND e.LEAVEOUTDATE IS NOT NULL
           THEN e.TRANSPORTTONNE
       END) AS min_transport_tonne,
       MAX(CASE
           WHEN e.STATE IN (6, 7, 8) AND e.LEAVEOUTDATE IS NOT NULL
           THEN e.TRANSPORTTONNE
       END) AS max_transport_tonne,
       MAX(schema.schema_descriptor) AS schema_descriptor
FROM EXPUSER.EP_EXPRESSORDER e
CROSS JOIN (
    SELECT LISTAGG(
        TO_CHAR(COLUMN_ID, 'TM9') || CHR(31) ||
        COLUMN_NAME || CHR(31) ||
        DATA_TYPE || CHR(31) ||
        TO_CHAR(DATA_LENGTH, 'TM9') || CHR(31) ||
        NVL(TO_CHAR(DATA_PRECISION, 'TM9'), '~') || CHR(31) ||
        NVL(TO_CHAR(DATA_SCALE, 'TM9'), '~') || CHR(31) ||
        NULLABLE,
        CHR(30)
    ) WITHIN GROUP (ORDER BY COLUMN_ID) AS schema_descriptor
    FROM ALL_TAB_COLUMNS
    WHERE OWNER = 'EXPUSER'
      AND TABLE_NAME = 'EP_EXPRESSORDER'
) schema
""".strip()
ORACLE_SALES_PROFILE_SQL_TEMPLATE_HASH = sha256(
    _ORACLE_SALES_PROFILE_SQL.encode("utf-8")
).hexdigest()
ORACLE_SALES_ITEM_PROFILE_SQL_TEMPLATE_HASH = sha256(
    _ORACLE_SALES_ITEM_PROFILE_SQL.encode("utf-8")
).hexdigest()
ORACLE_LOGISTICS_PROFILE_SQL_TEMPLATE_HASH = sha256(
    _ORACLE_LOGISTICS_PROFILE_SQL.encode("utf-8")
).hexdigest()


@dataclass(frozen=True)
class AnalyticsQueryParameter:
    """Logical parameter declaration; never a physical predicate fragment."""

    name: str
    value_type: str
    required: bool = True


@dataclass(frozen=True)
class GovernedAnalyticsQueryCatalogItem:
    """Safe public descriptor for one Execution-owned catalog entry.

    The actual SQL is deliberately stored only in ``QueryCatalog``'s private
    execution-template map. This value may be logged or projected to a planner
    without exposing Oracle identifiers.
    """

    id: str
    query_version: str
    capability_id: str
    authorized_source_id: str
    metric_ids: tuple[str, ...]
    dimension_ids: tuple[str, ...]
    time_role_id: str
    status_policy_refs: tuple[str, ...]
    included_statuses: tuple[int, ...]
    separately_reported_statuses: tuple[int, ...]
    separate_status_result_fields: tuple[str, ...]
    fact_grain: str
    dedupe_key_refs: tuple[str, ...]
    parameters: tuple[AnalyticsQueryParameter, ...]
    result_fields: tuple[str, ...]
    source_binding_ref: VersionedArtifactRefV1
    data_profile_ref: VersionedArtifactRefV1
    scope_grant_ref: ScopeGrantRef
    row_policy_refs: tuple[str, ...]
    field_policy_refs: tuple[str, ...]
    budget: QueryExecutionBudgetV1
    limitation_codes: tuple[str, ...]
    sql_template_hash: str


@dataclass(frozen=True)
class QueryCatalogItem:
    id: str
    query_type: DbQueryType
    db_slot: str
    description: str
    required_slots: tuple[str, ...]
    optional_slots: tuple[str, ...]
    roles: tuple[str, ...]
    max_rows: int
    sql: str
    result_fields: tuple[str, ...]
    sensitive_fields: tuple[str, ...]
    row_filters: dict[str, str]
    role_fields: dict[str, tuple[str, ...]]
    enum_labels: dict[str, dict[str, str]]
    presentation_title: str
    field_labels: dict[str, str]
    field_formats: dict[str, str]
    timeout_ms: int = DEFAULT_LOOKUP_QUERY_TIMEOUT_MS
    byte_budget: int = DEFAULT_LOOKUP_QUERY_BYTE_BUDGET

    def __post_init__(self) -> None:
        for field_name, value in (
            ("timeout_ms", self.timeout_ms),
            ("byte_budget", self.byte_budget),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"lookup query {field_name} must be a positive integer")


class QueryCatalog:
    def __init__(
        self,
        items: list[QueryCatalogItem],
        *,
        analytics_items: tuple[GovernedAnalyticsQueryCatalogItem, ...] = (),
        analytics_sql_templates: dict[str, str] | None = None,
        analytics_execution_db_slots: dict[str, str] | None = None,
        analytics_execution_result_maps: dict[str, tuple[tuple[str, str], ...]] | None = None,
    ) -> None:
        self._items = items
        item_ids = tuple(item.id for item in items)
        if len(item_ids) != len(set(item_ids)):
            raise ValueError("lookup query IDs must be unique")
        analytics_ids = tuple(item.id for item in analytics_items)
        if len(analytics_ids) != len(set(analytics_ids)):
            raise ValueError("analytics query IDs must be unique")
        if set(item_ids) & set(analytics_ids):
            raise ValueError("lookup and analytics query IDs must not overlap")
        self._analytics_items = {item.id: item for item in analytics_items}
        self._analytics_sql_templates = dict(analytics_sql_templates or {})
        self._analytics_execution_db_slots = dict(analytics_execution_db_slots or {})
        self._analytics_execution_result_maps = dict(analytics_execution_result_maps or {})
        if set(self._analytics_sql_templates) != set(self._analytics_items):
            raise ValueError("analytics descriptors and execution templates must match")
        if set(self._analytics_execution_db_slots) != set(self._analytics_items):
            raise ValueError("analytics descriptors and execution DB slots must match")
        if set(self._analytics_execution_result_maps) != set(self._analytics_items):
            raise ValueError("analytics descriptors and execution result maps must match")
        if any(not slot.strip() for slot in self._analytics_execution_db_slots.values()):
            raise ValueError("analytics execution DB slots must be non-empty")
        for query_id, item in self._analytics_items.items():
            _validate_analytics_execution_result_map(
                item,
                self._analytics_sql_templates[query_id],
                self._analytics_execution_result_maps[query_id],
            )

    def match(self, slots: DbSlots) -> QueryCatalogItem | None:
        for item in self._items:
            if item.query_type == slots.query_type:
                return item
        return None

    def all(self) -> list[QueryCatalogItem]:
        return list(self._items)

    def resolve(self, query_id: str) -> QueryCatalogItem:
        for item in self._items:
            if item.id == query_id:
                return item
        raise ValueError("lookup query is not registered")

    def analytics_all(self) -> tuple[GovernedAnalyticsQueryCatalogItem, ...]:
        return tuple(self._analytics_items[key] for key in sorted(self._analytics_items))

    def resolve_analytics(self, query_id: str) -> GovernedAnalyticsQueryCatalogItem:
        try:
            return self._analytics_items[query_id]
        except KeyError as exc:
            raise ValueError("analytics query is not registered") from exc

    def require_analytics_result_fields(
        self,
        query_id: str,
        requested_fields: Iterable[str],
    ) -> tuple[str, ...]:
        item = self.resolve_analytics(query_id)
        fields = tuple(requested_fields)
        if not fields or len(fields) != len(set(fields)):
            raise ValueError("analytics result fields must be non-empty and unique")
        if not set(fields) <= set(item.result_fields):
            raise ValueError("analytics result field is not registered")
        return fields

    def require_analytics_metric_ids(
        self,
        query_id: str,
        requested_metric_ids: Iterable[str],
    ) -> tuple[str, ...]:
        item = self.resolve_analytics(query_id)
        metric_ids = tuple(requested_metric_ids)
        if not metric_ids or len(metric_ids) != len(set(metric_ids)):
            raise ValueError("analytics metric IDs must be non-empty and unique")
        if not set(metric_ids) <= set(item.metric_ids):
            raise ValueError("analytics metric ID is not registered")
        return metric_ids

    def require_analytics_parameter_names(
        self,
        query_id: str,
        parameter_names: Iterable[str],
    ) -> tuple[str, ...]:
        item = self.resolve_analytics(query_id)
        names = tuple(parameter_names)
        expected = tuple(parameter.name for parameter in item.parameters if parameter.required)
        if names != expected:
            raise ValueError("analytics parameters must exactly match the registered schema")
        return names

    def execution_sql_template(self, query_id: str) -> str:
        """Execution-only access to a fixed server-owned SQL template."""

        self.resolve_analytics(query_id)
        return self._analytics_sql_templates[query_id]

    def execution_db_slot(self, query_id: str) -> str:
        """Execution-only server-owned route for a registered analytics query."""

        self.resolve_analytics(query_id)
        return self._analytics_execution_db_slots[query_id]

    def execution_result_aliases(self, query_id: str) -> tuple[str, ...]:
        """Return fixed Oracle-safe aliases for Execution/driver verification only."""

        item = self.resolve_analytics(query_id)
        result_map = self._analytics_execution_result_maps[query_id]
        _validate_analytics_execution_result_map(
            item,
            self._analytics_sql_templates[query_id],
            result_map,
        )
        return tuple(alias for _, alias in result_map)


def build_query_catalog(config: AppConfig | None = None) -> QueryCatalog:
    source = config or get_app_config()
    items = [_item_from_config(item, source) for item in source.governed_query.catalog]
    return QueryCatalog(items)


def build_oracle_sales_profile_query_catalog() -> QueryCatalog:
    """Return the fixed aggregate-only bootstrap query in the same catalog type."""

    _validate_oracle_sales_profile_sql(_ORACLE_SALES_PROFILE_SQL)
    item = QueryCatalogItem(
        id=ORACLE_SALES_PROFILE_QUERY_ID,
        query_type="unknown",
        db_slot=_P0_SALES_EXECUTION_DB_SLOT,
        description="Observe aggregate OR sales profile quality without detail rows.",
        required_slots=(),
        optional_slots=(),
        roles=("system",),
        max_rows=1,
        sql=_ORACLE_SALES_PROFILE_SQL,
        result_fields=ORACLE_SALES_PROFILE_RESULT_FIELDS,
        sensitive_fields=(),
        row_filters={},
        role_fields={},
        enum_labels={},
        presentation_title="",
        field_labels={},
        field_formats={},
        timeout_ms=DEFAULT_LOOKUP_QUERY_TIMEOUT_MS,
        byte_budget=DEFAULT_LOOKUP_QUERY_BYTE_BUDGET,
    )
    return QueryCatalog([item])


def build_oracle_sales_item_profile_query_catalog() -> QueryCatalog:
    """Return the aggregate-only OR order-item candidate observation query."""

    _validate_oracle_sales_item_profile_sql(_ORACLE_SALES_ITEM_PROFILE_SQL)
    item = QueryCatalogItem(
        id=ORACLE_SALES_ITEM_PROFILE_QUERY_ID,
        query_type="unknown",
        db_slot=_P0_SALES_EXECUTION_DB_SLOT,
        description=(
            "Observe aggregate OR sales-order-item quality without publishing a DataProfile."
        ),
        required_slots=(),
        optional_slots=(),
        roles=("system",),
        max_rows=1,
        sql=_ORACLE_SALES_ITEM_PROFILE_SQL,
        result_fields=ORACLE_SALES_ITEM_PROFILE_RESULT_FIELDS,
        sensitive_fields=(),
        row_filters={},
        role_fields={},
        enum_labels={},
        presentation_title="",
        field_labels={},
        field_formats={},
        timeout_ms=15_000,
        byte_budget=DEFAULT_LOOKUP_QUERY_BYTE_BUDGET,
    )
    return QueryCatalog([item])


def build_oracle_logistics_profile_query_catalog() -> QueryCatalog:
    """Return the aggregate-only EP logistics profile bootstrap query."""

    _validate_oracle_logistics_profile_sql(_ORACLE_LOGISTICS_PROFILE_SQL)
    item = QueryCatalogItem(
        id=ORACLE_LOGISTICS_PROFILE_QUERY_ID,
        query_type="unknown",
        db_slot=_DA7A_LOGISTICS_EXECUTION_DB_SLOT,
        description=(
            "Observe aggregate EP logistics profile quality without shipment detail rows."
        ),
        required_slots=(),
        optional_slots=(),
        roles=("system",),
        max_rows=1,
        sql=_ORACLE_LOGISTICS_PROFILE_SQL,
        result_fields=ORACLE_LOGISTICS_PROFILE_RESULT_FIELDS,
        sensitive_fields=(),
        row_filters={},
        role_fields={},
        enum_labels={},
        presentation_title="",
        field_labels={},
        field_formats={},
        timeout_ms=15_000,
        byte_budget=DEFAULT_LOOKUP_QUERY_BYTE_BUDGET,
    )
    return QueryCatalog([item])


def build_p0_sales_analytics_catalog(
    *,
    profile: SingleSourceDataProfileV1,
    grant: AuthorizedScopeGrant,
) -> QueryCatalog:
    """Publish the P0 OR_ORDER entry from resolved profile and scope artifacts.

    This is a pure catalog factory. It performs no database access and is not
    connected to the runtime container in this batch.
    """

    resolved_profile = SingleSourceDataProfileV1.model_validate(profile.model_dump())
    _require_p0_sales_profile(resolved_profile)
    _require_p0_sales_scope(grant, resolved_profile)
    binding = P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2.publish(
        profile=resolved_profile,
        status="enabled",
    )
    if P0_SALES_DIMENSION_IDS != P0_FIRST_SLICE_DIMENSION_IDS:
        raise ValueError("P0 catalog dimensions must match the canonical registry slice")
    if SALES_ORDER_METRIC_VALIDITY_V1.included_statuses != (
        4,
        5,
    ) or SALES_ORDER_METRIC_VALIDITY_V1.separately_reported_statuses != (7,):
        raise ValueError("P0 catalog status buckets must match the canonical registry policy")
    if (
        LOCKED_SALES_ORDER_ONLY_V1.included_statuses != (7,)
        or LOCKED_SALES_ORDER_ONLY_V1.separately_reported_statuses
        or set(P0_SALES_LOCKED_RESULT_FIELDS) != set(P0_SALES_LOCKED_COMPANION_METRIC_IDS)
        or P0_SALES_RESULT_FIELDS != ("period_month", *P0_SALES_METRIC_IDS)
    ):
        raise ValueError("P0 locked companion metrics must close the locked-only policy")
    _validate_p0_sales_sql(
        _P0_SALES_MONTHLY_SQL,
        row_limit=120,
        execution_aliases=tuple(alias for _, alias in _P0_SALES_EXECUTION_RESULT_MAP),
    )
    item = GovernedAnalyticsQueryCatalogItem(
        id=P0_SALES_MONTHLY_QUERY_ID,
        query_version=P0_SALES_MONTHLY_QUERY_VERSION,
        capability_id="descriptive_analytics",
        authorized_source_id=P0_SALES_SOURCE_ID,
        metric_ids=P0_SALES_METRIC_IDS,
        dimension_ids=P0_SALES_DIMENSION_IDS,
        time_role_id="sales_order_period",
        status_policy_refs=(
            "sales_order_metric_validity.v1",
            "locked_sales_order_only.v1",
        ),
        included_statuses=(4, 5),
        separately_reported_statuses=(7,),
        separate_status_result_fields=P0_SALES_LOCKED_RESULT_FIELDS,
        fact_grain="sales_order_head",
        dedupe_key_refs=("source_order_id",),
        parameters=(
            AnalyticsQueryParameter(name="period_start", value_type="date"),
            AnalyticsQueryParameter(name="period_end_exclusive", value_type="date"),
        ),
        result_fields=P0_SALES_RESULT_FIELDS,
        source_binding_ref=binding.to_ref(),
        data_profile_ref=resolved_profile.to_ref(),
        scope_grant_ref=grant.to_execution_ref(),
        row_policy_refs=grant.row_policy_refs,
        field_policy_refs=grant.field_policy_refs,
        budget=QueryExecutionBudgetV1(
            timeout_ms=15_000,
            row_limit=120,
            byte_budget=1_048_576,
        ),
        limitation_codes=(SOURCE_CURRENCY_UNCONFIRMED_LIMITATION,),
        sql_template_hash=sha256(_P0_SALES_MONTHLY_SQL.encode("utf-8")).hexdigest(),
    )
    return QueryCatalog(
        [],
        analytics_items=(item,),
        analytics_sql_templates={item.id: _P0_SALES_MONTHLY_SQL},
        analytics_execution_db_slots={item.id: _P0_SALES_EXECUTION_DB_SLOT},
        analytics_execution_result_maps={item.id: _P0_SALES_EXECUTION_RESULT_MAP},
    )


def build_da7a_logistics_analytics_catalog(
    *,
    profile: SingleSourceDataProfileV1,
    data_quality_gate: SalesLogisticsDataQualityGateV1,
    grant: AuthorizedScopeGrant,
) -> QueryCatalog:
    """Publish the bounded monthly actual-outbound logistics catalog entry.

    This factory is intentionally not connected to runtime composition. A
    caller must first resolve a self-verifying EP logistics DataProfile, its
    exact accepted quality gate, and an exact ScopeGrant; the factory then
    publishes the existing reviewed SourceBinding template without introducing
    a second source model. Runtime QuerySpec still retains the gate reference.
    """

    resolved_profile = SingleSourceDataProfileV1.model_validate(profile.model_dump())
    resolved_gate = SalesLogisticsDataQualityGateV1.model_validate(
        data_quality_gate.model_dump(mode="json", round_trip=True)
    )
    _require_da7a_logistics_profile(resolved_profile)
    resolved_gate.require_query_scope(
        data_profile_refs=(resolved_profile.to_ref(),),
        fact_grain="logistics_shipment",
        dedupe_key_ids=("source_shipment_id",),
    )
    _require_da7a_logistics_scope(grant, resolved_profile)
    binding = P0_EP_EXPRESSORDER_SOURCE_BINDING_TEMPLATE_V2.publish(
        profile=resolved_profile,
        status="enabled",
    )
    DELIVERY_QUANTITY_TOTAL_V1.require_production_ready()
    if (
        DELIVERY_QUANTITY_TOTAL_V1.fact_grain != "logistics_shipment"
        or tuple(ref.logical_field_id for ref in DELIVERY_QUANTITY_TOTAL_V1.dedupe_key_refs)
        != ("source_shipment_id",)
        or DELIVERY_QUANTITY_TOTAL_V1.time_role_id != "shipment_leave_out_period"
        or not set(DA7A_LOGISTICS_DIMENSION_IDS).issubset(
            ref.dimension_id for ref in DELIVERY_QUANTITY_TOTAL_V1.allowed_dimensions
        )
    ):
        raise ValueError("DA-7A catalog must match the governed delivery metric")
    if (
        ACTUAL_OUTBOUND_VALIDITY_V1.included_statuses != (6, 7, 8)
        or ACTUAL_OUTBOUND_VALIDITY_V1.separately_reported_statuses
        or tuple(
            field.logical_field_id for field in ACTUAL_OUTBOUND_VALIDITY_V1.required_non_null_fields
        )
        != ("leave_out_at",)
    ):
        raise ValueError("DA-7A status policy must match actual outbound semantics")
    _validate_da7a_logistics_sql(
        _DA7A_LOGISTICS_MONTHLY_SQL,
        row_limit=120,
        execution_aliases=tuple(alias for _, alias in _DA7A_LOGISTICS_EXECUTION_RESULT_MAP),
    )
    item = GovernedAnalyticsQueryCatalogItem(
        id=DA7A_LOGISTICS_MONTHLY_QUERY_ID,
        query_version=DA7A_LOGISTICS_MONTHLY_QUERY_VERSION,
        capability_id="descriptive_analytics",
        authorized_source_id=DA7A_LOGISTICS_SOURCE_ID,
        metric_ids=DA7A_LOGISTICS_METRIC_IDS,
        dimension_ids=DA7A_LOGISTICS_DIMENSION_IDS,
        time_role_id="shipment_leave_out_period",
        status_policy_refs=("actual_outbound_delivery_validity.v1",),
        included_statuses=(6, 7, 8),
        separately_reported_statuses=(),
        separate_status_result_fields=(),
        fact_grain="logistics_shipment",
        dedupe_key_refs=("source_shipment_id",),
        parameters=(
            AnalyticsQueryParameter(name="period_start", value_type="date"),
            AnalyticsQueryParameter(name="period_end_exclusive", value_type="date"),
        ),
        result_fields=DA7A_LOGISTICS_RESULT_FIELDS,
        source_binding_ref=binding.to_ref(),
        data_profile_ref=resolved_profile.to_ref(),
        scope_grant_ref=grant.to_execution_ref(),
        row_policy_refs=grant.row_policy_refs,
        field_policy_refs=grant.field_policy_refs,
        budget=QueryExecutionBudgetV1(
            timeout_ms=15_000,
            row_limit=120,
            byte_budget=1_048_576,
        ),
        limitation_codes=(),
        sql_template_hash=sha256(_DA7A_LOGISTICS_MONTHLY_SQL.encode("utf-8")).hexdigest(),
    )
    return QueryCatalog(
        [],
        analytics_items=(item,),
        analytics_sql_templates={item.id: _DA7A_LOGISTICS_MONTHLY_SQL},
        analytics_execution_db_slots={item.id: _DA7A_LOGISTICS_EXECUTION_DB_SLOT},
        analytics_execution_result_maps={item.id: _DA7A_LOGISTICS_EXECUTION_RESULT_MAP},
    )


def build_lf_acceptance_analytics_catalog(
    *,
    sales_profile: SingleSourceDataProfileV1,
    logistics_profile: SingleSourceDataProfileV1,
    sales_data_quality_gate: SalesLogisticsDataQualityGateV1,
    logistics_data_quality_gate: SalesLogisticsDataQualityGateV1,
    sales_grant: AuthorizedScopeGrant,
    logistics_grant: AuthorizedScopeGrant,
) -> QueryCatalog:
    """Publish exactly the five owner-approved LF acceptance queries.

    This is an isolated catalog factory.  It validates already-published
    Profile/Gate/Scope artifacts and publishes the existing LF binding
    templates, but it does not connect the catalog to Chat or the runtime
    container.
    """

    resolved_sales_profile = SingleSourceDataProfileV1.model_validate(
        sales_profile.model_dump(mode="json", round_trip=True)
    )
    resolved_logistics_profile = SingleSourceDataProfileV1.model_validate(
        logistics_profile.model_dump(mode="json", round_trip=True)
    )
    resolved_sales_gate = SalesLogisticsDataQualityGateV1.model_validate(
        sales_data_quality_gate.model_dump(mode="json", round_trip=True)
    )
    resolved_logistics_gate = SalesLogisticsDataQualityGateV1.model_validate(
        logistics_data_quality_gate.model_dump(mode="json", round_trip=True)
    )

    _require_lf_acceptance_profile(
        resolved_sales_profile,
        source_id=LF_SALES_SOURCE_ID,
        source_role="sales",
        binding_version=LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2.binding_version,
        time_role_id="sales_order_period",
    )
    _require_lf_acceptance_profile(
        resolved_logistics_profile,
        source_id=LF_LOGISTICS_SOURCE_ID,
        source_role="logistics",
        binding_version=LF_LOGISTICS_SHIPMENT_SOURCE_BINDING_TEMPLATE_V2.binding_version,
        time_role_id="shipment_leave_out_period",
    )
    resolved_sales_gate.require_query_scope(
        data_profile_refs=(resolved_sales_profile.to_ref(),),
        fact_grain="sales_order_head",
        dedupe_key_ids=("source_order_id",),
    )
    resolved_logistics_gate.require_query_scope(
        data_profile_refs=(resolved_logistics_profile.to_ref(),),
        fact_grain="logistics_shipment",
        dedupe_key_ids=("source_shipment_id",),
    )
    _require_lf_acceptance_scope(
        sales_grant,
        profile=resolved_sales_profile,
        source_id=LF_SALES_SOURCE_ID,
    )
    _require_lf_acceptance_scope(
        logistics_grant,
        profile=resolved_logistics_profile,
        source_id=LF_LOGISTICS_SOURCE_ID,
    )

    sales_binding = LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2.publish(
        profile=resolved_sales_profile,
        status="enabled",
    )
    logistics_binding = LF_LOGISTICS_SHIPMENT_SOURCE_BINDING_TEMPLATE_V2.publish(
        profile=resolved_logistics_profile,
        status="enabled",
    )
    sql_templates = {**_LF_SALES_SQL_TEMPLATES, **_LF_LOGISTICS_SQL_TEMPLATES}
    if tuple(sql_templates) != LF_ACCEPTANCE_QUERY_IDS:
        raise ValueError("LF acceptance catalog must publish exactly the approved five IDs")

    metric_by_query = {
        "sales_order_count_by_month": "sales_order_count",
        "sales_amount_total_by_month": "sales_amount_total",
        "sales_actual_payable_by_month": "sales_actual_payable_total",
        "shipment_count_by_outbound_month": "shipment_count",
        "delivery_quantity_total_by_outbound_month": "delivery_quantity_total",
    }
    items: list[GovernedAnalyticsQueryCatalogItem] = []
    db_slots: dict[str, str] = {}
    result_maps: dict[str, tuple[tuple[str, str], ...]] = {}
    for query_id in LF_ACCEPTANCE_QUERY_IDS:
        is_sales = query_id in _LF_SALES_QUERY_IDS
        sql = sql_templates[query_id]
        _validate_lf_acceptance_sql(query_id, sql, row_limit=120)
        grant = sales_grant if is_sales else logistics_grant
        profile = resolved_sales_profile if is_sales else resolved_logistics_profile
        binding = sales_binding if is_sales else logistics_binding
        metric_id = metric_by_query[query_id]
        item = GovernedAnalyticsQueryCatalogItem(
            id=query_id,
            query_version=LF_ACCEPTANCE_QUERY_VERSION,
            capability_id="descriptive_analytics",
            authorized_source_id=(LF_SALES_SOURCE_ID if is_sales else LF_LOGISTICS_SOURCE_ID),
            metric_ids=(metric_id,),
            dimension_ids=("sales_month" if is_sales else "shipment_leave_out_month",),
            time_role_id=("sales_order_period" if is_sales else "shipment_leave_out_period"),
            status_policy_refs=(
                "sales_order_metric_validity.v1"
                if is_sales
                else "actual_outbound_delivery_validity.v1",
            ),
            included_statuses=((4, 5) if is_sales else (6, 7, 8)),
            separately_reported_statuses=(),
            separate_status_result_fields=(),
            fact_grain=("sales_order_head" if is_sales else "logistics_shipment"),
            dedupe_key_refs=(("source_order_id",) if is_sales else ("source_shipment_id",)),
            parameters=tuple(
                AnalyticsQueryParameter(name=name, value_type="date")
                for name in LF_ACCEPTANCE_PARAMETER_NAMES
            ),
            result_fields=LF_ACCEPTANCE_RESULT_FIELDS,
            source_binding_ref=binding.to_ref(),
            data_profile_ref=profile.to_ref(),
            scope_grant_ref=grant.to_execution_ref(),
            row_policy_refs=grant.row_policy_refs,
            field_policy_refs=grant.field_policy_refs,
            budget=QueryExecutionBudgetV1(
                timeout_ms=15_000,
                row_limit=120,
                byte_budget=1_048_576,
            ),
            limitation_codes=lf_governed_metric_by_id(metric_id).limitation_codes,
            sql_template_hash=sha256(sql.encode("utf-8")).hexdigest(),
        )
        items.append(item)
        db_slots[query_id] = (
            _LF_SALES_EXECUTION_DB_SLOT if is_sales else _LF_LOGISTICS_EXECUTION_DB_SLOT
        )
        result_maps[query_id] = LF_ACCEPTANCE_EXECUTION_RESULT_MAP

    return QueryCatalog(
        [],
        analytics_items=tuple(items),
        analytics_sql_templates=sql_templates,
        analytics_execution_db_slots=db_slots,
        analytics_execution_result_maps=result_maps,
    )


def build_lf_request_analytics_catalog(
    *,
    query_id: str,
    profile: SingleSourceDataProfileV1,
    data_quality_gate: SalesLogisticsDataQualityGateV1,
    grant: AuthorizedScopeGrant,
) -> QueryCatalog:
    """Bind one approved LF catalog item to one request-local ScopeGrant.

    The server-owned SQL remains one of the same five immutable templates.  A
    request catalog contains only the selected item because a ScopeGrant is
    source-specific and must never be copied onto items for the other source.
    """

    if query_id not in LF_ACCEPTANCE_QUERY_IDS:
        raise ValueError("LF request catalog accepts only the approved five IDs")
    is_sales = query_id in _LF_SALES_QUERY_IDS
    expected_source = LF_SALES_SOURCE_ID if is_sales else LF_LOGISTICS_SOURCE_ID
    expected_role = "sales" if is_sales else "logistics"
    expected_binding = (
        LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2
        if is_sales
        else LF_LOGISTICS_SHIPMENT_SOURCE_BINDING_TEMPLATE_V2
    )
    time_role_id = "sales_order_period" if is_sales else "shipment_leave_out_period"
    fact_grain = "sales_order_head" if is_sales else "logistics_shipment"
    dedupe_key_refs = ("source_order_id",) if is_sales else ("source_shipment_id",)
    resolved_profile = SingleSourceDataProfileV1.model_validate(
        profile.model_dump(mode="json", round_trip=True)
    )
    resolved_gate = SalesLogisticsDataQualityGateV1.model_validate(
        data_quality_gate.model_dump(mode="json", round_trip=True)
    )
    _require_lf_acceptance_profile(
        resolved_profile,
        source_id=expected_source,
        source_role=expected_role,
        binding_version=expected_binding.binding_version,
        time_role_id=time_role_id,
    )
    resolved_gate.require_query_scope(
        data_profile_refs=(resolved_profile.to_ref(),),
        fact_grain=fact_grain,
        dedupe_key_ids=dedupe_key_refs,
    )
    _require_lf_acceptance_scope(grant, profile=resolved_profile, source_id=expected_source)
    binding = expected_binding.publish(profile=resolved_profile, status="enabled")
    sql = {**_LF_SALES_SQL_TEMPLATES, **_LF_LOGISTICS_SQL_TEMPLATES}[query_id]
    _validate_lf_acceptance_sql(query_id, sql, row_limit=120)
    metric_id = {
        "sales_order_count_by_month": "sales_order_count",
        "sales_amount_total_by_month": "sales_amount_total",
        "sales_actual_payable_by_month": "sales_actual_payable_total",
        "shipment_count_by_outbound_month": "shipment_count",
        "delivery_quantity_total_by_outbound_month": "delivery_quantity_total",
    }[query_id]
    item = GovernedAnalyticsQueryCatalogItem(
        id=query_id,
        query_version=LF_ACCEPTANCE_QUERY_VERSION,
        capability_id="descriptive_analytics",
        authorized_source_id=expected_source,
        metric_ids=(metric_id,),
        dimension_ids=("sales_month" if is_sales else "shipment_leave_out_month",),
        time_role_id=time_role_id,
        status_policy_refs=(
            "sales_order_metric_validity.v1"
            if is_sales
            else "actual_outbound_delivery_validity.v1",
        ),
        included_statuses=((4, 5) if is_sales else (6, 7, 8)),
        separately_reported_statuses=(),
        separate_status_result_fields=(),
        fact_grain=fact_grain,
        dedupe_key_refs=dedupe_key_refs,
        parameters=tuple(
            AnalyticsQueryParameter(name=name, value_type="date")
            for name in LF_ACCEPTANCE_PARAMETER_NAMES
        ),
        result_fields=LF_ACCEPTANCE_RESULT_FIELDS,
        source_binding_ref=binding.to_ref(),
        data_profile_ref=resolved_profile.to_ref(),
        scope_grant_ref=grant.to_execution_ref(),
        row_policy_refs=grant.row_policy_refs,
        field_policy_refs=grant.field_policy_refs,
        budget=QueryExecutionBudgetV1(timeout_ms=15_000, row_limit=120, byte_budget=1_048_576),
        limitation_codes=lf_governed_metric_by_id(metric_id).limitation_codes,
        sql_template_hash=sha256(sql.encode("utf-8")).hexdigest(),
    )
    return QueryCatalog(
        [],
        analytics_items=(item,),
        analytics_sql_templates={query_id: sql},
        analytics_execution_db_slots={
            query_id: _LF_SALES_EXECUTION_DB_SLOT if is_sales else _LF_LOGISTICS_EXECUTION_DB_SLOT
        },
        analytics_execution_result_maps={query_id: LF_ACCEPTANCE_EXECUTION_RESULT_MAP},
    )


def lf_acceptance_execution_shape(query_id: str) -> tuple[str, str]:
    """Return only the server-owned SQL template and DB slot for Oracle defense."""

    templates = {**_LF_SALES_SQL_TEMPLATES, **_LF_LOGISTICS_SQL_TEMPLATES}
    if query_id not in LF_ACCEPTANCE_QUERY_IDS:
        raise ValueError("query is not an approved LF catalog item")
    return (
        templates[query_id],
        _LF_SALES_EXECUTION_DB_SLOT
        if query_id in _LF_SALES_QUERY_IDS
        else _LF_LOGISTICS_EXECUTION_DB_SLOT,
    )


def _require_lf_acceptance_profile(
    profile: SingleSourceDataProfileV1,
    *,
    source_id: str,
    source_role: str,
    binding_version: str,
    time_role_id: str,
) -> None:
    if (
        profile.profile_family != LF_ACCEPTANCE_PROFILE_FAMILY
        or profile.source_system != source_id
        or profile.source_role != source_role
        or profile.source_binding_version != binding_version
        or profile.row_count == 0
    ):
        raise ValueError("LF acceptance catalog requires the exact accepted source profile")
    period = next((item for item in profile.date_ranges if item.time_role_id == time_role_id), None)
    if period is None or period.non_null_row_count == 0 or period.range_end != profile.data_as_of:
        raise ValueError("LF acceptance profile must close its governed period to data_as_of")


def _require_lf_acceptance_scope(
    grant: AuthorizedScopeGrant,
    *,
    profile: SingleSourceDataProfileV1,
    source_id: str,
) -> None:
    if grant.scope_outcome == "denied" or grant.workspace not in {"business", "hybrid"}:
        raise ValueError("LF acceptance analytics requires an authorized business scope")
    if LF_ANALYTICS_GOAL_TYPES.isdisjoint(grant.authorized_goal_types):
        raise ValueError("LF acceptance descriptive-analysis goal is not authorized")
    if "descriptive_analytics" not in grant.authorized_capability_ids:
        raise ValueError("LF acceptance analytics capability is not authorized")
    if grant.authorized_source_ids != (source_id,):
        raise ValueError("LF acceptance ScopeGrant must authorize exactly one LF source")
    if grant.data_profile_version != profile.profile_version:
        raise ValueError("LF acceptance ScopeGrant DataProfile version mismatch")
    if grant.source_binding_version != profile.source_binding_version:
        raise ValueError("LF acceptance ScopeGrant source binding version mismatch")
    if not grant.row_policy_refs or not grant.field_policy_refs:
        raise ValueError("LF acceptance analytics requires row and field policy refs")


def _validate_lf_acceptance_sql(query_id: str, sql: str, *, row_limit: int) -> None:
    expected_templates = {**_LF_SALES_SQL_TEMPLATES, **_LF_LOGISTICS_SQL_TEMPLATES}
    expected = expected_templates.get(query_id)
    if expected is None or sql != expected:
        raise ValueError("LF acceptance SQL must match an exact fixed catalog template")
    normalized = " ".join(sql.upper().split())
    forbidden_fragments = (
        "ROW_NUMBER",
        "SUM(DISTINCT",
        "MAX(",
        "MIN(",
        "FETCH FIRST",
        " DEFAULT NULL ON CONVERSION ERROR",
        "VALIDATE_CONVERSION",
    )
    if (
        any(fragment in normalized for fragment in forbidden_fragments)
        or re.search(r"\bLIMIT\b", normalized) is not None
        or ";" in sql
        or _FORBIDDEN_SQL_RE.search(sql)
    ):
        raise ValueError("LF acceptance SQL contains an unapproved construct")
    if (
        normalized.count(":PERIOD_START") != 1
        or normalized.count(":PERIOD_END_EXCLUSIVE") != 1
        or normalized.count("ROWNUM") != 1
        or not normalized.endswith(f") WHERE ROWNUM <= {row_limit}")
        or not normalized.startswith("WITH ")
        or "SELECT LF_MONTH AS LF_MONTH, LF_VALUE AS LF_VALUE FROM (" not in normalized
    ):
        raise ValueError("LF acceptance SQL parameter or outer row-cap shape is invalid")
    distinct_position = normalized.index("SELECT DISTINCT")
    count_position = normalized.index(
        "GROUP BY ORDER_NUM" if query_id in _LF_SALES_QUERY_IDS else "GROUP BY EXPRESS_NUM"
    )
    conflict_filter_position = normalized.index("VARIANT_COUNT = 1")
    monthly_group_position = normalized.rfind(
        "GROUP BY TRUNC(ORDER_DATE, 'MM')"
        if query_id in _LF_SALES_QUERY_IDS
        else "GROUP BY TRUNC(OUTBOUND_DATE, 'MM')"
    )
    monthly_order_position = normalized.rfind(
        "ORDER BY TRUNC(ORDER_DATE, 'MM')"
        if query_id in _LF_SALES_QUERY_IDS
        else "ORDER BY TRUNC(OUTBOUND_DATE, 'MM')"
    )
    if not (
        distinct_position
        < count_position
        < conflict_filter_position
        < monthly_group_position
        < monthly_order_position
    ):
        raise ValueError("LF acceptance SQL must exclude conflicts before monthly aggregation")
    if query_id in _LF_SALES_QUERY_IDS:
        required = (
            "FROM DISSUSER.LF_CESHI S",
            "S.ORDER_NUM",
            "S.ORDER_DATE",
            "S.ORDER_TYPE",
            "S.STATE_NAME",
            "S.BUY_COMPANY_NAME",
            "S.TOTAL_AMOUNT",
            "S.REAL_TOTAL_PRICE",
            "JOIN VARIANT_COUNTS V ON V.ORDER_NUM = H.ORDER_NUM",
            "STATE_NAME IN ('已定流向', '已完结')",
        )
        if any(fragment not in normalized for fragment in required):
            raise ValueError("LF sales SQL does not close the approved header-variant semantics")
        if "EP_EXPRESSORDER" in normalized or "EXPUSER." in normalized:
            raise ValueError("LF sales SQL exceeds the exact source scope")
    else:
        required = (
            "FROM EXPUSER.LF_CESHI L",
            "L.EXPRESS_NUM",
            "L.ORDER_NUM",
            "L.TRANSPORT_TONNE",
            "L.LEAVE_OUT_DATE",
            "L.EXP_COMPANY",
            "L.EXP_FREIGHT",
            "L.STATE_NAME",
            "JOIN VARIANT_COUNTS V ON V.EXPRESS_NUM = S.EXPRESS_NUM",
            "WHEN '运输中' THEN 6",
            "WHEN '已送达' THEN 7",
            "WHEN '已完结' THEN 8",
            "STATE_CODE IN (6, 7, 8)",
            "OUTBOUND_DATE <> DATE '1900-01-01'",
            "'YYYY-MM-DD HH24' || CHR(58) || 'MI' || CHR(58) || 'SS'",
        )
        if any(fragment not in normalized for fragment in required):
            raise ValueError("LF logistics SQL does not close the approved shipment semantics")
        if "OR_ORDER" in normalized or "DISSUSER." in normalized:
            raise ValueError("LF logistics SQL exceeds the exact source scope")

    expected_cast = (
        "CAST(COUNT(*) AS NUMBER(38,0))"
        if query_id
        in {
            "sales_order_count_by_month",
            "shipment_count_by_outbound_month",
        }
        else "CAST(SUM("
    )
    if expected_cast not in normalized or (
        expected_cast == "CAST(SUM(" and "AS NUMBER(38,4))" not in normalized
    ):
        raise ValueError("LF acceptance metric result type does not match the fixed contract")


def _require_p0_sales_profile(profile: SingleSourceDataProfileV1) -> None:
    if (
        profile.source_system != P0_SALES_SOURCE_ID
        or profile.profile_family != OR_EP_OPERATIONAL_PROFILE_FAMILY
        or profile.source_role != "sales"
        or profile.source_binding_version != P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2.binding_version
    ):
        raise ValueError("P0 analytics requires the resolved OR sales DataProfile")
    keys = {observation.semantic_key_id: observation for observation in profile.key_uniqueness}
    order_key = keys.get("source_order_id")
    if order_key is None or not order_key.is_non_null or not order_key.is_unique:
        raise ValueError("P0 analytics requires a unique, non-null source_order_id observation")
    if "sales_order_period" not in {item.time_role_id for item in profile.date_ranges}:
        raise ValueError("P0 analytics requires the sales_order_period observation")


def _require_p0_sales_scope(
    grant: AuthorizedScopeGrant,
    profile: SingleSourceDataProfileV1,
) -> None:
    if grant.scope_outcome == "denied" or grant.workspace not in {"business", "hybrid"}:
        raise ValueError("P0 analytics requires an authorized business scope")
    if "business.descriptive_analysis" not in grant.authorized_goal_types:
        raise ValueError("P0 analytics goal is not authorized")
    if "descriptive_analytics" not in grant.authorized_capability_ids:
        raise ValueError("P0 analytics capability is not authorized")
    if P0_SALES_SOURCE_ID not in grant.authorized_source_ids:
        raise ValueError("P0 OR sales source is not authorized")
    if grant.data_profile_version != profile.profile_version:
        raise ValueError("ScopeGrant DataProfile version does not match the resolved profile")
    if grant.source_binding_version != profile.source_binding_version:
        raise ValueError("ScopeGrant source binding version does not match the resolved profile")
    if not grant.row_policy_refs or not grant.field_policy_refs:
        raise ValueError("P0 analytics requires row and field policy refs")


def _require_da7a_logistics_profile(profile: SingleSourceDataProfileV1) -> None:
    if (
        profile.source_system != DA7A_LOGISTICS_SOURCE_ID
        or profile.profile_family != OR_EP_OPERATIONAL_PROFILE_FAMILY
        or profile.source_role != "logistics"
        or profile.source_binding_version
        != P0_EP_EXPRESSORDER_SOURCE_BINDING_TEMPLATE_V2.binding_version
    ):
        raise ValueError("DA-7A analytics requires the resolved EP logistics DataProfile")
    keys = {observation.semantic_key_id: observation for observation in profile.key_uniqueness}
    shipment_key = keys.get("source_shipment_id")
    if (
        shipment_key is None
        or shipment_key.observed_row_count != profile.row_count
        or shipment_key.distinct_key_count != profile.row_count
        or shipment_key.null_key_count != 0
        or shipment_key.duplicate_key_count != 0
        or not shipment_key.is_non_null
        or not shipment_key.is_unique
    ):
        raise ValueError(
            "DA-7A analytics requires a unique, non-null source_shipment_id observation"
        )
    outbound_period = next(
        (item for item in profile.date_ranges if item.time_role_id == "shipment_leave_out_period"),
        None,
    )
    if (
        outbound_period is None
        or outbound_period.non_null_row_count == 0
        or outbound_period.range_end != profile.data_as_of
    ):
        raise ValueError("DA-7A analytics requires the shipment leave-out observation")


def _require_da7a_logistics_scope(
    grant: AuthorizedScopeGrant,
    profile: SingleSourceDataProfileV1,
) -> None:
    if grant.scope_outcome == "denied" or grant.workspace not in {"business", "hybrid"}:
        raise ValueError("DA-7A analytics requires an authorized business scope")
    if "business.descriptive_analysis" not in grant.authorized_goal_types:
        raise ValueError("DA-7A analytics goal is not authorized")
    if "descriptive_analytics" not in grant.authorized_capability_ids:
        raise ValueError("DA-7A analytics capability is not authorized")
    if DA7A_LOGISTICS_SOURCE_ID not in grant.authorized_source_ids:
        raise ValueError("DA-7A EP logistics source is not authorized")
    if grant.data_profile_version != profile.profile_version:
        raise ValueError("ScopeGrant DataProfile version does not match the resolved profile")
    if grant.source_binding_version != profile.source_binding_version:
        raise ValueError("ScopeGrant source binding version does not match the resolved profile")
    if not grant.row_policy_refs or not grant.field_policy_refs:
        raise ValueError("DA-7A analytics requires row and field policy refs")


def _validate_p0_sales_sql(
    sql: str,
    *,
    row_limit: int,
    execution_aliases: tuple[str, ...],
) -> None:
    normalized = " ".join(sql.upper().split())
    required_fragments = (
        "FROM DISSUSER.OR_ORDER",
        "O.ORDERSTATE IN (4, 5, 7)",
        "PARTITION BY O.ORDERID",
        "WHERE DEDUPE_RANK = 1",
        "TRUNC(ORDER_DATE, 'MM')",
        "SUM(CASE WHEN ORDER_STATE IN (4, 5) THEN 1 ELSE 0 END) AS P0_M01",
        "SUM(CASE WHEN ORDER_STATE IN (4, 5) THEN TOTAL_AMOUNT ELSE 0 END) AS P0_M02",
        "SUM(CASE WHEN ORDER_STATE IN (4, 5) THEN ACTUAL_PAYABLE_AMOUNT ELSE 0 END) AS P0_M03",
        "SUM(CASE WHEN ORDER_STATE = 7 THEN 1 ELSE 0 END) AS P0_M04",
        "SUM(CASE WHEN ORDER_STATE = 7 THEN TOTAL_AMOUNT ELSE 0 END) AS P0_M05",
        "SUM(CASE WHEN ORDER_STATE = 7 THEN ACTUAL_PAYABLE_AMOUNT ELSE 0 END) AS P0_M06",
        ":PERIOD_START",
        ":PERIOD_END_EXCLUSIVE",
        f"WHERE ROWNUM <= {row_limit}",
    )
    if any(fragment not in normalized for fragment in required_fragments):
        raise ValueError("P0 analytics SQL template does not match approved semantics")
    if any(
        token in normalized
        for token in (
            " JOIN ",
            "OR_ORDERPRODUCT",
            "EP_EXPRESSORDER",
            "CELLPHONE",
            "SHIPTO",
            "ADDRESS",
            "DRIVER",
            "VEHICLE",
        )
    ):
        raise ValueError("P0 analytics SQL template exceeds the approved source or field scope")
    if ";" in sql or _FORBIDDEN_SQL_RE.search(sql):
        raise ValueError("P0 analytics SQL template must remain SELECT-only")
    expected_projection = "SELECT " + ", ".join(alias.upper() for alias in execution_aliases)
    rownum_matches = re.findall(r"\bROWNUM\b", normalized)
    group_position = normalized.rfind("GROUP BY ORDER_MONTH")
    order_position = normalized.rfind("ORDER BY ORDER_MONTH")
    rownum_position = normalized.rfind(f"WHERE ROWNUM <= {row_limit}")
    if (
        not normalized.startswith(f"{expected_projection} FROM (")
        or not normalized.endswith(f") WHERE ROWNUM <= {row_limit}")
        or normalized.count("SELECT ") != 4
        or len(rownum_matches) != 1
        or not 0 <= group_position < order_position < rownum_position
        or "FETCH FIRST" in normalized
        or re.search(r"\bLIMIT\b", normalized) is not None
    ):
        raise ValueError(
            "P0 analytics row cap must be the unique outer wrapper after grouped ordering"
        )
    declared_aliases = tuple(
        match.upper() for match in re.findall(r"\bAS\s+([A-Za-z][A-Za-z0-9_$#]*)", sql)
    )
    if declared_aliases[: len(execution_aliases)] != tuple(
        alias.upper() for alias in execution_aliases
    ):
        raise ValueError("P0 analytics SQL result alias order does not match the execution map")


def _validate_da7a_logistics_sql(
    sql: str,
    *,
    row_limit: int,
    execution_aliases: tuple[str, ...],
) -> None:
    normalized = " ".join(sql.upper().split())
    required_fragments = (
        "FROM EXPUSER.EP_EXPRESSORDER E",
        "E.STATE IN (6, 7, 8)",
        "E.LEAVEOUTDATE IS NOT NULL",
        "PARTITION BY E.EXPRESSORDERID",
        "WHERE DEDUPE_RANK = 1",
        "TRUNC(LEAVE_OUT_DATE, 'MM')",
        "SUM(TRANSPORT_TONNE) AS L7_M01",
        ":PERIOD_START",
        ":PERIOD_END_EXCLUSIVE",
        f"WHERE ROWNUM <= {row_limit}",
    )
    if any(fragment not in normalized for fragment in required_fragments):
        raise ValueError("DA-7A logistics SQL template does not match approved semantics")
    if any(
        token in normalized
        for token in (
            " JOIN ",
            "OR_ORDER",
            "ORDERNUMS",
            "DELIVERYTIME",
            "EXPFREIGHT",
            "SENDERCOMPANY",
            "RECEIVER",
            "PHONE",
            "MOBILE",
            "ADDRESS",
            "DRIVER",
            "VEHICLE",
        )
    ):
        raise ValueError("DA-7A logistics SQL exceeds the approved source or field scope")
    if ";" in sql or _FORBIDDEN_SQL_RE.search(sql):
        raise ValueError("DA-7A logistics SQL template must remain SELECT-only")
    expected_projection = "SELECT " + ", ".join(alias.upper() for alias in execution_aliases)
    group_position = normalized.rfind("GROUP BY LEAVE_OUT_MONTH")
    order_position = normalized.rfind("ORDER BY LEAVE_OUT_MONTH")
    rownum_position = normalized.rfind(f"WHERE ROWNUM <= {row_limit}")
    if (
        not normalized.startswith(f"{expected_projection} FROM (")
        or not normalized.endswith(f") WHERE ROWNUM <= {row_limit}")
        or normalized.count("SELECT ") != 4
        or normalized.count("ROWNUM") != 1
        or not 0 <= group_position < order_position < rownum_position
        or "FETCH FIRST" in normalized
        or re.search(r"\bLIMIT\b", normalized) is not None
    ):
        raise ValueError(
            "DA-7A logistics row cap must be the unique outer wrapper after grouped ordering"
        )
    declared_aliases = tuple(
        match.upper() for match in re.findall(r"\bAS\s+([A-Za-z][A-Za-z0-9_$#]*)", sql)
    )
    if declared_aliases[: len(execution_aliases)] != tuple(
        alias.upper() for alias in execution_aliases
    ):
        raise ValueError("DA-7A logistics result alias order does not match execution map")


def _validate_analytics_execution_result_map(
    item: GovernedAnalyticsQueryCatalogItem,
    sql_template: str,
    result_map: tuple[tuple[str, str], ...],
) -> None:
    logical_fields = tuple(logical for logical, _ in result_map)
    aliases = tuple(alias for _, alias in result_map)
    if logical_fields != item.result_fields:
        raise ValueError("analytics execution result map must match logical result field order")
    if len(aliases) != len(set(alias.upper() for alias in aliases)):
        raise ValueError("analytics execution result aliases must be unique")
    if any(
        len(alias.encode("ascii", errors="ignore")) != len(alias)
        or len(alias.encode("ascii")) > 30
        or re.fullmatch(r"[A-Za-z][A-Za-z0-9_$#]*", alias, flags=re.ASCII) is None
        for alias in aliases
    ):
        raise ValueError("analytics execution result alias is not Oracle-safe")
    declared = tuple(
        match.upper() for match in re.findall(r"\bAS\s+([A-Za-z][A-Za-z0-9_$#]*)", sql_template)
    )
    if declared[: len(aliases)] != tuple(alias.upper() for alias in aliases):
        raise ValueError("analytics SQL result aliases do not match the fixed execution map")


def _validate_oracle_sales_profile_sql(sql: str) -> None:
    normalized = " ".join(sql.upper().split())
    required_fragments = (
        "COUNT(*) AS ROW_COUNT",
        "COUNT(DISTINCT O.ORDERID) AS DISTINCT_ORDER_ID_COUNT",
        "SUM(CASE WHEN O.ORDERID IS NULL THEN 1 ELSE 0 END) AS NULL_ORDER_ID_COUNT",
        "COUNT(O.ORDERID) - COUNT(DISTINCT O.ORDERID) AS DUPLICATE_ORDER_ID_COUNT",
        "COUNT(O.ORDERDATE) AS NON_NULL_ORDER_DATE_COUNT",
        "MIN(O.ORDERDATE) AS MIN_ORDER_DATE",
        "MAX(O.ORDERDATE) AS MAX_ORDER_DATE",
        "MAX(SCHEMA.SCHEMA_DESCRIPTOR) AS SCHEMA_DESCRIPTOR",
        "LISTAGG(",
        "COLUMN_NAME",
        "DATA_TYPE",
        "DATA_LENGTH",
        "DATA_PRECISION",
        "DATA_SCALE",
        "NULLABLE",
        "WITHIN GROUP (ORDER BY COLUMN_ID)",
        "FROM ALL_TAB_COLUMNS",
        "OWNER = 'DISSUSER'",
        "TABLE_NAME = 'OR_ORDER'",
        "WITHIN GROUP (ORDER BY COLUMN_ID) AS SCHEMA_DESCRIPTOR",
        "FROM DISSUSER.OR_ORDER O CROSS JOIN ( SELECT LISTAGG(",
        ") SCHEMA",
    )
    if any(fragment not in normalized for fragment in required_fragments):
        raise ValueError("Oracle sales profile query does not match the approved aggregate shape")
    if any(
        token in normalized
        for token in (
            " INNER JOIN ",
            " LEFT JOIN ",
            " RIGHT JOIN ",
            " FULL JOIN ",
            " NATURAL JOIN ",
            "OR_ORDERPRODUCT",
            "EP_EXPRESSORDER",
            "CELLPHONE",
            "SHIPTO",
            "ADDRESS",
            "DRIVER",
            "VEHICLE",
        )
    ):
        raise ValueError("Oracle sales profile query exceeds the approved source or field scope")
    if normalized.count(" CROSS JOIN ") != 1 or normalized.count(" JOIN ") != 1:
        raise ValueError("Oracle sales profile query must contain only the approved schema join")
    if ":" in sql or ";" in sql or _FORBIDDEN_SQL_RE.search(sql):
        raise ValueError("Oracle sales profile query must remain parameter-free and SELECT-only")


def _validate_oracle_sales_item_profile_sql(sql: str) -> None:
    normalized = " ".join(sql.upper().split())
    required_fragments = (
        "WITH ITEM_SOURCE AS (",
        "P.ORDERPRODUCTID AS SOURCE_ORDER_ITEM_ID",
        "P.ORDERID AS SOURCE_ORDER_ID",
        "P.SALECOUNT AS SALE_QUANTITY",
        "FROM DISSUSER.OR_ORDERPRODUCT P",
        "O.ORDERID AS SOURCE_ORDER_ID",
        "COUNT(*) AS PARENT_ROW_COUNT",
        "COUNT(O.ORDERDATE) AS NON_NULL_ORDER_DATE_COUNT",
        "FROM DISSUSER.OR_ORDER O",
        "GROUP BY O.ORDERID",
        "COUNT(DISTINCT SOURCE_ORDER_ITEM_ID) AS DISTINCT_ORDER_ITEM_ID_COUNT",
        "COUNT(SOURCE_ORDER_ITEM_ID) - COUNT(DISTINCT SOURCE_ORDER_ITEM_ID) AS DUPLICATE_ORDER_ITEM_ID_COUNT",
        "LEFT JOIN PARENT_ORDERS O ON O.SOURCE_ORDER_ID = I.SOURCE_ORDER_ID",
        "AS PARENT_ORDER_MATCH_COUNT",
        "AS ORPHAN_ORDER_ID_COUNT",
        "AS AMBIGUOUS_PARENT_MATCH_COUNT",
        "AS NON_NULL_PARENT_ORDER_DATE_COUNT",
        "AS MIN_PARENT_ORDER_DATE",
        "AS MAX_PARENT_ORDER_DATE",
        "AS NULL_SALE_COUNT_COUNT",
        "AS NEGATIVE_SALE_COUNT_COUNT",
        "MAX(ITEM_SCHEMA.SCHEMA_DESCRIPTOR) AS ITEM_SCHEMA_DESCRIPTOR",
        "MAX(PARENT_SCHEMA.SCHEMA_DESCRIPTOR) AS PARENT_ORDER_SCHEMA_DESCRIPTOR",
        "FROM ALL_TAB_COLUMNS",
        "OWNER = 'DISSUSER'",
        "TABLE_NAME = 'OR_ORDERPRODUCT'",
        "TABLE_NAME = 'OR_ORDER'",
        "WITHIN GROUP (ORDER BY COLUMN_ID) AS SCHEMA_DESCRIPTOR",
    )
    if any(fragment not in normalized for fragment in required_fragments):
        raise ValueError(
            "Oracle sales item observation does not match the approved aggregate shape"
        )
    table_sources = set(re.findall(r"\b(?:FROM|JOIN)\s+([A-Z][A-Z0-9_$#.]+)", normalized))
    approved_sources = {
        "DISSUSER.OR_ORDERPRODUCT",
        "DISSUSER.OR_ORDER",
        "ITEM_SOURCE",
        "PARENT_ORDERS",
        "ITEM_OBSERVATION",
        "RELATION_OBSERVATION",
        "ALL_TAB_COLUMNS",
    }
    if table_sources - approved_sources:
        raise ValueError("Oracle sales item observation exceeds the approved table scope")
    if (
        normalized.count("FROM DISSUSER.OR_ORDERPRODUCT P") != 1
        or normalized.count("FROM DISSUSER.OR_ORDER O") != 1
        or normalized.count("FROM ALL_TAB_COLUMNS") != 2
        or normalized.count(" LEFT JOIN ") != 1
        or normalized.count(" CROSS JOIN ") != 3
        or normalized.count(" JOIN ") != 4
    ):
        raise ValueError("Oracle sales item observation has an unapproved join shape")
    if any(
        token in normalized
        for token in (
            " INNER JOIN ",
            " RIGHT JOIN ",
            " FULL JOIN ",
            " NATURAL JOIN ",
            "EP_EXPRESSORDER",
            "BUYCOMPANYNAME",
            "TOTALAMOUNT",
            "REALTOTALPRICE",
            "SALEPRICE",
            "ORDERNUM",
            "CELLPHONE",
            "ADDRESS",
            "DRIVER",
            "VEHICLE",
        )
    ):
        raise ValueError("Oracle sales item observation exceeds the approved field scope")
    if (
        ":" in sql
        or ";" in sql
        or "--" in sql
        or "/*" in sql
        or "*/" in sql
        or _FORBIDDEN_SQL_RE.search(sql)
    ):
        raise ValueError("Oracle sales item observation must remain parameter-free and SELECT-only")
    if sql != _ORACLE_SALES_ITEM_PROFILE_SQL:
        raise ValueError("Oracle sales item observation must match the fixed approved template")


def _validate_oracle_logistics_profile_sql(sql: str) -> None:
    normalized = " ".join(sql.upper().split())
    actual_outbound = "E.STATE IN (6, 7, 8) AND E.LEAVEOUTDATE IS NOT NULL"
    required_fragments = (
        "COUNT(*) AS ROW_COUNT",
        "COUNT(DISTINCT E.EXPRESSORDERID) AS DISTINCT_SHIPMENT_ID_COUNT",
        "SUM(CASE WHEN E.EXPRESSORDERID IS NULL THEN 1 ELSE 0 END) AS NULL_SHIPMENT_ID_COUNT",
        "COUNT(E.EXPRESSORDERID) - COUNT(DISTINCT E.EXPRESSORDERID) AS DUPLICATE_SHIPMENT_ID_COUNT",
        "END) AS NON_NULL_LEAVE_OUT_DATE_COUNT",
        "END) AS MIN_LEAVE_OUT_DATE",
        "END) AS MAX_LEAVE_OUT_DATE",
        "THEN E.TRANSPORTTONNE END) AS NON_NULL_TRANSPORT_TONNE_COUNT",
        "THEN E.TRANSPORTTONNE END) AS MIN_TRANSPORT_TONNE",
        "THEN E.TRANSPORTTONNE END) AS MAX_TRANSPORT_TONNE",
        "MAX(SCHEMA.SCHEMA_DESCRIPTOR) AS SCHEMA_DESCRIPTOR",
        "LISTAGG(",
        "WITHIN GROUP (ORDER BY COLUMN_ID)",
        "FROM ALL_TAB_COLUMNS",
        "OWNER = 'EXPUSER'",
        "TABLE_NAME = 'EP_EXPRESSORDER'",
        "FROM EXPUSER.EP_EXPRESSORDER E CROSS JOIN ( SELECT LISTAGG(",
        ") SCHEMA",
    )
    if any(fragment not in normalized for fragment in required_fragments):
        raise ValueError(
            "Oracle logistics profile query does not match the approved aggregate shape"
        )
    if normalized.count(actual_outbound) != 6:
        raise ValueError("Oracle logistics profile quality fields must share actual-outbound scope")
    if any(
        token in normalized
        for token in (
            " INNER JOIN ",
            " LEFT JOIN ",
            " RIGHT JOIN ",
            " FULL JOIN ",
            " NATURAL JOIN ",
            "OR_ORDER",
            "ORDERNUMS",
            "DELIVERYTIME",
            "EXPFREIGHT",
            "SENDERCOMPANY",
            "RECEIVER",
            "PHONE",
            "MOBILE",
            "ADDRESS",
            "DRIVER",
            "VEHICLE",
        )
    ):
        raise ValueError(
            "Oracle logistics profile query exceeds the approved source or field scope"
        )
    if normalized.count(" CROSS JOIN ") != 1 or normalized.count(" JOIN ") != 1:
        raise ValueError("Oracle logistics profile query may only join its schema descriptor")
    if ":" in sql or ";" in sql or _FORBIDDEN_SQL_RE.search(sql):
        raise ValueError(
            "Oracle logistics profile query must remain parameter-free and SELECT-only"
        )


def _item_from_config(item: QueryCatalogItemConfig, config: AppConfig) -> QueryCatalogItem:
    _validate_catalog_sql(item, config)
    return QueryCatalogItem(
        id=item.id,
        query_type=_coerce_query_type(item.query_type),
        db_slot=item.db_slot,
        description=item.description,
        required_slots=tuple(item.required_slots),
        optional_slots=tuple(item.optional_slots),
        roles=tuple(item.roles),
        max_rows=max(1, int(item.max_rows)),
        sql=item.sql.strip(),
        result_fields=tuple(item.result_fields),
        sensitive_fields=tuple(item.sensitive_fields),
        row_filters={role: fragment.strip() for role, fragment in item.row_filters.items()},
        role_fields={role: tuple(fields) for role, fields in item.role_fields.items()},
        enum_labels={key.upper(): value for key, value in config.enum_labels.items()},
        presentation_title=item.presentation_title.strip(),
        field_labels={key.upper(): value for key, value in item.field_labels.items()},
        field_formats={key.upper(): value for key, value in item.field_formats.items()},
    )


def _coerce_query_type(value: str) -> DbQueryType:
    allowed: set[str] = {
        "sales_order",
        "express_order",
        "express_by_order",
        "express_by_driver",
        "order_info",
        "brand_info",
        "order_by_brand",
        "unknown",
    }
    if value not in allowed:
        raise ValueError(f"unsupported query_type in catalog: {value}")
    return value  # type: ignore[return-value]


def _validate_catalog_sql(item: QueryCatalogItemConfig, config: AppConfig) -> None:
    sql = item.sql.strip()
    if not _QUERY_START_RE.match(sql) or "select" not in sql.lower():
        raise ValueError(f"catalog query must be SELECT-only: {item.id}")
    if ";" in sql:
        raise ValueError(f"catalog query must not contain semicolons: {item.id}")
    if _FORBIDDEN_SQL_RE.search(sql):
        raise ValueError(f"catalog query contains forbidden SQL verb: {item.id}")
    select_star_matches = list(_SELECT_STAR_RE.finditer(sql))
    if select_star_matches and not (
        len(select_star_matches) == 1 and _OUTER_SELECT_STAR_RE.match(sql)
    ):
        raise ValueError(f"catalog query must not use SELECT *: {item.id}")
    db_slot = config.databases.get(item.db_slot)
    if db_slot and db_slot.driver == "oracle+oracledb" and _LIMIT_RE.search(sql):
        raise ValueError(f"oracle catalog query must use ROWNUM/FETCH FIRST, not LIMIT: {item.id}")
    if not item.result_fields:
        raise ValueError(f"catalog query must declare result_fields: {item.id}")
    missing = [slot for slot in item.required_slots if f":{slot}" not in sql]
    if missing:
        raise ValueError(f"catalog query missing required placeholders {missing}: {item.id}")
    _validate_declared_placeholders(sql, item, item.id)
    for role, fragment in item.row_filters.items():
        _validate_row_filter(role, fragment, item)
    result_field_set = set(item.result_fields)
    normalized_result_fields = {field.upper() for field in item.result_fields}
    unknown_presentation_fields = sorted(
        (
            {field.upper() for field in item.field_labels}
            | {field.upper() for field in item.field_formats}
        )
        - normalized_result_fields
    )
    if unknown_presentation_fields:
        raise ValueError(
            "catalog presentation references unknown fields "
            f"{unknown_presentation_fields}: {item.id}"
        )
    for role, fields in item.role_fields.items():
        unknown = [field for field in fields if field not in result_field_set]
        if unknown:
            raise ValueError(
                f"catalog role_fields reference unknown fields {unknown}: {item.id}/{role}"
            )


def _validate_row_filter(role: str, fragment: str, item: QueryCatalogItemConfig) -> None:
    fragment = fragment.strip()
    if not fragment:
        raise ValueError(f"catalog row_filter must not be empty: {item.id}/{role}")
    if ";" in fragment:
        raise ValueError(f"catalog row_filter must not contain semicolons: {item.id}/{role}")
    if _FORBIDDEN_SQL_RE.search(fragment):
        raise ValueError(f"catalog row_filter contains forbidden SQL verb: {item.id}/{role}")
    _validate_declared_placeholders(fragment, item, f"{item.id}/{role}")


def _validate_declared_placeholders(sql: str, item: QueryCatalogItemConfig, label: str) -> None:
    declared = set(item.required_slots) | set(item.optional_slots)
    placeholders = set(re.findall(r":([A-Za-z_][A-Za-z0-9_]*)", sql))
    undeclared = sorted(placeholders - declared)
    if undeclared:
        raise ValueError(f"catalog SQL references undeclared placeholders {undeclared}: {label}")
