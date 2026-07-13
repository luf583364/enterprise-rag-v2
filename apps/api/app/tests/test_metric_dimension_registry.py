from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.domain.analytics.dimension_registry import (
    DIMENSION_REGISTRY,
    PRODUCTION_MAPPING_CANDIDATES as PRODUCTION_DIMENSIONS,
    SMOKE_DIMENSIONS,
    UNKNOWN_BUCKET_LABELS,
    is_available_for_production as dimension_available_for_production,
)
from app.domain.analytics.metric_registry import (
    METRIC_REGISTRY,
    PRODUCTION_MAPPING_CANDIDATES as PRODUCTION_METRICS,
    SMOKE_METRICS,
    is_available_for_production as metric_available_for_production,
    metric_by_id,
)
from app.domain.analytics.sales_model import (
    CanonicalSalesRecord,
    QuantityAggregationScope,
)


def test_smoke_metric_and_dimension_definitions_are_ready_and_canonical():
    canonical_fields = set(CanonicalSalesRecord.model_fields)

    assert {metric.metric_id for metric in SMOKE_METRICS} == {
        "sales_amount_total",
        "sales_quantity_total",
        "order_count",
        "avg_order_value",
    }
    assert {dimension.dimension_id for dimension in SMOKE_DIMENSIONS} == {
        "customer",
        "product",
        "region",
        "time",
    }
    assert all(definition.status == "ready" for definition in SMOKE_METRICS)
    assert all(definition.status == "ready" for definition in SMOKE_DIMENSIONS)
    assert all(
        definition.source_field in canonical_fields
        for definition in METRIC_REGISTRY
        if definition.source_field is not None
    )
    assert all(definition.source_field in canonical_fields for definition in DIMENSION_REGISTRY)
    assert UNKNOWN_BUCKET_LABELS == {
        "customer": "未知客户",
        "product": "未知产品",
        "region": "未知区域",
    }


def test_avg_order_value_is_derived_from_sum_and_distinct_order_count():
    definition = metric_by_id("avg_order_value")

    assert definition.aggregation == "derived"
    assert definition.source_field is None
    assert definition.formula is not None
    assert definition.formula.numerator_metric_id == "sales_amount_total"
    assert definition.formula.denominator_metric_id == "order_count"
    assert definition.formula.quantize == "0.01"


def test_cross_unit_quantity_requires_conversion_table():
    fixture_path = (
        Path(__file__).resolve().parents[2]
        / "tests"
        / "fixtures"
        / "sales_smoke"
        / "golden_questions.json"
    )
    negative_case = json.loads(fixture_path.read_text(encoding="utf-8"))["negative_cases"][0]
    with pytest.raises(ValueError, match=negative_case["expected_error"]):
        QuantityAggregationScope.model_validate(negative_case["input"])

    accepted = QuantityAggregationScope(
        quantity_units=("ton", "piece"),
        conversion_table_ref="owner-approved-unit-map-v1",
    )
    assert accepted.conversion_table_ref


def test_production_mapping_candidates_remain_pending_and_not_production_usable():
    assert all(
        definition.status == "pending_owner_confirmation" for definition in PRODUCTION_METRICS
    )
    assert all(
        definition.status == "pending_owner_confirmation" for definition in PRODUCTION_DIMENSIONS
    )
    assert not any(metric_available_for_production(definition) for definition in METRIC_REGISTRY)
    assert not any(
        dimension_available_for_production(definition) for definition in DIMENSION_REGISTRY
    )


def test_registry_models_serialize_decimal_contract_metadata_without_float_values():
    payload = json.dumps(
        [definition.model_dump(mode="json") for definition in METRIC_REGISTRY],
        ensure_ascii=False,
    )
    assert '"aggregation": "avg"' not in payload
