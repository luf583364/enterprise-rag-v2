"""Dimension registrations for the isolated Smoke Dataset."""

from __future__ import annotations

from app.domain.analytics.sales_model import DimensionDefinition

UNKNOWN_CUSTOMER = "未知客户"
UNKNOWN_PRODUCT = "未知产品"
UNKNOWN_REGION = "未知区域"
UNKNOWN_BUCKET_LABELS = {
    "customer": UNKNOWN_CUSTOMER,
    "product": UNKNOWN_PRODUCT,
    "region": UNKNOWN_REGION,
}

SMOKE_DIMENSIONS: tuple[DimensionDefinition, ...] = (
    DimensionDefinition(
        dimension_id="customer",
        display_name="Customer",
        source_field="customer_name",
        grain="exact",
        status="ready",
    ),
    DimensionDefinition(
        dimension_id="product",
        display_name="Product",
        source_field="product_name",
        grain="exact",
        status="ready",
    ),
    DimensionDefinition(
        dimension_id="region",
        display_name="Region",
        source_field="region",
        grain="exact",
        status="ready",
    ),
    DimensionDefinition(
        dimension_id="time",
        display_name="Sale date",
        source_field="sale_date",
        grain="exact",
        status="ready",
    ),
)

PRODUCTION_MAPPING_CANDIDATES: tuple[DimensionDefinition, ...] = (
    DimensionDefinition(
        dimension_id="oracle_customer",
        display_name="Oracle customer (mapping pending)",
        source_field="customer_name",
        grain="normalized",
        status="pending_owner_confirmation",
    ),
    DimensionDefinition(
        dimension_id="oracle_product",
        display_name="Oracle product (mapping pending)",
        source_field="product_name",
        grain="exact",
        status="pending_owner_confirmation",
    ),
    DimensionDefinition(
        dimension_id="oracle_region",
        display_name="Oracle region (mapping pending)",
        source_field="region",
        grain="exact",
        status="pending_owner_confirmation",
    ),
)

DIMENSION_REGISTRY = SMOKE_DIMENSIONS + PRODUCTION_MAPPING_CANDIDATES


def dimension_by_id(dimension_id: str) -> DimensionDefinition:
    for definition in DIMENSION_REGISTRY:
        if definition.dimension_id == dimension_id:
            return definition
    raise KeyError(dimension_id)


def is_available_for_production(definition: DimensionDefinition) -> bool:
    return definition.status == "ready" and definition not in SMOKE_DIMENSIONS
