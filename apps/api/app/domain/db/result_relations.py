"""The currently approved connector relations, separate from task planning."""

from app.domain.entity_registry.relations import ResultRelationV1
from app.domain.db.lf_order_detail import (
    SALES_DETAIL,
    SHIPMENT_DETAIL,
    GRADE_DETAIL,
    PRODUCT_TREND,
    ORDER_BATCH_SIZE,
)


APPROVED_RESULT_RELATIONS = (
    ResultRelationV1(
        relation_id="lf.order.shipments",
        version="1",
        status="approved",
        approval_ref="2026-11-07-order-shipment-detail-and-resume",
        source_capability=SALES_DETAIL,
        target_capability=SHIPMENT_DETAIL,
        entity_namespace="lf.sales.order_number",
        source_fields=("order_num",),
        target_fields=("order_num",),
        source_grain=("order_num",),
        target_grain=("express_num",),
        cardinality="one_to_many",
        max_keys=ORDER_BATCH_SIZE,
    ),
    ResultRelationV1(
        relation_id="lf.grade.monthly_sales",
        version="1",
        status="approved",
        approval_ref="2026-11-07-product-linkage-v1",
        source_capability=GRADE_DETAIL,
        target_capability=PRODUCT_TREND,
        entity_namespace="lf.sales.product_label",
        source_fields=("product_name",),
        target_fields=("product_name",),
        source_grain=("order_num",),
        target_grain=("month", "product_name"),
        cardinality="many_to_many",
        max_keys=1,
    ),
    ResultRelationV1(
        relation_id="lf.grade.product_knowledge",
        version="1",
        status="approved",
        approval_ref="2026-11-07-product-linkage-v1",
        source_capability=GRADE_DETAIL,
        target_capability="knowledge_search",
        entity_namespace="lf.sales.product_label",
        source_fields=("product_name",),
        target_fields=("source_product_id",),
        source_grain=("order_num",),
        target_grain=("product_master_id",),
        cardinality="many_to_one",
        max_keys=1,
    ),
)


def lf_association_capabilities(catalog, *, knowledge_enabled=False):
    """Project reviewed connector semantics, not inferred physical columns."""
    from app.domain.entity_registry.association_catalog import (
        AssociationCapabilityContract,
        AssociationKeyContract,
    )
    from app.domain.db.lf_order_detail import DETAIL_SOURCES
    from app.domain.query_routing.hashing import canonical_sha256

    by_capability = {}
    for relation in APPROVED_RESULT_RELATIONS:
        for capability, fields, grain, input_key in (
            (relation.source_capability, relation.source_fields, relation.source_grain, False),
            (relation.target_capability, relation.target_fields, relation.target_grain, True),
        ):
            if capability == "knowledge_search":
                if not knowledge_enabled:
                    continue
                columns, source, version = (
                    ("source_product_id", "product_master_id"),
                    "knowledge",
                    "scoped-product-sections.v1",
                )
            else:
                try:
                    item = catalog.resolve(capability)
                except (KeyError, ValueError):
                    continue
                columns, source = tuple(item.result_fields[:-1]), DETAIL_SOURCES[capability]
                version = canonical_sha256(
                    {"sql": item.sql, "columns": columns, "slot": item.db_slot}
                )
            entry = by_capability.setdefault(
                capability,
                dict(
                    capability_id=capability,
                    source_id=source,
                    display_name=capability,
                    version=version,
                    output_fields=columns,
                    grain=grain,
                    max_input_keys=ORDER_BATCH_SIZE,
                    identity_keys=[],
                    input_keys=[],
                ),
            )
            key = AssociationKeyContract(namespace=relation.entity_namespace, fields=fields)
            group = entry["input_keys" if input_key else "identity_keys"]
            if key not in group:
                group.append(key)
            if input_key:
                entry["max_input_keys"] = min(entry["max_input_keys"], relation.max_keys)
    return tuple(AssociationCapabilityContract(**entry) for entry in by_capability.values())
