"""Metric registrations for the isolated Smoke Dataset.

Production candidates intentionally remain pending until the owner confirms
the Oracle field mapping and business definitions.
"""

from __future__ import annotations

from app.domain.analytics.sales_model import DerivedFormula, MetricDefinition

SMOKE_VALIDITY_FILTER = "smoke_exclude_cancelled"

SMOKE_METRICS: tuple[MetricDefinition, ...] = (
    MetricDefinition(
        metric_id="sales_amount_total",
        display_name="Sales amount",
        value_kind="money",
        unit="CNY",
        aggregation="sum",
        source_field="sales_amount",
        validity_filter_ref=SMOKE_VALIDITY_FILTER,
        status="ready",
        owner_decision_ref="§12.1",
    ),
    MetricDefinition(
        metric_id="sales_quantity_total",
        display_name="Sales quantity",
        value_kind="quantity",
        unit=None,
        aggregation="sum",
        source_field="quantity",
        validity_filter_ref=SMOKE_VALIDITY_FILTER,
        status="ready",
        owner_decision_ref="§12.4",
    ),
    MetricDefinition(
        metric_id="order_count",
        display_name="Order count",
        value_kind="count",
        unit="orders",
        aggregation="count_distinct",
        source_field="order_id",
        validity_filter_ref=SMOKE_VALIDITY_FILTER,
        status="ready",
        owner_decision_ref="§12.3",
    ),
    MetricDefinition(
        metric_id="avg_order_value",
        display_name="Average order value",
        value_kind="money",
        unit="CNY",
        aggregation="derived",
        source_field=None,
        formula=DerivedFormula(
            numerator_metric_id="sales_amount_total",
            denominator_metric_id="order_count",
        ),
        validity_filter_ref=SMOKE_VALIDITY_FILTER,
        status="ready",
        owner_decision_ref="§12.1,§12.3",
    ),
)

PRODUCTION_MAPPING_CANDIDATES: tuple[MetricDefinition, ...] = (
    MetricDefinition(
        metric_id="oracle_sales_amount_total",
        display_name="Oracle sales amount (mapping pending)",
        value_kind="money",
        unit="CNY",
        aggregation="sum",
        source_field="sales_amount",
        validity_filter_ref=None,
        status="pending_owner_confirmation",
        owner_decision_ref="§12.1,§12.3",
    ),
    MetricDefinition(
        metric_id="oracle_sales_quantity_total",
        display_name="Oracle sales quantity (mapping pending)",
        value_kind="quantity",
        unit=None,
        aggregation="sum",
        source_field="quantity",
        validity_filter_ref=None,
        status="pending_owner_confirmation",
        owner_decision_ref="§12.4",
    ),
)

METRIC_REGISTRY = SMOKE_METRICS + PRODUCTION_MAPPING_CANDIDATES


def metric_by_id(metric_id: str) -> MetricDefinition:
    for definition in METRIC_REGISTRY:
        if definition.metric_id == metric_id:
            return definition
    raise KeyError(metric_id)


def is_available_for_production(definition: MetricDefinition) -> bool:
    """Production use requires a confirmed, non-Smoke registration.

    Batch 2 deliberately exposes no such registration. This guard is a stable
    assertion point for the Batch 3 planner rather than a query implementation.
    """

    return definition.status == "ready" and definition not in SMOKE_METRICS
