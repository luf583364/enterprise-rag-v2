from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.analytics.data_quality import (
    GrainGateV1,
    SalesLogisticsDataQualityGateV1,
    SalesLogisticsDataQualityPolicyV1,
    evaluate_sales_logistics_batch,
)
from app.domain.analytics.sales_logistics_model import (
    LogisticsShipment,
    OrderShipmentBridge,
    SalesOrder,
    SalesOrderItem,
    ShipmentDriverRelation,
    ShipmentVehicleRelation,
)


def _profile_ref(artifact_hash: str = "a" * 64) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id="or-ep-operational-snapshot",
        artifact_schema_version="composite-data-profile.v1",
        revision=1,
        artifact_hash=artifact_hash,
    )


def _policy(*, with_sentinel: bool = False) -> SalesLogisticsDataQualityPolicyV1:
    rules: tuple[dict[str, object], ...] = ()
    if with_sentinel:
        rules = (
            {
                "rule_id": "suspected-1900-date.v1",
                "suspected_value": datetime(1900, 1, 1, tzinfo=UTC),
                "affected_time_role_ids": ("shipment_leave_out_period",),
                "disposition": "reject_time_aggregation",
                "limitation_code": "SUSPECTED_1900_DATE",
            },
        )
    return SalesLogisticsDataQualityPolicyV1.create(
        policy_id="sales-logistics-quality",
        policy_version="v1-with-sentinel" if with_sentinel else "v1-empty",
        sentinel_date_rules=rules,
    )


def _order(**changes: object) -> SalesOrder:
    values: dict[str, object] = {
        "source_order_id": "order-1",
        "order_num": "RD0001",
        "order_date": datetime(2022, 1, 1, tzinfo=UTC),
        "order_status": 5,
        "sales_customer": "customer-a",
        "total_amount": Decimal("100.00"),
        "actual_payable_amount": Decimal("90.00"),
    }
    values.update(changes)
    return SalesOrder(**values)


def _item(**changes: object) -> SalesOrderItem:
    values: dict[str, object] = {
        "source_order_item_id": "item-1",
        "source_order_id": "order-1",
        "order_num": "RD0001",
        "sale_quantity": Decimal("2.5"),
        "sale_price": Decimal("40.00"),
    }
    values.update(changes)
    return SalesOrderItem(**values)


def _shipment(**changes: object) -> LogisticsShipment:
    values: dict[str, object] = {
        "source_shipment_id": "shipment-1",
        "express_num": "EXP0001",
        "transport_tonne": Decimal("2.5"),
        "flow_created_at": datetime(2022, 1, 1, tzinfo=UTC),
        "pickup_at_candidate": datetime(2022, 1, 2, tzinfo=UTC),
        "leave_out_at": datetime(2022, 1, 3, tzinfo=UTC),
        "receipt_uploaded_at": datetime(2022, 1, 4, tzinfo=UTC),
        "state": 7,
    }
    values.update(changes)
    return LogisticsShipment(**values)


def _bridge(**changes: object) -> OrderShipmentBridge:
    values: dict[str, object] = {
        "source_order_id": "order-1",
        "source_shipment_id": "shipment-1",
        "relation_type": "source_ids",
        "source_snapshot_ref": _profile_ref(),
    }
    values.update(changes)
    return OrderShipmentBridge(**values)


def _evaluate(**changes: object):
    values: dict[str, object] = {
        "gate_id": "sales-logistics-batch-gate",
        "orders": (_order(),),
        "order_items": (_item(),),
        "shipments": (_shipment(),),
        "bridges": (_bridge(),),
        "policy": _policy(),
        "data_profile_refs": (_profile_ref(),),
    }
    values.update(changes)
    return evaluate_sales_logistics_batch(**values)


def test_valid_batch_exposes_explicit_fact_grains_and_is_deterministic() -> None:
    first = _evaluate()
    second = _evaluate()

    assert first.accepted_for_aggregation is True
    assert first == second
    assert first.gate_hash == second.gate_hash
    assert tuple(item.dedupe_key_id for item in first.grain_gates) == (
        "source_order_id",
        "source_order_item_id",
        "source_shipment_id",
        "source_order_id+source_shipment_id",
    )


def test_gate_query_scope_rejects_profile_and_grain_mismatch() -> None:
    gate = _evaluate()
    with pytest.raises(ValueError, match="DataProfile refs mismatch"):
        gate.require_query_scope(
            data_profile_refs=(_profile_ref("b" * 64),),
            fact_grain="sales_order_head",
            dedupe_key_ids=("source_order_id",),
        )
    with pytest.raises(ValueError, match="grain or dedupe keys mismatch"):
        gate.require_query_scope(
            data_profile_refs=(_profile_ref(),),
            fact_grain="sales_order_item",
            dedupe_key_ids=("source_order_id",),
        )


@pytest.mark.parametrize(
    ("empty_input", "fact_grain", "dedupe_key_ids", "entity_kind"),
    (
        ("orders", "sales_order_head", ("source_order_id",), "sales_order"),
        (
            "order_items",
            "sales_order_item",
            ("source_order_item_id",),
            "sales_order_item",
        ),
        (
            "shipments",
            "logistics_shipment",
            ("source_shipment_id",),
            "logistics_shipment",
        ),
        (
            "bridges",
            "order_shipment_relation",
            ("source_order_id", "source_shipment_id"),
            "bridge",
        ),
    ),
)
def test_empty_grain_is_audited_and_cannot_approve_query_scope(
    empty_input: str,
    fact_grain: str,
    dedupe_key_ids: tuple[str, ...],
    entity_kind: str,
) -> None:
    gate = _evaluate(**{empty_input: ()})

    assert any(
        item.code == "GRAIN_NOT_OBSERVED"
        and item.entity_kind == entity_kind
        and item.severity == "limitation"
        for item in gate.findings
    )
    with pytest.raises(ValueError, match="does not observe the requested grain"):
        gate.require_query_scope(
            data_profile_refs=(_profile_ref(),),
            fact_grain=fact_grain,
            dedupe_key_ids=dedupe_key_ids,
        )


def test_zero_row_grain_fails_closed_even_without_observation_finding() -> None:
    gate = _evaluate(shipments=())
    values = gate.model_dump(exclude={"schema_version", "content_hash"})
    values["findings"] = tuple(
        item for item in values["findings"] if item["entity_kind"] != "logistics_shipment"
    )
    rebuilt = SalesLogisticsDataQualityGateV1.create(**values)

    with pytest.raises(ValueError, match="does not observe the requested grain"):
        rebuilt.require_query_scope(
            data_profile_refs=(_profile_ref(),),
            fact_grain="logistics_shipment",
            dedupe_key_ids=("source_shipment_id",),
        )


def test_duplicate_fact_keys_fail_gate_instead_of_silently_aggregating() -> None:
    result = _evaluate(
        orders=(_order(), _order(total_amount=Decimal("999.00"))),
        shipments=(_shipment(), _shipment(transport_tonne=Decimal("9.0"))),
    )

    assert result.accepted_for_aggregation is False
    assert result.grain_gates[0].duplicate_row_count == 1
    assert result.grain_gates[2].duplicate_row_count == 1
    assert sum(item.code == "DUPLICATE_GRAIN_KEY" for item in result.findings) == 2


def test_duplicate_bridge_pairs_are_deduplicated_without_copying_shipment_fact() -> None:
    duplicate = _bridge(source_snapshot_ref=_profile_ref("b" * 64))
    result = _evaluate(bridges=(_bridge(), duplicate))

    assert result.accepted_for_aggregation is True
    assert result.grain_gates[3].duplicate_row_count == 1
    assert len(result.deduplicated_bridge_pairs) == 1
    assert result.fact_row_count == 3


def test_many_to_many_bridge_cannot_amplify_or_approve_cross_domain_quantity() -> None:
    orders = (
        _order(),
        _order(source_order_id="order-2", order_num="RD0002"),
    )
    shipments = (
        _shipment(),
        _shipment(
            source_shipment_id="shipment-2",
            express_num="EXP0002",
            transport_tonne=Decimal("7.5"),
        ),
    )
    bridges = (
        _bridge(),
        _bridge(source_order_id="order-1", source_shipment_id="shipment-2"),
        _bridge(source_order_id="order-2", source_shipment_id="shipment-1"),
    )

    result = _evaluate(orders=orders, shipments=shipments, bridges=bridges)

    assert result.accepted_for_aggregation is True
    assert {
        (item.source_order_id, item.source_shipment_id) for item in result.deduplicated_bridge_pairs
    } == {
        ("order-1", "shipment-1"),
        ("order-1", "shipment-2"),
        ("order-2", "shipment-1"),
    }
    assert result.fact_row_count == len(orders) + 1 + len(shipments)
    assert sum(item.transport_tonne for item in shipments) == Decimal("10.0")
    assert all(
        "transport_tonne" not in item.model_dump()
        and "allocated_transport_tonne" not in item.model_dump()
        and "allocation_ratio" not in item.model_dump()
        for item in result.deduplicated_bridge_pairs
    )

    with pytest.raises(ValueError, match="unresolved cross-domain grain"):
        result.require_query_scope(
            data_profile_refs=(_profile_ref(),),
            fact_grain="order_shipment_fulfillment",
            dedupe_key_ids=("source_order_id", "source_shipment_id"),
        )


def test_negative_values_are_reported_and_original_decimals_are_not_repaired() -> None:
    order = _order(total_amount=Decimal("-1.25"))
    shipment = _shipment(transport_tonne=Decimal("-2.5"))
    result = _evaluate(orders=(order,), shipments=(shipment,))

    assert result.accepted_for_aggregation is False
    assert order.total_amount == Decimal("-1.25")
    assert shipment.transport_tonne == Decimal("-2.5")
    negative_fields = {
        item.field_name for item in result.findings if item.code == "NEGATIVE_NUMERIC_VALUE"
    }
    assert negative_fields == {"total_amount", "transport_tonne"}


def test_missing_business_number_and_naive_date_fail_closed() -> None:
    # model_construct simulates a boundary violation from an older/untyped adapter;
    # the quality gate must still reject it and must not repair the entity.
    bad_order = _order().model_copy(update={"order_num": "", "order_date": datetime(2022, 1, 1)})
    result = _evaluate(orders=(bad_order,))

    assert result.accepted_for_aggregation is False
    assert {item.code for item in result.findings} >= {
        "REQUIRED_BUSINESS_NUMBER_MISSING",
        "TIMEZONE_UNAWARE_DATETIME",
    }
    assert bad_order.order_num == ""


def test_optional_missing_dates_remain_explicit_limitations() -> None:
    result = _evaluate(
        shipments=(
            _shipment(
                pickup_at_candidate=None,
                leave_out_at=None,
                receipt_uploaded_at=None,
            ),
        )
    )

    assert result.accepted_for_aggregation is True
    assert sum(item.code == "OPTIONAL_DATETIME_MISSING" for item in result.findings) == 3
    assert all(
        item.severity == "limitation"
        for item in result.findings
        if item.code == "OPTIONAL_DATETIME_MISSING"
    )


def test_1900_value_is_not_a_permanent_rule_and_requires_versioned_policy() -> None:
    shipment = _shipment(leave_out_at=datetime(1900, 1, 1, tzinfo=UTC))

    without_rule = _evaluate(shipments=(shipment,), policy=_policy(with_sentinel=False))
    with_rule = _evaluate(shipments=(shipment,), policy=_policy(with_sentinel=True))

    assert not any(item.code == "SUSPECTED_DATE_SENTINEL" for item in without_rule.findings)
    assert any(item.code == "SUSPECTED_DATE_SENTINEL" for item in with_rule.findings)
    assert with_rule.accepted_for_aggregation is False
    assert without_rule.policy_ref.artifact_hash != with_rule.policy_ref.artifact_hash


def test_1900_retain_policy_is_accepted_only_after_row_level_evaluation() -> None:
    policy = SalesLogisticsDataQualityPolicyV1.create(
        policy_id="sales-logistics-quality-retain-1900",
        policy_version="v1-retain-1900",
        sentinel_date_rules=(
            {
                "rule_id": "suspected-1900-date-retain.v1",
                "suspected_value": datetime(1900, 1, 1, tzinfo=UTC),
                "affected_time_role_ids": ("shipment_leave_out_period",),
                "disposition": "retain_with_limitation",
                "limitation_code": "SUSPECTED_1900_DATE_RETAINED",
            },
        ),
    )

    result = _evaluate(
        shipments=(_shipment(leave_out_at=datetime(1900, 1, 1, tzinfo=UTC)),),
        policy=policy,
    )

    assert result.accepted_for_aggregation is True
    assert any(
        item.code == "SUSPECTED_DATE_SENTINEL"
        and item.severity == "limitation"
        and item.field_name == "leave_out_at"
        and item.limitation_code == "SUSPECTED_1900_DATE_RETAINED"
        for item in result.findings
    )


def test_driver_and_vehicle_children_never_increase_fact_row_count() -> None:
    baseline = _evaluate()
    with_children = _evaluate(
        driver_relations=(
            ShipmentDriverRelation(
                source_driver_relation_id="driver-rel-1",
                source_shipment_id="shipment-1",
                source_driver_id="driver-1",
            ),
            ShipmentDriverRelation(
                source_driver_relation_id="driver-rel-2",
                source_shipment_id="shipment-1",
                source_driver_id="driver-2",
            ),
        ),
        vehicle_relations=(
            ShipmentVehicleRelation(
                source_vehicle_relation_id="vehicle-rel-1",
                source_shipment_id="shipment-1",
                source_vehicle_id="vehicle-1",
            ),
        ),
    )

    assert baseline.fact_row_count == with_children.fact_row_count == 3
    assert with_children.child_relation_row_count == 3
    assert baseline.grain_gates == with_children.grain_gates
    assert baseline.deduplicated_bridge_pairs == with_children.deduplicated_bridge_pairs


def test_gate_is_versioned_self_verifying_and_cannot_claim_false_acceptance() -> None:
    gate = _evaluate(orders=(_order(), _order()))

    assert gate.to_ref().artifact_hash == gate.content_hash == gate.gate_hash
    tampered = gate.model_dump()
    tampered["accepted_for_aggregation"] = True
    with pytest.raises(ValidationError, match="aggregation decision contradicts"):
        SalesLogisticsDataQualityGateV1.model_validate(tampered)

    unsealed = gate.model_dump(exclude={"schema_version", "content_hash"})
    with pytest.raises(ValidationError):
        SalesLogisticsDataQualityGateV1.model_validate(unsealed)


def test_policy_is_versioned_self_verifying() -> None:
    policy = _policy()

    assert policy.to_ref().artifact_hash == policy.content_hash
    tampered = policy.model_dump()
    tampered["policy_version"] = "v2-tampered"
    with pytest.raises(ValidationError, match="content hash mismatch"):
        SalesLogisticsDataQualityPolicyV1.model_validate(tampered)

    unsealed = policy.model_dump(exclude={"schema_version", "content_hash"})
    with pytest.raises(ValidationError):
        SalesLogisticsDataQualityPolicyV1.model_validate(unsealed)


def test_grain_gate_counts_and_eligibility_are_closed() -> None:
    valid_values: dict[str, object] = {
        "entity_kind": "sales_order",
        "dedupe_key_id": "source_order_id",
        "input_row_count": 2,
        "unique_row_count": 1,
        "duplicate_row_count": 1,
        "aggregation_eligible": False,
    }
    assert GrainGateV1(**valid_values).duplicate_row_count == 1

    invalid_counts = {**valid_values, "duplicate_row_count": 2}
    with pytest.raises(ValidationError, match="row counts must close"):
        GrainGateV1(**invalid_counts)

    false_eligibility = {**valid_values, "aggregation_eligible": True}
    with pytest.raises(ValidationError, match="eligibility contradicts"):
        GrainGateV1(**false_eligibility)


def test_quality_gate_rejects_injected_float_before_decimal_comparison() -> None:
    unsafe = _order().model_copy(update={"total_amount": 1.25})
    result = _evaluate(orders=(unsafe,))

    assert result.accepted_for_aggregation is False
    assert any(
        item.code == "DECIMAL_TYPE_INVALID" and item.field_name == "total_amount"
        for item in result.findings
    )
