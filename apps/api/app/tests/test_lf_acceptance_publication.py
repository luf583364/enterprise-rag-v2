from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.application.lf_acceptance_publication import (
    LfLogisticsAggregateObservation,
    LfSalesAggregateObservation,
    build_lf_logistics_data_profile,
    build_lf_sales_data_profile,
)


def _sales_observation(**overrides: object) -> LfSalesAggregateObservation:
    values: dict[str, object] = {
        "observed_at": datetime(2026, 8, 24, tzinfo=UTC),
        "schema_fingerprint": "a" * 64,
        "row_count": 52_436,
        "distinct_order_count": 52_436,
        "null_order_num_count": 0,
        "joined_duplicate_row_count": 0,
        "conflict_group_count": 0,
        "eligible_logical_fact_count": 52_436,
        "non_null_order_date_count": 52_436,
        "min_order_date": datetime(2024, 1, 2, 10, 18, 48, tzinfo=UTC),
        "max_order_date": datetime(2025, 12, 31, 16, 42, 29, tzinfo=UTC),
        "formal_status_order_count": 52_147,
        "excluded_status_order_count": 289,
        "null_total_amount_count": 0,
        "null_actual_payable_count": 0,
        "negative_total_amount_count": 0,
        "negative_actual_payable_count": 0,
    }
    values.update(overrides)
    return LfSalesAggregateObservation(**values)  # type: ignore[arg-type]


def _logistics_observation(**overrides: object) -> LfLogisticsAggregateObservation:
    values: dict[str, object] = {
        "observed_at": datetime(2026, 8, 24, tzinfo=UTC),
        "schema_fingerprint": "b" * 64,
        "row_count": 140_161,
        "distinct_shipment_count": 140_149,
        "null_express_num_count": 0,
        "joined_duplicate_row_count": 12,
        "conflict_group_count": 0,
        "eligible_logical_fact_count": 140_149,
        "non_null_leave_out_date_count": 140_149,
        "min_leave_out_date": datetime(2024, 1, 1, tzinfo=UTC),
        "max_leave_out_date": datetime(2025, 12, 31, tzinfo=UTC),
        "invalid_leave_out_date_count": 0,
        "invalid_date_sentinel_count": 0,
        "null_transport_tonne_count": 0,
        "negative_transport_tonne_count": 0,
        "order_num_multivalue_cell_count": 16_413,
        "receipt_upload_date_null_count": 14,
        "out_time_mismatch_count": 0,
    }
    values.update(overrides)
    return LfLogisticsAggregateObservation(**values)  # type: ignore[arg-type]


def test_sales_profile_freezes_exact_lf_source_and_aggregate_limitations() -> None:
    profile = build_lf_sales_data_profile(_sales_observation())

    assert profile.profile_family == "lf-acceptance.v1"
    assert profile.source_system == "sales_lf_2024_2025"
    assert profile.row_count == 52_436
    assert profile.data_as_of == datetime(2025, 12, 31, 16, 42, 29, tzinfo=UTC)
    assert profile.limitations == ("SALES_STATUS_OUTSIDE_FORMAL_BUCKET_EXCLUDED",)


def test_logistics_profile_preserves_join_and_bridge_limitations() -> None:
    profile = build_lf_logistics_data_profile(_logistics_observation())

    assert profile.profile_family == "lf-acceptance.v1"
    assert profile.source_system == "logistics_lf_2024_2025"
    assert profile.row_count == 140_161
    assert profile.data_as_of == datetime(2025, 12, 31, tzinfo=UTC)
    assert "SOURCE_JOIN_DUPLICATE_ROWS_COLLAPSED" in profile.limitations
    assert "ORDER_NUM_MULTIVALUE_UNRESOLVED" in profile.limitations
    assert "CARRIER_FREIGHT_RAW_SEMANTICS_UNCONFIRMED" in profile.limitations


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"joined_duplicate_row_count": 1}, "do not close"),
        ({"negative_total_amount_count": 1}, "not aggregation-safe"),
    ],
)
def test_sales_profile_rejects_non_closing_or_unsafe_observations(
    overrides: dict[str, object],
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        build_lf_sales_data_profile(_sales_observation(**overrides))


def test_logistics_profile_rejects_unsafe_tonne_observation() -> None:
    with pytest.raises(ValueError, match="not aggregation-safe"):
        build_lf_logistics_data_profile(
            _logistics_observation(negative_transport_tonne_count=1)
        )
