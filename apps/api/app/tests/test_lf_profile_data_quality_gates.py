from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from app.domain.analytics.data_profile import (
    LF_ACCEPTANCE_PROFILE_FAMILY,
    SingleSourceDataProfileV1,
)
from app.domain.analytics.data_quality import (
    SalesLogisticsDataQualityPolicyV1,
    build_lf_logistics_shipment_profile_quality_gate,
    build_lf_sales_order_profile_quality_gate,
)
from app.domain.analytics.source_binding import (
    LF_LOGISTICS_SHIPMENT_SOURCE_BINDING_TEMPLATE_V2,
    LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2,
)

OBSERVED_AT = datetime(2026, 8, 24, 12, tzinfo=UTC)
SALES_AS_OF = datetime(2025, 12, 31, 16, 42, 29, tzinfo=UTC)
LOGISTICS_AS_OF = datetime(2025, 12, 31, tzinfo=UTC)


def _count_observation(
    quality_metric_id: str,
    value: int,
    *,
    limitation_code: str | None = None,
) -> dict[str, object]:
    return {
        "quality_metric_id": quality_metric_id,
        "value": Decimal(value),
        "unit": "count",
        "status": "pass" if value == 0 or limitation_code is None else "warning",
        "limitation_code": limitation_code,
    }


def _sales_profile(
    *,
    row_count: int = 12,
    distinct_orders: int = 5,
    eligible_orders: int = 5,
    conflict_groups: int = 0,
) -> SingleSourceDataProfileV1:
    duplicate_rows = row_count - distinct_orders
    observations = (
        _count_observation("eligible_logical_fact_count", eligible_orders),
        _count_observation(
            "conflict_group_count",
            conflict_groups,
            limitation_code=(
                "ORDER_HEADER_CONFLICT_EXCLUDED" if conflict_groups else None
            ),
        ),
        _count_observation(
            "joined_duplicate_row_count",
            duplicate_rows,
            limitation_code=(
                "SOURCE_JOIN_DUPLICATE_ROWS_COLLAPSED" if duplicate_rows else None
            ),
        ),
    )
    return SingleSourceDataProfileV1.create(
        profile_id="profile:sales-lf-2024-2025",
        revision=1,
        profile_version="sales-lf-2024-2025.2026-08-24.1",
        profile_family=LF_ACCEPTANCE_PROFILE_FAMILY,
        source_system="sales_lf_2024_2025",
        source_role="sales",
        source_binding_version=LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2.binding_version,
        schema_fingerprint="a" * 64,
        content_fingerprint="b" * 64,
        source_observed_at=OBSERVED_AT,
        data_as_of=SALES_AS_OF,
        row_count=row_count,
        date_ranges=(
            {
                "time_role_id": "sales_order_period",
                "range_start": datetime(2024, 1, 2, 10, 18, 48, tzinfo=UTC),
                "range_end": SALES_AS_OF,
                "non_null_row_count": eligible_orders,
            },
        ),
        key_uniqueness=(
            {
                "semantic_key_id": "source_order_id",
                "observed_row_count": row_count,
                "distinct_key_count": distinct_orders,
                "null_key_count": 0,
                "duplicate_key_count": duplicate_rows,
                "is_unique": duplicate_rows == 0,
                "is_non_null": True,
            },
        ),
        data_quality=observations,
        limitations=tuple(
            item["limitation_code"]
            for item in observations
            if item["limitation_code"] is not None
        ),
    )


def _logistics_profile(
    *,
    row_count: int = 12,
    distinct_shipments: int = 3,
    eligible_shipments: int = 3,
    conflict_groups: int = 0,
    sentinel_count: int = 0,
    invalid_leave_out_count: int = 0,
    multivalue_count: int = 0,
) -> SingleSourceDataProfileV1:
    duplicate_rows = row_count - distinct_shipments
    observations = (
        _count_observation("eligible_logical_fact_count", eligible_shipments),
        _count_observation(
            "conflict_group_count",
            conflict_groups,
            limitation_code=("SHIPMENT_CONFLICT_EXCLUDED" if conflict_groups else None),
        ),
        _count_observation(
            "joined_duplicate_row_count",
            duplicate_rows,
            limitation_code=(
                "SOURCE_JOIN_DUPLICATE_ROWS_COLLAPSED" if duplicate_rows else None
            ),
        ),
        _count_observation(
            "invalid_date_sentinel_count",
            sentinel_count,
            limitation_code=("INVALID_DATE_SENTINEL" if sentinel_count else None),
        ),
        _count_observation(
            "invalid_leave_out_date_count",
            invalid_leave_out_count,
            limitation_code=("LEAVE_OUT_DATE_INVALID" if invalid_leave_out_count else None),
        ),
        _count_observation(
            "order_num_multivalue_cell_count",
            multivalue_count,
            limitation_code=(
                "ORDER_NUM_MULTIVALUE_UNRESOLVED" if multivalue_count else None
            ),
        ),
    )
    return SingleSourceDataProfileV1.create(
        profile_id="profile:logistics-lf-2024-2025",
        revision=1,
        profile_version="logistics-lf-2024-2025.2026-08-24.1",
        profile_family=LF_ACCEPTANCE_PROFILE_FAMILY,
        source_system="logistics_lf_2024_2025",
        source_role="logistics",
        source_binding_version=(
            LF_LOGISTICS_SHIPMENT_SOURCE_BINDING_TEMPLATE_V2.binding_version
        ),
        schema_fingerprint="c" * 64,
        content_fingerprint="d" * 64,
        source_observed_at=OBSERVED_AT,
        data_as_of=LOGISTICS_AS_OF,
        row_count=row_count,
        date_ranges=(
            {
                "time_role_id": "shipment_leave_out_period",
                "range_start": datetime(2024, 1, 1, tzinfo=UTC),
                "range_end": LOGISTICS_AS_OF,
                "non_null_row_count": eligible_shipments,
            },
        ),
        key_uniqueness=(
            {
                "semantic_key_id": "source_shipment_id",
                "observed_row_count": row_count,
                "distinct_key_count": distinct_shipments,
                "null_key_count": 0,
                "duplicate_key_count": duplicate_rows,
                "is_unique": duplicate_rows == 0,
                "is_non_null": True,
            },
        ),
        data_quality=observations,
        limitations=tuple(
            item["limitation_code"]
            for item in observations
            if item["limitation_code"] is not None
        ),
    )


def _policy(*, with_sentinel: bool = False) -> SalesLogisticsDataQualityPolicyV1:
    rules: tuple[dict[str, object], ...] = ()
    if with_sentinel:
        rules = (
            {
                "rule_id": "lf-invalid-1900-date.v1",
                "suspected_value": datetime(1900, 1, 1, tzinfo=UTC),
                "affected_time_role_ids": ("shipment_leave_out_period",),
                "disposition": "reject_time_aggregation",
                "limitation_code": "INVALID_DATE_SENTINEL",
            },
        )
    return SalesLogisticsDataQualityPolicyV1.create(
        policy_id="data-quality-policy:lf-acceptance",
        revision=1,
        policy_version="lf-acceptance.v1",
        sentinel_date_rules=rules,
    )


def test_lf_sales_safe_join_duplicates_fold_to_logical_order_grain() -> None:
    profile = _sales_profile()
    gate = build_lf_sales_order_profile_quality_gate(
        gate_id="data-quality-gate:lf-sales",
        revision=1,
        profile=profile,
        policy=_policy(),
    )

    assert gate.accepted_for_aggregation is True
    assert tuple(item.input_row_count for item in gate.grain_gates) == (5, 0, 0, 0)
    assert tuple(item.unique_row_count for item in gate.grain_gates) == (5, 0, 0, 0)
    assert gate.grain_gates[0].duplicate_row_count == 0
    assert gate.fact_row_count == 5
    gate.require_query_scope(
        data_profile_refs=(profile.to_ref(),),
        fact_grain="sales_order_head",
        dedupe_key_ids=("source_order_id",),
    )


def test_lf_sales_conflicts_exclude_only_affected_groups_without_business_keys() -> None:
    profile = _sales_profile(eligible_orders=4, conflict_groups=1)
    gate = build_lf_sales_order_profile_quality_gate(
        gate_id="data-quality-gate:lf-sales-conflict",
        revision=1,
        profile=profile,
        policy=_policy(),
    )

    assert gate.accepted_for_aggregation is True
    assert gate.grain_gates[0].input_row_count == 4
    conflict = next(item for item in gate.findings if item.code == "ORDER_HEADER_CONFLICT")
    assert conflict.severity == "warning"
    assert conflict.record_ref == "aggregate-scope"
    assert conflict.limitation_code == "ORDER_HEADER_CONFLICT_EXCLUDED"
    assert not any("RD" in item.record_ref for item in gate.findings)


def test_lf_sales_rejects_inconsistent_logical_group_closure() -> None:
    profile = _sales_profile(eligible_orders=4, conflict_groups=0)

    with pytest.raises(ValueError, match="do not close"):
        build_lf_sales_order_profile_quality_gate(
            gate_id="data-quality-gate:lf-sales-invalid",
            revision=1,
            profile=profile,
            policy=_policy(),
        )


def test_lf_logistics_twelve_joined_rows_fold_without_shipment_conflict() -> None:
    profile = _logistics_profile()
    gate = build_lf_logistics_shipment_profile_quality_gate(
        gate_id="data-quality-gate:lf-logistics",
        revision=1,
        profile=profile,
        policy=_policy(),
    )

    assert gate.accepted_for_aggregation is True
    assert tuple(item.input_row_count for item in gate.grain_gates) == (0, 0, 3, 0)
    assert tuple(item.unique_row_count for item in gate.grain_gates) == (0, 0, 3, 0)
    assert gate.grain_gates[2].duplicate_row_count == 0
    assert gate.deduplicated_bridge_pairs == ()
    assert any(
        item.code == "GRAIN_NOT_OBSERVED" and item.entity_kind == "bridge"
        for item in gate.findings
    )
    gate.require_query_scope(
        data_profile_refs=(profile.to_ref(),),
        fact_grain="logistics_shipment",
        dedupe_key_ids=("source_shipment_id",),
    )
    with pytest.raises(ValueError, match="does not observe"):
        gate.require_query_scope(
            data_profile_refs=(profile.to_ref(),),
            fact_grain="order_shipment_relation",
            dedupe_key_ids=("source_order_id", "source_shipment_id"),
        )


def test_lf_logistics_sentinel_is_excluded_with_profile_policy_limitation() -> None:
    profile = _logistics_profile(
        eligible_shipments=2,
        sentinel_count=1,
        invalid_leave_out_count=1,
    )
    gate = build_lf_logistics_shipment_profile_quality_gate(
        gate_id="data-quality-gate:lf-logistics-sentinel",
        revision=1,
        profile=profile,
        policy=_policy(with_sentinel=True),
    )

    assert gate.accepted_for_aggregation is True
    sentinel = next(item for item in gate.findings if item.code == "INVALID_DATE_SENTINEL")
    assert sentinel.record_ref == "aggregate-scope"
    assert sentinel.field_name == "leave_out_at"
    assert sentinel.limitation_code == "INVALID_DATE_SENTINEL"
    assert gate.grain_gates[2].input_row_count == 2
