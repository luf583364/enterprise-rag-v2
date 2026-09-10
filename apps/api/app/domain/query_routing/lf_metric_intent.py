"""Approved LF business meanings; no query IDs, SQL or execution choices."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


class LfAnalyticsRequestRejected(ValueError):
    def __init__(self, code: str = "LF_ANALYTICS_METRIC_NOT_APPROVED") -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class LfMetricIntent:
    metric_id: str
    subject_ref: str
    trend_requested: bool
    comparison_requested: bool


@dataclass(frozen=True, slots=True)
class LfReportIntent:
    """Deterministic report-family signal; it grants no report scope."""

    requested: bool
    family: Literal["sales_standard_v1", "logistics_standard_v1"] | None = None
    granularity: Literal["day", "week", "month"] | None = None
    reason_code: str | None = None


_APPROVED = (
    (("实际应付金额", "实际应付"), "sales_actual_payable_total"),
    (("销售订单数", "订单数量"), "sales_order_count"),
    (("销售总额", "销售额"), "sales_amount_total"),
    (
        ("实际出库吨数", "实际出库量", "配送吨数"),
        "delivery_quantity_total",
    ),
    (("物流运单数", "运单数"), "shipment_count"),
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
_REPORT_TERMS = (
    "报告",
    "报表",
    "日报",
    "周报",
    "月报",
    "季报",
    "半年报",
    "年报",
    "dailyreport",
    "weeklyreport",
    "monthlyreport",
)
_SALES_REPORT_TERMS = ("销售", "sales")
_UNSUPPORTED_REPORT_SCOPE_TERMS = (
    "物流",
    "成本",
    "客户",
    "产品",
    "地区",
    "区域",
    "logistics",
    "cost",
    "customer",
    "product",
    "region",
)
_UNSUPPORTED_REPORT_PERIOD_TERMS = (
    "季度",
    "季报",
    "半年",
    "半年度",
    "年度",
    "年报",
    "quarter",
    "annual",
    "yearly",
)
_REPORT_GRANULARITY_TERMS = {
    "day": ("日报", "dailyreport"),
    "week": ("周报", "weeklyreport"),
    "month": ("月报", "月度报告", "月份报告", "monthlyreport"),
}


def select_lf_metric_intent(query: str) -> LfMetricIntent | None:
    normalized = "".join(query.split()).lower()
    if not normalized:
        return None
    # Metric labels are also ordinary document/table columns.  A request such
    # as "查询订单记录，输出销售总额" is a row projection, not a governed
    # aggregate-metric request.  Let semantic routing keep it on the lookup or
    # explicitly selected knowledge path unless the user separately asks for
    # an analytical operation.
    if any(term in normalized for term in _LOOKUP_PROJECTION_TERMS) and not any(
        term in normalized for term in _ANALYTICS_ACTION_TERMS
    ):
        return None
    if any(term in normalized for term in _BLOCKED):
        raise LfAnalyticsRequestRejected()
    matches = tuple(
        metric_id
        for aliases, metric_id in _APPROVED
        if any(alias in normalized for alias in aliases)
    )
    if len(matches) != 1 or any(term in normalized for term in ("报告", "报表")):
        return None
    metric_id = matches[0]
    is_sales = metric_id.startswith("sales_")
    trend = any(term in normalized for term in ("趋势", "按月", "月度"))
    comparison_requested = is_lf_two_month_comparison_request(normalized)
    return LfMetricIntent(
        metric_id=metric_id,
        subject_ref="sales_order" if is_sales else "logistics_shipment",
        trend_requested=trend,
        comparison_requested=comparison_requested,
    )


def is_lf_two_month_comparison_request(query: str) -> bool:
    normalized = "".join(query.split()).lower()
    return any(term in normalized for term in _COMPARISON_TERMS)


def requests_lf_fixed_sales_monthly_report(query: str) -> bool:
    normalized = "".join(query.split()).lower()
    if not normalized or any(term in normalized for term in _BLOCKED):
        return False
    if any(term in normalized for term in ("物流", "履约", "成本", "客户", "产品")):
        return False
    if not any(term in normalized for term in _SALES_MONTHLY_REPORT_TERMS):
        return False
    return True


def classify_lf_report_intent(
    query: str,
    *,
    logistics_reports_enabled: bool = False,
) -> LfReportIntent:
    """Classify only the phase-one governed report surface.

    Logistics and broader business dimensions remain explicit unsupported
    outcomes so an incomplete phrase can never fall through to sales V1.
    """

    normalized = "".join(query.split()).lower()
    if not normalized or not any(term in normalized for term in _REPORT_TERMS):
        return LfReportIntent(requested=False)
    logistics_requested = any(term in normalized for term in ("物流", "logistics"))
    unsupported_scope_terms = tuple(
        term for term in _UNSUPPORTED_REPORT_SCOPE_TERMS if term not in {"物流", "logistics"}
    )
    if any(term in normalized for term in unsupported_scope_terms) or (
        logistics_requested and not logistics_reports_enabled
    ):
        return LfReportIntent(
            requested=True,
            reason_code="REPORT_FAMILY_NOT_SUPPORTED",
        )
    if any(term in normalized for term in _UNSUPPORTED_REPORT_PERIOD_TERMS):
        return LfReportIntent(
            requested=True,
            reason_code="REPORT_GRANULARITY_NOT_SUPPORTED",
        )
    granularities = tuple(
        granularity
        for granularity, terms in _REPORT_GRANULARITY_TERMS.items()
        if any(term in normalized for term in terms)
    )
    if len(granularities) > 1:
        return LfReportIntent(
            requested=True,
            reason_code="REPORT_GRANULARITY_AMBIGUOUS",
        )
    return LfReportIntent(
        requested=True,
        family=(
            "logistics_standard_v1"
            if logistics_requested
            else "sales_standard_v1"
            if any(term in normalized for term in _SALES_REPORT_TERMS)
            else None
        ),
        granularity=granularities[0] if granularities else None,
    )
