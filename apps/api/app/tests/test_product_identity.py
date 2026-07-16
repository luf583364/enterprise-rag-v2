from __future__ import annotations

from datetime import date

import pytest

from app.domain.analytics.planner import AnalyticsQueryPlan, validate_plan_contract
from app.domain.analytics.product_identity import ProductIdentity
from app.domain.analytics.product_knowledge_binding import ProductKnowledgeRegistry
from app.domain.analytics.query_builder import build_analytics_query
from app.domain.analytics.time_model import TimeRange


def _product(
    product_master_id: str,
    source_id: str,
    name: str,
    *,
    status: str = "enabled",
) -> ProductIdentity:
    return ProductIdentity(
        product_master_id=product_master_id,
        source_product_ids=[source_id],
        canonical_name=name,
        aliases=[f"{name}牌号"],
        kb_id="kb-products",
        status=status,
        version="1.0",
    )


def test_registry_resolves_exact_name_alias_and_source_id_only_when_enabled():
    registry = ProductKnowledgeRegistry(
        products=[
            _product("pm-a", "P300", "Resin A"),
            _product("pm-b", "P210", "Solvent B", status="owner_confirmed"),
        ]
    )

    assert registry.resolve("查看Resin A近一年销售").identity.product_master_id == "pm-a"
    assert registry.resolve("Resin A牌号2025年销售").status == "resolved"
    assert registry.resolve("未知名称", source_product_id="P300").status == "resolved"
    assert registry.resolve("Solvent B近一年销售").status == "not_enabled"
    assert registry.resolve("完全未知产品").status == "not_found"


def test_registry_rejects_cross_product_alias_or_source_id_collision():
    with pytest.raises(ValueError):
        ProductKnowledgeRegistry(
            products=[
                _product("pm-a", "P300", "Resin A"),
                _product("pm-b", "P300", "Resin B"),
            ]
        )


def test_query_plan_filters_only_bound_source_product_ids():
    plan = AnalyticsQueryPlan(
        plan_id="product-total",
        analysis_type="total",
        metric_ids=["sales_amount_total"],
        dimension_ids=["product"],
        time_range=TimeRange(
            period_type="year",
            start=date(2025, 1, 1),
            end=date(2025, 12, 31),
        ),
        product_master_id="pm-a",
        source_product_ids=["P300", "P301"],
        requested_by_role="admin",
    )

    validate_plan_contract(plan, environment="smoke")
    query = build_analytics_query(plan)

    assert "product_id IN (?, ?)" in query.sql
    assert query.params[-2:] == ("P300", "P301")


def test_product_master_id_without_product_dimension_is_rejected():
    plan = AnalyticsQueryPlan(
        plan_id="invalid-product-total",
        analysis_type="total",
        metric_ids=["sales_amount_total"],
        time_range=TimeRange(
            period_type="year",
            start=date(2025, 1, 1),
            end=date(2025, 12, 31),
        ),
        product_master_id="pm-a",
        source_product_ids=["P300"],
        requested_by_role="admin",
    )

    with pytest.raises(ValueError):
        validate_plan_contract(plan, environment="smoke")
