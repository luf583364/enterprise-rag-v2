"""Deterministic selection of the five owner-approved LF chat metrics."""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.db.catalog import LF_LOGISTICS_SOURCE_ID, LF_SALES_SOURCE_ID


class LfAnalyticsRequestRejected(ValueError):
    def __init__(self, code: str = "LF_ANALYTICS_METRIC_NOT_APPROVED") -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class LfAnalyticsRequestSelection:
    query_id: str
    metric_id: str
    source_id: str
    dimension_id: str
    time_role_id: str
    subject_ref: str
    status_policy_id: str
    requested_output_shapes: tuple[str, ...]
    comparison_requested: bool


@dataclass(frozen=True, slots=True)
class LfFixedSalesMonthlyReportSelection:
    template_id: str
    source_id: str
    query_ids: tuple[str, ...]
    metric_ids: tuple[str, ...]


_APPROVED = (
    (("实际应付金额", "实际应付"), "sales_actual_payable_by_month", "sales_actual_payable_total"),
    (("销售订单数", "订单数量"), "sales_order_count_by_month", "sales_order_count"),
    (("销售总额", "销售额"), "sales_amount_total_by_month", "sales_amount_total"),
    (
        ("实际出库吨数", "实际出库量", "配送吨数"),
        "delivery_quantity_total_by_outbound_month",
        "delivery_quantity_total",
    ),
    (("物流运单数", "运单数"), "shipment_count_by_outbound_month", "shipment_count"),
)
_BLOCKED = (
    "销量",
    "销售数量",
    "物流成本",
    "履约率",
    "未履约量",
    "销售配送差异",
    "贡献度",
    "价量分解",
)
_COMPARISON_TERMS = (
    "对比",
    "比较",
    "相比",
    "环比",
    "变化",
    "增幅",
    "增长率",
    "compare",
    "change",
)
_ANALYTICS_ACTION_TERMS = (
    "统计",
    "汇总",
    "趋势",
    "同比",
    "环比",
    "平均",
    "排名",
    "分布",
    "占比",
    "变化",
    "按月",
    "月度",
    "按季度",
    "按年",
    "aggregate",
    "trend",
    "average",
    "ranking",
    "summarize",
)
_LOOKUP_PROJECTION_TERMS = (
    "查询",
    "查找",
    "记录",
    "明细",
    "详情",
    "输出",
    "列出",
    "lookup",
    "record",
    "detail",
)
_SALES_MONTHLY_REPORT_TERMS = ("销售月报", "销售月度报告", "销售月份报告")
_FIXED_SALES_REPORT_QUERIES = (
    "sales_order_count_by_month",
    "sales_amount_total_by_month",
    "sales_actual_payable_by_month",
)
_FIXED_SALES_REPORT_METRICS = (
    "sales_order_count",
    "sales_amount_total",
    "sales_actual_payable_total",
)


def select_lf_analytics_request(query: str) -> LfAnalyticsRequestSelection | None:
    normalized = "".join(query.split()).lower()
    if not normalized:
        return None
    # Metric labels are also ordinary document/table columns.  A request such
    # as "查询订单记录，输出销售总额" is a row projection, not a governed
    # aggregate-metric request.  Let semantic routing keep it on the lookup or
    # explicitly selected knowledge path unless the user separately asks for
    # an analytical operation.
    if (
        any(term in normalized for term in _LOOKUP_PROJECTION_TERMS)
        and not any(term in normalized for term in _ANALYTICS_ACTION_TERMS)
    ):
        return None
    if any(term in normalized for term in _BLOCKED):
        raise LfAnalyticsRequestRejected()
    matches = tuple(
        (query_id, metric_id)
        for aliases, query_id, metric_id in _APPROVED
        if any(alias in normalized for alias in aliases)
    )
    if len(matches) != 1 or any(term in normalized for term in ("报告", "报表")):
        return None
    query_id, metric_id = matches[0]
    is_sales = query_id.startswith("sales_")
    trend = any(term in normalized for term in ("趋势", "按月", "月度"))
    comparison_requested = is_lf_two_month_comparison_request(normalized)
    return LfAnalyticsRequestSelection(
        query_id=query_id,
        metric_id=metric_id,
        source_id=LF_SALES_SOURCE_ID if is_sales else LF_LOGISTICS_SOURCE_ID,
        dimension_id="sales_month" if is_sales else "shipment_leave_out_month",
        time_role_id="sales_order_period" if is_sales else "shipment_leave_out_period",
        subject_ref="sales_order" if is_sales else "logistics_shipment",
        status_policy_id=(
            "sales_order_metric_validity" if is_sales else "actual_outbound_delivery_validity"
        ),
        requested_output_shapes=("answer", "table", "chart") if trend else ("answer", "table"),
        comparison_requested=comparison_requested,
    )


def is_lf_two_month_comparison_request(query: str) -> bool:
    normalized = "".join(query.split()).lower()
    return any(term in normalized for term in _COMPARISON_TERMS)


def select_lf_fixed_sales_monthly_report(
    query: str,
) -> LfFixedSalesMonthlyReportSelection | None:
    """Recognize only the owner-approved single-source fixed sales report."""

    normalized = "".join(query.split()).lower()
    if not normalized or any(term in normalized for term in _BLOCKED):
        return None
    if any(term in normalized for term in ("物流", "履约", "成本", "客户", "产品")):
        return None
    if not any(term in normalized for term in _SALES_MONTHLY_REPORT_TERMS):
        return None
    return LfFixedSalesMonthlyReportSelection(
        template_id="sales_monthly_v1",
        source_id=LF_SALES_SOURCE_ID,
        query_ids=_FIXED_SALES_REPORT_QUERIES,
        metric_ids=_FIXED_SALES_REPORT_METRICS,
    )


__all__ = [
    "LfFixedSalesMonthlyReportSelection",
    "LfAnalyticsRequestRejected",
    "LfAnalyticsRequestSelection",
    "is_lf_two_month_comparison_request",
    "select_lf_analytics_request",
    "select_lf_fixed_sales_monthly_report",
]
