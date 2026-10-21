"""Fixed Oracle template; quality is observed before date filtering, never guessed."""

from dataclasses import replace

from app.domain.db.catalog import QueryCatalog, QueryCatalogItem
from app.domain.db.order_range_query import (
    ORDER_RANGE_PROFILE,
    ORDER_RANGE_QUERY_ID,
    ORDER_RANGE_ROW_LIMIT,
)

RANGE_COLUMNS = (
    "order_id",
    "order_date",
    "order_total",
    "item_id",
    "product_name",
    "product_id",
    "product_code",
    "product_sku",
    "sale_count",
    "sale_price",
    "invalid_count",
    "matched_count",
)
ORDER_RANGE_SQL = f"""
WITH products AS (
  SELECT p.ORDERPRODUCTID, p.ORDERID, p.PRODUCTNAME, p.PRODUCTID,
         p.PRODUCTCODE, p.PRODUCTSKU, p.SALECOUNT, p.SALEPRICE,
         COUNT(*) OVER (PARTITION BY p.ORDERPRODUCTID) AS key_count
  FROM DISSUSER.OR_ORDERPRODUCT p WHERE p.PRODUCTNAME = :product_name
), parents AS (
  SELECT o.ORDERID, COUNT(*) AS parent_count, COUNT(o.ORDERDATE) AS date_count,
         MIN(o.ORDERDATE) AS order_date, MIN(o.TOTALAMOUNT) AS order_total
  FROM DISSUSER.OR_ORDER o
  WHERE EXISTS (SELECT 1 FROM products p WHERE p.ORDERID = o.ORDERID)
  GROUP BY o.ORDERID
), candidates AS (
  SELECT p.*, o.parent_count, o.date_count, o.order_date, o.order_total,
         CASE WHEN p.ORDERPRODUCTID IS NULL OR p.ORDERID IS NULL OR p.key_count <> 1
                   OR o.parent_count IS NULL OR o.parent_count <> 1 OR o.date_count <> 1
              THEN 1 ELSE 0 END AS invalid
  FROM products p LEFT JOIN parents o ON o.ORDERID = p.ORDERID
), matched AS (
  SELECT * FROM candidates
  WHERE order_date >= TO_DATE(:period_start, 'YYYY-MM-DD')
    AND order_date < TO_DATE(:period_end_exclusive, 'YYYY-MM-DD')
), quality AS (
  SELECT COALESCE(SUM(invalid), 0) AS invalid_count,
         (SELECT COUNT(*) FROM matched) AS matched_count FROM candidates
)
SELECT * FROM (
  SELECT m.ORDERID AS "order_id", TO_CHAR(m.order_date, 'YYYY-MM-DD') AS "order_date",
         m.order_total AS "order_total", m.ORDERPRODUCTID AS "item_id",
         m.PRODUCTNAME AS "product_name", m.PRODUCTID AS "product_id",
         m.PRODUCTCODE AS "product_code", m.PRODUCTSKU AS "product_sku",
         m.SALECOUNT AS "sale_count", m.SALEPRICE AS "sale_price",
         q.invalid_count AS "invalid_count", q.matched_count AS "matched_count"
  FROM quality q LEFT JOIN matched m ON 1 = 1
  ORDER BY m.ORDERID, m.ORDERPRODUCTID
) WHERE ROWNUM <= {ORDER_RANGE_ROW_LIMIT + 1}
""".strip()


def order_range_catalog_item(base: QueryCatalogItem) -> QueryCatalogItem:
    # Existing row/column policies may mention other physical fields. Do not translate them.
    if base.db_slot != "sales_db" or base.row_filters or base.role_fields:
        raise ValueError("ORDER_RANGE_POLICY_MAPPING_UNAVAILABLE")
    return replace(
        base,
        id=ORDER_RANGE_QUERY_ID,
        query_type="order_by_brand",
        description="Product-name/order-date range with separate order and item grains.",
        required_slots=("product_name", "period_start", "period_end_exclusive"),
        optional_slots=(),
        max_rows=ORDER_RANGE_ROW_LIMIT + 1,
        sql=ORDER_RANGE_SQL,
        result_fields=RANGE_COLUMNS,
        sensitive_fields=(("order_total",) if "TOTALAMOUNT" in base.sensitive_fields else ()),
        enum_labels={},
        presentation_title="订单与商品明细",
        field_labels={},
        field_formats={},
    )


def with_order_range_catalog(catalog: QueryCatalog, *, source_profile: str, enabled: bool):
    if not enabled or source_profile != ORDER_RANGE_PROFILE:
        return catalog
    base = [item for item in catalog.all() if item.query_type == "sales_order"]
    if len(base) != 1 or base[0].row_filters or base[0].role_fields:
        return catalog
    if any(item.query_type == "order_by_brand" for item in catalog.all()):
        raise ValueError("ORDER_RANGE_CATALOG_BINDING_AMBIGUOUS")
    if catalog.analytics_all():
        raise ValueError("ORDER_RANGE_EXPECTS_LOOKUP_CATALOG")
    return QueryCatalog([*catalog.all(), order_range_catalog_item(base[0])])
