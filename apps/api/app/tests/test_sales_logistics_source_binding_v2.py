from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.analytics.data_profile import (
    LF_ACCEPTANCE_PROFILE_FAMILY,
    SingleSourceDataProfileV1,
)
from app.domain.analytics.semantic_refs import StatusPolicyRefV1
from app.domain.analytics.sales_model import CanonicalSalesRecord
from app.domain.analytics.source_binding import (
    DRAFT_SALES_SOURCE_BINDING,
    LF_LOGISTICS_SHIPMENT_SOURCE_BINDING_TEMPLATE_V2,
    LF_OWNER_DECISION_REF,
    LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2,
    LF_SALES_LOGISTICS_SOURCE_BINDING_TEMPLATES_V2,
    P0_EP_EXPRESSORDER_SOURCE_BINDING_TEMPLATE_V2,
    P0_OR_ORDERPRODUCT_SOURCE_BINDING_TEMPLATE_V2,
    P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2,
    P0_OWNER_DECISION_REF,
    P0_SALES_LOGISTICS_SOURCE_BINDING_TEMPLATES_V2,
    P0_SALES_LOGISTICS_SOURCE_BINDINGS_V2,
    SourceBindingV2,
    SourceFieldMappingV2,
)


def _profile(
    *,
    source_system: str = "or-sales-operational",
    binding_version: str = "or-order-sales-order.v1",
) -> SingleSourceDataProfileV1:
    logistics = source_system in {
        "ep-logistics-operational",
        "logistics_lf_2024_2025",
    }
    lf_acceptance = source_system in {
        "sales_lf_2024_2025",
        "logistics_lf_2024_2025",
    }
    return SingleSourceDataProfileV1.create(
        profile_id=f"profile:{source_system}:{binding_version}",
        revision=1,
        profile_version="observed-2026-08-21.1",
        profile_family=(
            LF_ACCEPTANCE_PROFILE_FAMILY if lf_acceptance else "or-ep-operational.v1"
        ),
        source_system=source_system,
        source_role="logistics" if logistics else "sales",
        source_binding_version=binding_version,
        schema_fingerprint="a" * 64,
        content_fingerprint="b" * 64,
        source_observed_at=datetime(2026, 8, 21, 12, tzinfo=UTC),
        data_as_of=datetime(2026, 8, 21, 11, tzinfo=UTC),
        row_count=1,
        date_ranges=(
            {
                "time_role_id": (
                    "shipment_leave_out_period" if logistics else "sales_order_period"
                ),
                "range_start": datetime(2026, 8, 1, tzinfo=UTC),
                "range_end": datetime(2026, 8, 21, tzinfo=UTC),
                "non_null_row_count": 1,
            },
        ),
        key_uniqueness=(
            {
                "semantic_key_id": ("source_shipment_id" if logistics else "source_order_id"),
                "observed_row_count": 1,
                "distinct_key_count": 1,
                "null_key_count": 0,
                "duplicate_key_count": 0,
                "is_unique": True,
                "is_non_null": True,
            },
        ),
        data_quality=(
            {
                "quality_metric_id": "key_valid_ratio",
                "value": Decimal("1"),
                "unit": "ratio",
                "status": "pass",
            },
        ),
        limitations=(),
    )


def _order_binding() -> SourceBindingV2:
    return P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2.publish(
        profile=_profile(),
        status="enabled",
    )


def _order_binding_values() -> dict[str, object]:
    return _order_binding().model_dump()


def _create_order_from_values(values: dict[str, object]) -> SourceBindingV2:
    values = {
        key: value
        for key, value in values.items()
        if key not in {"schema_version", "content_hash", "profile_ref"}
    }
    return SourceBindingV2.create(
        profile=_profile(binding_version=str(values["binding_version"])),
        **values,
    )


def test_v1_draft_binding_behavior_is_preserved() -> None:
    assert DRAFT_SALES_SOURCE_BINDING.status == "draft"
    assert {item.canonical_field for item in DRAFT_SALES_SOURCE_BINDING.field_mappings} == set(
        CanonicalSalesRecord.model_fields
    )


def test_p0_templates_preserve_reviewed_mappings_but_publish_no_fake_artifact() -> None:
    assert {item.entity_name for item in P0_SALES_LOGISTICS_SOURCE_BINDING_TEMPLATES_V2} == {
        "SalesOrder",
        "SalesOrderItem",
        "LogisticsShipment",
    }
    assert all(
        item.owner_decision_ref == P0_OWNER_DECISION_REF
        for item in P0_SALES_LOGISTICS_SOURCE_BINDING_TEMPLATES_V2
    )
    assert all(
        item.status == "draft" and item.profile_ref is None
        for item in P0_SALES_LOGISTICS_SOURCE_BINDING_TEMPLATES_V2
    )
    assert all(
        not hasattr(item, "to_ref") for item in P0_SALES_LOGISTICS_SOURCE_BINDING_TEMPLATES_V2
    )
    assert P0_SALES_LOGISTICS_SOURCE_BINDINGS_V2 == ()


def test_lf_templates_freeze_exact_owner_source_refs_and_candidate_keys() -> None:
    assert LF_SALES_LOGISTICS_SOURCE_BINDING_TEMPLATES_V2 == (
        LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2,
        LF_LOGISTICS_SHIPMENT_SOURCE_BINDING_TEMPLATE_V2,
    )
    assert all(
        item.owner_decision_ref == LF_OWNER_DECISION_REF
        for item in LF_SALES_LOGISTICS_SOURCE_BINDING_TEMPLATES_V2
    )
    assert LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2.source_ref == "DISSUSER.LF_CESHI"
    assert LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2.source_primary_key == ("ORDER_NUM",)
    assert LF_LOGISTICS_SHIPMENT_SOURCE_BINDING_TEMPLATE_V2.source_ref == "EXPUSER.LF_CESHI"
    assert LF_LOGISTICS_SHIPMENT_SOURCE_BINDING_TEMPLATE_V2.source_primary_key == (
        "EXPRESS_NUM",
    )
    assert all(
        item.status == "draft" and item.owner_confirmed
        for item in LF_SALES_LOGISTICS_SOURCE_BINDING_TEMPLATES_V2
    )


def test_lf_templates_allow_only_primary_key_aliases_and_publish_against_exact_profiles() -> None:
    sales = LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2.publish(
        profile=_profile(
            source_system="sales_lf_2024_2025",
            binding_version="sales-lf-2024-2025-sales-order.v1",
        ),
        status="enabled",
    )
    logistics = LF_LOGISTICS_SHIPMENT_SOURCE_BINDING_TEMPLATE_V2.publish(
        profile=_profile(
            source_system="logistics_lf_2024_2025",
            binding_version="logistics-lf-2024-2025-logistics-shipment.v1",
        ),
        status="enabled",
    )

    sales_mappings = {
        item.logical_field: item.source_field for item in sales.field_mappings
    }
    logistics_mappings = {
        item.logical_field: item.source_field for item in logistics.field_mappings
    }
    assert sales_mappings["source_order_id"] == sales_mappings["order_num"] == "ORDER_NUM"
    assert (
        logistics_mappings["source_shipment_id"]
        == logistics_mappings["express_num"]
        == "EXPRESS_NUM"
    )
    assert "ORDER_NUM" in logistics.approved_source_fields
    assert "ORDER_NUM" not in {
        item.source_field for item in logistics.field_mappings if item.source_field is not None
    }
    assert "OUT_TIME" not in logistics.approved_source_fields


def test_lf_binding_rejects_profile_from_other_exact_source_ref() -> None:
    with pytest.raises(ValueError, match="source system does not match binding source"):
        LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2.publish(
            profile=_profile(
                source_system="logistics_lf_2024_2025",
                binding_version="sales-lf-2024-2025-sales-order.v1",
            ),
            status="enabled",
        )


def test_source_binding_does_not_infer_source_system_from_schema_prefix() -> None:
    values = _order_binding_values()
    values["source_ref"] = "DISSUSER.UNRELATED"

    with pytest.raises(ValueError, match="no exact source-system assignment"):
        _create_order_from_values(values)


def test_order_binding_freezes_order_head_key_time_status_and_amount_mappings() -> None:
    binding = _order_binding()
    mappings = {item.logical_field: item.source_field for item in binding.field_mappings}

    assert binding.status == "enabled"
    assert binding.source_primary_key == ("ORDERID",)
    assert binding.fact_grain == "sales_order_head"
    assert binding.dedupe_keys == ("source_order_id",)
    assert binding.status_policy_refs == (
        StatusPolicyRefV1(
            status_policy_id="sales_order_metric_validity",
            definition_version="v1",
        ),
    )
    assert mappings["total_amount"] == "TOTALAMOUNT"
    assert mappings["actual_payable_amount"] == "REALTOTALPRICE"
    assert binding.time_roles[0].time_role_id == "sales_order_period"


def test_item_binding_does_not_guess_missing_order_number_mapping() -> None:
    binding = P0_OR_ORDERPRODUCT_SOURCE_BINDING_TEMPLATE_V2.publish(
        profile=_profile(binding_version="or-orderproduct-sales-order-item.v1"),
        status="owner_confirmed",
    )
    order_num = next(item for item in binding.field_mappings if item.logical_field == "order_num")

    assert binding.owner_confirmed is True
    assert binding.status == "owner_confirmed"
    assert order_num.mapping_status == "unpublished"
    assert order_num.source_field is None

    values = binding.model_dump()
    values["status"] = "enabled"
    with pytest.raises(ValidationError, match="order_num"):
        _create_order_from_values(values)


def test_shipment_binding_keeps_customer_unpublished_and_date_roles_precise() -> None:
    binding = P0_EP_EXPRESSORDER_SOURCE_BINDING_TEMPLATE_V2.publish(
        profile=_profile(
            source_system="ep-logistics-operational",
            binding_version="ep-expressorder-logistics-shipment.v1",
        ),
        status="enabled",
    )
    mappings = {item.logical_field: item for item in binding.field_mappings}

    assert binding.status == "enabled"
    assert mappings["logistics_customer"].mapping_status == "unpublished"
    assert mappings["logistics_customer"].source_field is None
    assert mappings["carrier_freight_raw"].source_field == "EXPFREIGHT"
    assert {item.time_role_id for item in binding.time_roles} == {
        "flow_created_at",
        "pickup_at_candidate",
        "shipment_leave_out_period",
        "receipt_uploaded_at",
    }
    assert "OUTTIME" not in binding.approved_source_fields
    assert "LEAVEHOUSEDATE" not in binding.approved_source_fields


def test_enabled_binding_requires_owner_confirmation() -> None:
    values = _order_binding_values()
    values["owner_confirmed"] = False

    with pytest.raises(ValidationError, match="owner confirmation"):
        _create_order_from_values(values)


@pytest.mark.parametrize("duplicate_kind", ["logical", "source"])
def test_binding_rejects_duplicate_logical_or_source_fields(duplicate_kind: str) -> None:
    values = _order_binding_values()
    mappings = list(values["field_mappings"])  # type: ignore[arg-type]
    duplicate = dict(mappings[0])
    if duplicate_kind == "logical":
        duplicate["source_field"] = "ANOTHERID"
        values["approved_source_fields"] = (*values["approved_source_fields"], "ANOTHERID")  # type: ignore[assignment]
    else:
        duplicate["logical_field"] = "order_type"
    mappings.append(duplicate)
    values["field_mappings"] = mappings

    with pytest.raises(ValidationError, match="may only be mapped once"):
        _create_order_from_values(values)


def test_safe_projection_rejects_pii_even_if_listed_as_approved() -> None:
    values = _order_binding_values()
    mappings = list(values["field_mappings"])  # type: ignore[arg-type]
    mappings.append(
        SourceFieldMappingV2(
            logical_field="seller",
            source_field="CONTACT_PHONE",
            mapping_status="exact",
            projection_policy="safe",
        ).model_dump()
    )
    values["field_mappings"] = mappings
    values["approved_source_fields"] = (*values["approved_source_fields"], "CONTACT_PHONE")  # type: ignore[assignment]

    with pytest.raises(ValidationError, match="cannot enter safe projection"):
        _create_order_from_values(values)


def test_exact_mapping_rejects_unapproved_physical_field() -> None:
    values = _order_binding_values()
    mappings = list(values["field_mappings"])  # type: ignore[arg-type]
    mappings.append(
        SourceFieldMappingV2(
            logical_field="seller",
            source_field="SELLERNAME",
            mapping_status="exact",
            projection_policy="safe",
        ).model_dump()
    )
    values["field_mappings"] = mappings

    with pytest.raises(ValidationError, match="owner-approved physical fields"):
        _create_order_from_values(values)


def test_bridge_binding_remains_unpublished_until_a_real_source_is_approved() -> None:
    assert all(
        binding.entity_name != "OrderShipmentBridge"
        for binding in P0_SALES_LOGISTICS_SOURCE_BINDING_TEMPLATES_V2
    )


def test_binding_hash_profile_schema_and_direct_construction_fail_closed() -> None:
    binding = _order_binding()
    tampered = binding.model_dump()
    tampered["binding_version"] = "or-order-sales-order.v2"
    with pytest.raises(ValidationError, match="content hash mismatch"):
        SourceBindingV2.model_validate(tampered)

    fake_profile_ref = VersionedArtifactRefV1(
        artifact_id="not-a-profile",
        artifact_schema_version="single-source-data-profile.v1",
        revision=1,
        artifact_hash="a" * 64,
    )
    values = _order_binding_values()
    values = {
        key: value for key, value in values.items() if key not in {"schema_version", "content_hash"}
    }
    values["profile_ref"] = fake_profile_ref
    with pytest.raises(ValueError, match="must be derived"):
        SourceBindingV2.create(profile=_profile(), **values)

    tampered_profile = _profile().model_copy(update={"content_hash": "f" * 64})
    with pytest.raises(ValidationError, match="DataProfile content hash mismatch"):
        P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2.publish(
            profile=tampered_profile,
            status="enabled",
        )

    unsealed = binding.model_dump(exclude={"schema_version", "content_hash"})
    with pytest.raises(ValidationError):
        SourceBindingV2.model_validate(unsealed)
