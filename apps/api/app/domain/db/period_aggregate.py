"""Fixed whole-source LF aggregates for explicitly authorized business-side bindings."""

from app.domain.db.catalog import LF_PARSED_SHIPMENT_CTES, LF_SALES_FACT_CTES
from app.domain.db.lf_order_detail import LF_PRODUCT_FACT_CTES


def period_aggregate_sql(rule_id, monthly):
    grain = "MM" if monthly else "DD"
    if rule_id == "period_sales_volume":
        # The existing LF product binding confirms tonnes only for PP. Reject other units and conflicting orders.
        return f"""{LF_PRODUCT_FACT_CTES}, selected AS (
            SELECT p.*, v.variant_count FROM product_rows p LEFT JOIN variants v ON v.order_num=p.order_num
            WHERE state_name IN ('已定流向','已完结') AND (order_date IS NULL
                OR (order_date >= :period_start AND order_date < :period_end))
        )
        SELECT TRUNC(order_date, '{grain}'), product_name, SUM(sale_count), NULL,
            SUM(CASE WHEN order_num IS NULL OR order_date IS NULL OR variant_count<>1 OR product_name IS NULL
                 OR sale_count IS NULL OR sale_count<0 OR category_name IS NULL OR category_name NOT IN ('PP','聚丙烯')
                 THEN 1 ELSE 0 END)
        FROM selected GROUP BY TRUNC(order_date, '{grain}'), product_name"""
    if rule_id == "period_logistics_overview":
        return f"""{LF_PARSED_SHIPMENT_CTES}
        SELECT TRUNC(outbound_date, '{grain}'), NULL, SUM(transport_tonne), COUNT(*),
            SUM(CASE WHEN transport_tonne IS NULL OR transport_tonne<0 THEN 1 ELSE 0 END)
        FROM parsed_shipments WHERE state_code IN (6,7,8) AND outbound_date<>DATE '1900-01-01'
        AND outbound_date>=:period_start AND outbound_date<:period_end GROUP BY TRUNC(outbound_date, '{grain}')"""
    expression, bad = {
        "period_sales_orders": ("COUNT(*)", "0"),
        "period_sales_amount": ("SUM(total_amount)", "COUNT(*)-COUNT(total_amount)"),
        "period_sales_payable": ("SUM(real_total_price)", "COUNT(*)-COUNT(real_total_price)"),
    }[rule_id]
    return f"""{LF_SALES_FACT_CTES}
        SELECT TRUNC(order_date, '{grain}'), NULL, {expression}, NULL, {bad}
        FROM consistent_orders WHERE state_name IN ('已定流向','已完结') AND order_date>=:period_start
        AND order_date<:period_end GROUP BY TRUNC(order_date, '{grain}')"""
