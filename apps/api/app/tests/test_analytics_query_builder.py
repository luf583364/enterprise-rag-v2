from __future__ import annotations

from datetime import date

import pytest

from app.domain.analytics.planner import AnalyticsQueryPlan
from app.domain.analytics.query_builder import (
    AnalyticsAccessDenied,
    build_analytics_query,
    restrict_plan_for_role,
    validate_governed_template,
)
from app.domain.analytics.time_model import TimeRange


def _plan(**updates) -> AnalyticsQueryPlan:
    payload = {
        "plan_id": "query-test",
        "analysis_type": "total",
        "metric_ids": ["sales_amount_total"],
        "dimension_ids": ["region"],
        "time_range": TimeRange(
            period_type="month", start=date(2025, 12, 1), end=date(2025, 12, 31)
        ),
        "filters": {},
        "requested_by_role": "admin",
    }
    payload.update(updates)
    return AnalyticsQueryPlan.model_validate(payload)


def test_filter_values_are_bound_and_never_concatenated_into_sql():
    malicious = "East' OR 1=1 --"
    query = build_analytics_query(_plan(filters={"region": malicious}))

    assert malicious not in query.sql
    assert malicious in query.params
    assert query.sql.count("?") == len(query.params)


@pytest.mark.parametrize(
    "unsafe_sql",
    [
        "SELECT * FROM sales_orders",
        "DELETE FROM sales_orders WHERE order_id = :order_id",
        "SELECT order_id FROM sales_orders; DROP TABLE sales_orders",
    ],
)
def test_query_builder_delegates_unsafe_template_rejection_to_p9(unsafe_sql):
    with pytest.raises(ValueError):
        validate_governed_template(
            unsafe_sql,
            parameter_names=["order_id"] if ":order_id" in unsafe_sql else [],
            result_fields=["order_id"],
        )


def test_viewer_gets_only_authorized_metric_and_unknown_role_is_denied():
    mixed = _plan(metric_ids=["sales_amount_total", "order_count"], dimension_ids=[])

    permitted, denied = restrict_plan_for_role(mixed, role="viewer")
    assert permitted.metric_ids == ["order_count"]
    assert denied == ("sales_amount_total",)

    with pytest.raises(AnalyticsAccessDenied, match="cannot access"):
        restrict_plan_for_role(_plan(dimension_ids=[]), role="guest")
