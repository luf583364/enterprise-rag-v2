from __future__ import annotations

import pytest

from app.application.lf_analytics_request import (
    LfAnalyticsRequestRejected,
    select_lf_analytics_request,
)


def test_two_month_comparison_uses_one_approved_metric_selection() -> None:
    selection = select_lf_analytics_request("比较 2025 年 1 月和 2 月的销售订单数变化")

    assert selection is not None
    assert selection.query_id == "sales_order_count_by_month"
    assert selection.metric_id == "sales_order_count"
    assert selection.comparison_requested is True


def test_fixed_report_and_unapproved_fulfillment_metric_do_not_expand_selector() -> None:
    assert select_lf_analytics_request("生成 2025 年 1 月销售月报") is None
    with pytest.raises(LfAnalyticsRequestRejected):
        select_lf_analytics_request("比较两个月的销售物流履约率")
