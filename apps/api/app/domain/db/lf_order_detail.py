"""Private LF detail catalog. Its entries must not be added to legacy text lookup."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from app.domain.db.driver_contact import DRIVER_CONTACT
from app.domain.db.catalog import (
    LF_LOGISTICS_FACT_CTES,
    LF_SALES_FACT_CTES,
    LF_SALES_SOURCE_ID,
    LF_LOGISTICS_SOURCE_ID,
    QueryCatalog,
    QueryCatalogItem,
)
from app.domain.db.sql_builder import SqlQuery, compile_lookup_parameters

SALES_DETAIL = "lf_customer_order_detail_v1"
SHIPMENT_DETAIL = "lf_order_shipment_detail_v1"
GRADE_DETAIL = "lf_order_grade_detail_v1"
ORDER_GRADE_GOAL = "business.order_grade"
PRODUCT_TREND = "lf_product_sales_trend_v1"
PRODUCT_TREND_GOAL = "business.product_sales_trend"
DETAIL_ROW_POLICY = "lf-detail:protected-super-admin"
DETAIL_GOAL_RULES = {
    "business.customer_orders": SALES_DETAIL,
    "business.order_shipments": SHIPMENT_DETAIL,
    ORDER_GRADE_GOAL: GRADE_DETAIL,
    PRODUCT_TREND_GOAL: PRODUCT_TREND,
}
DETAIL_SOURCES = {
    SALES_DETAIL: LF_SALES_SOURCE_ID,
    SHIPMENT_DETAIL: LF_LOGISTICS_SOURCE_ID,
    GRADE_DETAIL: LF_SALES_SOURCE_ID,
}
DETAIL_SOURCES[PRODUCT_TREND] = LF_SALES_SOURCE_ID

PROTECTED_DETAIL_RULES = frozenset(DETAIL_SOURCES) | {DRIVER_CONTACT}


def enabled_detail_rules(flags):
    if not flags.lf_order_shipment_detail_v1:
        return ()
    rules = (
        (SALES_DETAIL, SHIPMENT_DETAIL, GRADE_DETAIL)
        if flags.lf_order_grade_detail_v1
        else (SALES_DETAIL, SHIPMENT_DETAIL)
    )
    return rules + ((PRODUCT_TREND,) if getattr(flags, "product_linkage_v1", False) else ())


def detail_field_policy(rule_id):
    if rule_id not in PROTECTED_DETAIL_RULES:
        raise ValueError("LF_DETAIL_RULE_UNKNOWN")
    return f"lf-detail:registered-columns:{rule_id}"


def resolve_detail_buyer(candidate, original_span: str, entities) -> str | None:
    """An exact SQL filter inside the user's own requirement, never an access grant."""
    if len(entities) == 1:
        return entities[0].display_name
    proposed = {s.value for s in candidate.slot_candidates if s.slot_type == "entity"}
    proposed.update(s.label for s in candidate.subject_mentions)
    proposed.update(c.value_candidate for c in candidate.per_goal_constraints if c.kind == "entity")
    if not entities and len(proposed) == 1:
        buyer = next(iter(proposed)).strip()
        if buyer and len(buyer) <= 500 and buyer in original_span:
            return buyer
    return None


PAGE_SIZE = 100
ORDER_BATCH_SIZE = 16
_ORDER_PARAMS = tuple(f"order_{index}" for index in range(ORDER_BATCH_SIZE))
_ORDER_BINDS = ", ".join(f":{key}" for key in _ORDER_PARAMS)

# Check conflicts before narrowing the facts or applying the page cursor.
SALES_SQL = f"""{LF_SALES_FACT_CTES},
quality AS (
    SELECT COUNT(*) bad_count FROM header_variants h
    LEFT JOIN variant_counts v ON v.order_num=h.order_num
    WHERE h.buy_company_name=:customer AND (h.order_date IS NULL OR
        (h.order_date>=TO_DATE(:start_day,'YYYY-MM-DD') AND h.order_date<TO_DATE(:end_day,'YYYY-MM-DD')))
        AND (h.order_num IS NULL OR h.order_date IS NULL OR v.variant_count<>1)
), page_rows AS (
    SELECT * FROM (
        SELECT order_num, TO_CHAR(order_date,'YYYY-MM-DD') order_day, state_name
        FROM consistent_orders WHERE buy_company_name=:customer
        AND order_date>=TO_DATE(:start_day,'YYYY-MM-DD') AND order_date<TO_DATE(:end_day,'YYYY-MM-DD')
        AND (:first_page='1' OR order_num>:after_key) ORDER BY order_num
    ) WHERE ROWNUM<={PAGE_SIZE + 1}
)
SELECT p.order_num, p.order_day, p.state_name, q.bad_count
FROM quality q LEFT JOIN page_rows p ON 1=1 ORDER BY p.order_num"""

SHIPMENT_SQL = f"""{LF_LOGISTICS_FACT_CTES},
quality AS (
    SELECT COUNT(*) bad_count FROM shipment_variants s
    LEFT JOIN variant_counts v ON v.express_num=s.express_num
    WHERE s.order_num IN ({_ORDER_BINDS}) AND (s.express_num IS NULL OR v.variant_count<>1)
), page_rows AS (
    SELECT * FROM (
        SELECT express_num, order_num, state_name FROM consistent_shipments
        WHERE order_num IN ({_ORDER_BINDS}) AND (:first_page='1' OR express_num>:after_key)
        ORDER BY express_num
    ) WHERE ROWNUM<={PAGE_SIZE + 1}
)
SELECT p.express_num, p.order_num, p.state_name, q.bad_count
FROM quality q LEFT JOIN page_rows p ON 1=1 ORDER BY p.express_num"""

GRADE_SQL = """SELECT MIN(TRIM(ORDER_NUM)) order_num, MIN(TRIM(PRODUCT_NAME)) product_name,
    CASE WHEN COUNT(DISTINCT TRIM(PRODUCT_NAME)) > 1 THEN 1 ELSE 0 END bad_count
FROM DISSUSER.LF_CESHI WHERE TRIM(ORDER_NUM)=:order_num"""

LF_PRODUCT_FACT_CTES = """WITH product_rows AS (
    SELECT DISTINCT TRIM(ORDER_NUM) order_num, ORDER_DATE order_date, STATE_NAME state_name,
        TRIM(PRODUCT_NAME) product_name, UPPER(TRIM(CATEGORY_NAME)) category_name, SALE_COUNT sale_count
    FROM DISSUSER.LF_CESHI
), variants AS (
    SELECT order_num, COUNT(*) variant_count FROM product_rows GROUP BY order_num
)"""

PRODUCT_TREND_SQL = f"""{LF_PRODUCT_FACT_CTES}, selected AS (
    SELECT p.*, v.variant_count FROM product_rows p LEFT JOIN variants v ON v.order_num=p.order_num
    WHERE p.product_name=:product_name AND p.state_name IN ('已定流向', '已完结')
      AND (p.order_date IS NULL OR (p.order_date>=TO_DATE(:start_day,'YYYY-MM-DD')
      AND p.order_date<TO_DATE(:end_day,'YYYY-MM-DD')))
), quality AS (
    SELECT COUNT(*) bad_count FROM selected WHERE order_num IS NULL OR order_date IS NULL
        OR variant_count<>1 OR sale_count IS NULL OR sale_count<0
        OR category_name IS NULL OR category_name NOT IN ('PP','聚丙烯')
), monthly AS (
    SELECT TO_CHAR(order_date,'YYYY-MM') month, product_name, COUNT(*) order_count, SUM(sale_count) sales_tonnes
    FROM selected GROUP BY TO_CHAR(order_date,'YYYY-MM'), product_name
)
SELECT m.month, m.product_name, m.order_count, m.sales_tonnes,
    CASE WHEN m.month IS NOT NULL THEN :start_day END period_start,
    CASE WHEN m.month IS NOT NULL THEN :end_day END period_end,
    CASE WHEN m.month IS NOT NULL THEN :data_as_of END data_as_of, q.bad_count
FROM quality q LEFT JOIN monthly m ON 1=1 ORDER BY m.month"""


def detail_catalog() -> QueryCatalog:
    specs = (
        (
            SALES_DETAIL,
            "sales_db",
            SALES_SQL,
            ("customer", "start_day", "end_day"),
            ("order_num", "order_day", "state_name", "bad_count"),
        ),
        (
            SHIPMENT_DETAIL,
            "express_db",
            SHIPMENT_SQL,
            _ORDER_PARAMS,
            ("express_num", "order_num", "state_name", "bad_count"),
        ),
        (
            GRADE_DETAIL,
            "sales_db",
            GRADE_SQL,
            ("order_num",),
            ("order_num", "product_name", "bad_count"),
        ),
        (
            PRODUCT_TREND,
            "sales_db",
            PRODUCT_TREND_SQL,
            ("product_name", "start_day", "end_day", "data_as_of"),
            (
                "month",
                "product_name",
                "order_count",
                "sales_tonnes",
                "period_start",
                "period_end",
                "data_as_of",
                "bad_count",
            ),
        ),
    )
    return QueryCatalog(
        [
            QueryCatalogItem(
                id=rule,
                query_type="unknown",
                description=rule,
                db_slot=slot,
                sql=sql,
                roles=("super_admin",),
                required_slots=params
                if rule in {GRADE_DETAIL, PRODUCT_TREND}
                else (*params, "first_page", "after_key"),
                optional_slots=(),
                max_rows=PAGE_SIZE + 1,
                result_fields=columns,
                sensitive_fields=(),
                row_filters={},
                role_fields={},
                enum_labels={},
                presentation_title="",
                field_labels={},
                field_formats={},
            )
            for rule, slot, sql, params, columns in specs
        ]
    )


def _page_query(catalog, rule, params, after):
    # Oracle treats the empty string as NULL. first_page controls whether the cursor applies.
    params.update(first_page="1" if after is None else "0", after_key=after or "-")
    query = compile_lookup_parameters(catalog.resolve(rule), params, role="super_admin")
    if query is None:
        raise ValueError("LF_DETAIL_PARAMETER_INVALID")
    return query


def customer_orders_query(
    catalog: QueryCatalog, customer: str, start: date, end: date, *, after: str | None = None
) -> SqlQuery:
    if not customer.strip() or len(customer) > 500 or end <= start:
        raise ValueError("LF_DETAIL_PARAMETER_INVALID")
    return _page_query(
        catalog,
        SALES_DETAIL,
        {"customer": customer.strip(), "start_day": start.isoformat(), "end_day": end.isoformat()},
        after,
    )


def order_shipments_query(
    catalog: QueryCatalog, orders: tuple[str, ...], *, after: str | None = None
) -> SqlQuery:
    keys = tuple(dict.fromkeys(orders))
    if not 1 <= len(keys) <= ORDER_BATCH_SIZE or any(
        not key.strip() or len(key) > 100 for key in keys
    ):
        raise ValueError("LF_DETAIL_ORDER_SET_INVALID")
    # Repeating a bound key keeps a single approved SQL shape and does not expand the set.
    padded = keys + (keys[-1],) * (ORDER_BATCH_SIZE - len(keys))
    return _page_query(
        catalog, SHIPMENT_DETAIL, dict(zip(_ORDER_PARAMS, padded, strict=True)), after
    )


def order_grade_query(catalog: QueryCatalog, order: str) -> SqlQuery:
    query = compile_lookup_parameters(
        catalog.resolve(GRADE_DETAIL), {"order_num": order}, role="super_admin"
    )
    if query is None:
        raise ValueError("LF_DETAIL_PARAMETER_INVALID")
    return query


def product_trend_query(
    catalog: QueryCatalog, grade: str, start: date, end: date, *, data_as_of: str | None = None
) -> SqlQuery:
    if not grade.strip() or len(grade) > 200 or end <= start or (end - start).days > 3660:
        raise ValueError("PRODUCT_TREND_SCOPE_INVALID")
    query = compile_lookup_parameters(
        catalog.resolve(PRODUCT_TREND),
        {
            "product_name": grade,
            "start_day": start.isoformat(),
            "end_day": end.isoformat(),
            "data_as_of": data_as_of or "unknown",
        },
        role="super_admin",
    )
    if query is None:
        raise ValueError("LF_DETAIL_PARAMETER_INVALID")
    return query


@dataclass(frozen=True)
class DetailPage:
    rows: tuple[tuple, ...]
    next_key: str | None


def read_detail_page(rows: list[list], *, width: int = 4) -> DetailPage:
    # Even a legitimate zero result has one quality sentinel in the registered query.
    if (
        not rows
        or len(rows) > PAGE_SIZE + 1
        or any(len(row) != width or row[-1] != 0 for row in rows)
    ):
        raise ValueError("LF_DETAIL_QUALITY_UNVERIFIED")
    if rows[0][0] is None:
        if len(rows) != 1 or any(cell is not None for cell in rows[0][:-1]):
            raise ValueError("LF_DETAIL_RESULT_INVALID")
        return DetailPage((), None)
    if any(not isinstance(row[0], str) or not row[0].strip() for row in rows):
        raise ValueError("LF_DETAIL_RESULT_INVALID")
    page = tuple(tuple(row[:-1]) for row in rows[:PAGE_SIZE])
    return DetailPage(page, page[-1][0] if len(rows) > PAGE_SIZE else None)
