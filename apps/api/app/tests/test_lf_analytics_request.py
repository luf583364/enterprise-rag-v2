from __future__ import annotations

import pytest

from app.application.lf_analytics_request import (
    LfAnalyticsRequestRejected,
    select_lf_analytics_request,
    select_lf_fixed_sales_monthly_report,
)


def test_two_month_comparison_uses_one_approved_metric_selection() -> None:
    selection = select_lf_analytics_request("比较 2025 年 1 月和 2 月的销售订单数变化")

    assert selection is not None
    assert selection.query_id == "sales_order_count_by_month"
    assert selection.metric_id == "sales_order_count"
    assert selection.comparison_requested is True


def test_order_record_field_projection_does_not_select_lf_metric() -> None:
    assert (
        select_lf_analytics_request(
            "查询牌号 T03 的订单/销售记录，输出成交方式、数量、销售单价、销售总额、采购单价、采购总额"
        )
        is None
    )


def test_fixed_report_and_unapproved_fulfillment_metric_do_not_expand_selector() -> None:
    assert select_lf_analytics_request("生成 2025 年 1 月销售月报") is None
    report = select_lf_fixed_sales_monthly_report("生成 2025 年 1 月销售月报")
    assert report is not None
    assert report.template_id == "sales_monthly_v1"
    assert report.metric_ids == (
        "sales_order_count",
        "sales_amount_total",
        "sales_actual_payable_total",
    )
    with pytest.raises(LfAnalyticsRequestRejected):
        select_lf_analytics_request("比较两个月的销售物流履约率")


def test_fixed_sales_report_rejects_multi_source_and_unapproved_scopes() -> None:
    assert select_lf_fixed_sales_monthly_report("生成销售物流并列报告") is None
    assert select_lf_fixed_sales_monthly_report("生成客户产品销售月报") is None
