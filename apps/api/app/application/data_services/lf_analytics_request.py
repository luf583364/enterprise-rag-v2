"""Deterministic selection of the five owner-approved LF chat metrics."""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.query_routing.lf_metric_intent import (
    LfAnalyticsRequestRejected,
    is_lf_two_month_comparison_request,
    requests_lf_fixed_sales_monthly_report,
    select_lf_metric_intent,
)
from app.domain.db.catalog import LF_LOGISTICS_SOURCE_ID, LF_SALES_SOURCE_ID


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


_QUERY_BY_METRIC = {
    "sales_actual_payable_total": "sales_actual_payable_by_month",
    "sales_order_count": "sales_order_count_by_month",
    "sales_amount_total": "sales_amount_total_by_month",
    "delivery_quantity_total": "delivery_quantity_total_by_outbound_month",
    "shipment_count": "shipment_count_by_outbound_month",
}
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
    intent = select_lf_metric_intent(query)
    if intent is None:
        return None
    return select_lf_metric_request(
        intent.metric_id,
        trend=intent.trend_requested,
        comparison_requested=intent.comparison_requested,
    )


def select_lf_metric_request(
    metric_id: str,
    *,
    trend: bool = True,
    comparison_requested: bool = False,
) -> LfAnalyticsRequestSelection:
    """One metric-to-catalog mapping shared by text and typed Routing inputs."""
    if metric_id not in _QUERY_BY_METRIC:
        raise LfAnalyticsRequestRejected("LF_ANALYTICS_METRIC_NOT_APPROVED")
    query_id = _QUERY_BY_METRIC[metric_id]
    is_sales = metric_id in _FIXED_SALES_REPORT_METRICS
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


def select_lf_fixed_sales_monthly_report(
    query: str,
) -> LfFixedSalesMonthlyReportSelection | None:
    """Recognize only the owner-approved single-source fixed sales report."""

    if not requests_lf_fixed_sales_monthly_report(query):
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
    "select_lf_metric_request",
    "select_lf_fixed_sales_monthly_report",
]
