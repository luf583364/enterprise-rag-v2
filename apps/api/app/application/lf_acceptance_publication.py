"""Pure builders for the owner-approved LF 2024-2025 acceptance artifacts.

This module has no Oracle, registry, runtime-selection, Chat, or delivery I/O.
It converts validated aggregate-only observations into the existing
``SingleSourceDataProfileV1`` contract.  SourceBinding and DQ Gate publication
remain in their existing registries.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from decimal import ROUND_HALF_EVEN, Decimal, localcontext

from app.domain.analytics.data_profile import (
    LF_ACCEPTANCE_PROFILE_FAMILY,
    SingleSourceDataProfileV1,
)
from app.domain.analytics.source_binding import (
    LF_LOGISTICS_SHIPMENT_SOURCE_BINDING_TEMPLATE_V2,
    LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2,
)
from app.domain.query_routing.hashing import canonical_sha256

SALES_LF_SOURCE_ID = "sales_lf_2024_2025"
LOGISTICS_LF_SOURCE_ID = "logistics_lf_2024_2025"
SOURCE_JOIN_DUPLICATE_ROWS_COLLAPSED = "SOURCE_JOIN_DUPLICATE_ROWS_COLLAPSED"
SALES_STATUS_OUTSIDE_FORMAL_BUCKET_EXCLUDED = (
    "SALES_STATUS_OUTSIDE_FORMAL_BUCKET_EXCLUDED"
)
ORDER_NUM_MULTIVALUE_UNRESOLVED = "ORDER_NUM_MULTIVALUE_UNRESOLVED"
RECEIPT_UPLOAD_DATE_NULL = "RECEIPT_UPLOAD_DATE_NULL"
CARRIER_FREIGHT_RAW_SEMANTICS_UNCONFIRMED = (
    "CARRIER_FREIGHT_RAW_SEMANTICS_UNCONFIRMED"
)
_RATIO_QUANTUM = Decimal("0.000000000001")


def _aware(value: datetime) -> bool:
    return value.tzinfo is not None and value.utcoffset() is not None


@dataclass(frozen=True, slots=True)
class LfSalesAggregateObservation:
    observed_at: datetime
    schema_fingerprint: str
    row_count: int
    distinct_order_count: int
    null_order_num_count: int
    joined_duplicate_row_count: int
    conflict_group_count: int
    eligible_logical_fact_count: int
    non_null_order_date_count: int
    min_order_date: datetime
    max_order_date: datetime
    formal_status_order_count: int
    excluded_status_order_count: int
    null_total_amount_count: int
    null_actual_payable_count: int
    negative_total_amount_count: int
    negative_actual_payable_count: int

    def __post_init__(self) -> None:
        counts = tuple(
            value
            for name, value in asdict(self).items()
            if name.endswith("_count") or name.endswith("_row_count")
        )
        if any(isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in counts):
            raise ValueError("LF sales observation counts must be non-negative integers")
        if not _aware(self.observed_at) or not _aware(self.min_order_date) or not _aware(
            self.max_order_date
        ):
            raise ValueError("LF sales observation timestamps must be timezone-aware")
        if self.max_order_date < self.min_order_date or self.max_order_date > self.observed_at:
            raise ValueError("LF sales observation date range is invalid")
        non_null_keys = self.row_count - self.null_order_num_count
        if (
            self.distinct_order_count > non_null_keys
            or self.joined_duplicate_row_count != non_null_keys - self.distinct_order_count
            or self.eligible_logical_fact_count + self.conflict_group_count
            != self.distinct_order_count
            or self.formal_status_order_count + self.excluded_status_order_count
            != self.eligible_logical_fact_count
            or self.non_null_order_date_count > self.row_count
        ):
            raise ValueError("LF sales observation counts do not close")


@dataclass(frozen=True, slots=True)
class LfLogisticsAggregateObservation:
    observed_at: datetime
    schema_fingerprint: str
    row_count: int
    distinct_shipment_count: int
    null_express_num_count: int
    joined_duplicate_row_count: int
    conflict_group_count: int
    eligible_logical_fact_count: int
    non_null_leave_out_date_count: int
    min_leave_out_date: datetime
    max_leave_out_date: datetime
    invalid_leave_out_date_count: int
    invalid_date_sentinel_count: int
    null_transport_tonne_count: int
    negative_transport_tonne_count: int
    order_num_multivalue_cell_count: int
    receipt_upload_date_null_count: int
    out_time_mismatch_count: int

    def __post_init__(self) -> None:
        counts = tuple(
            value
            for name, value in asdict(self).items()
            if name.endswith("_count") or name.endswith("_row_count")
        )
        if any(isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in counts):
            raise ValueError("LF logistics observation counts must be non-negative integers")
        if not _aware(self.observed_at) or not _aware(
            self.min_leave_out_date
        ) or not _aware(self.max_leave_out_date):
            raise ValueError("LF logistics observation timestamps must be timezone-aware")
        if (
            self.max_leave_out_date < self.min_leave_out_date
            or self.max_leave_out_date > self.observed_at
        ):
            raise ValueError("LF logistics observation date range is invalid")
        non_null_keys = self.row_count - self.null_express_num_count
        if (
            self.distinct_shipment_count > non_null_keys
            or self.joined_duplicate_row_count
            != non_null_keys - self.distinct_shipment_count
            or self.eligible_logical_fact_count + self.conflict_group_count
            != self.distinct_shipment_count
            or self.non_null_leave_out_date_count > self.row_count
            or self.invalid_leave_out_date_count > self.row_count
            or self.invalid_date_sentinel_count > self.non_null_leave_out_date_count
        ):
            raise ValueError("LF logistics observation counts do not close")


def _ratio(numerator: int, denominator: int) -> Decimal:
    if denominator <= 0:
        raise ValueError("LF profile ratio denominator must be positive")
    precision = max(38, len(str(abs(numerator))) + len(str(abs(denominator))) + 16)
    with localcontext() as context:
        context.prec = precision
        context.rounding = ROUND_HALF_EVEN
        return (Decimal(numerator) / Decimal(denominator)).quantize(_RATIO_QUANTUM)


def _observation_fingerprint(observation: object) -> str:
    payload = {
        key: value.isoformat() if isinstance(value, datetime) else value
        for key, value in asdict(observation).items()
    }
    return canonical_sha256(payload)


def _quality(
    metric_id: str,
    value: Decimal | int,
    *,
    unit: str = "count",
    limitation: str | None = None,
    status: str | None = None,
) -> dict[str, object]:
    return {
        "quality_metric_id": metric_id,
        "value": Decimal(value),
        "unit": unit,
        "status": status or ("pass" if limitation is None else "warning"),
        "limitation_code": limitation,
    }


def build_lf_sales_data_profile(
    observation: LfSalesAggregateObservation,
    *,
    profile_id: str = "profile:sales-lf-2024-2025",
    profile_version: str = "sales-lf-2024-2025.2026-08-24.v1",
    revision: int = 1,
) -> SingleSourceDataProfileV1:
    """Build the sales raw-candidate profile without hiding header conflicts."""

    if any(
        (
            observation.null_total_amount_count,
            observation.null_actual_payable_count,
            observation.negative_total_amount_count,
            observation.negative_actual_payable_count,
        )
    ):
        raise ValueError("LF sales amount observations are not aggregation-safe")
    limitations: list[str] = []
    quality = [
        _quality(
            "source_order_id_valid_ratio",
            _ratio(
                observation.row_count - observation.null_order_num_count,
                observation.row_count,
            ),
            unit="ratio",
            limitation=("SOURCE_ORDER_ID_NULL" if observation.null_order_num_count else None),
            status="fail" if observation.null_order_num_count else "pass",
        ),
        _quality(
            "source_order_id_unique_ratio",
            _ratio(
                observation.distinct_order_count,
                observation.row_count - observation.null_order_num_count,
            ),
            unit="ratio",
            limitation=(
                SOURCE_JOIN_DUPLICATE_ROWS_COLLAPSED
                if observation.joined_duplicate_row_count
                else None
            ),
        ),
        _quality("eligible_logical_fact_count", observation.eligible_logical_fact_count),
        _quality(
            "conflict_group_count",
            observation.conflict_group_count,
            limitation=(
                "ORDER_HEADER_CONFLICT_EXCLUDED"
                if observation.conflict_group_count
                else None
            ),
        ),
        _quality(
            "joined_duplicate_row_count",
            observation.joined_duplicate_row_count,
            limitation=(
                SOURCE_JOIN_DUPLICATE_ROWS_COLLAPSED
                if observation.joined_duplicate_row_count
                else None
            ),
        ),
        _quality(
            "sales_order_period_valid_ratio",
            _ratio(observation.non_null_order_date_count, observation.row_count),
            unit="ratio",
            limitation=(
                "SALES_ORDER_PERIOD_NULL"
                if observation.non_null_order_date_count != observation.row_count
                else None
            ),
            status=(
                "fail"
                if observation.non_null_order_date_count != observation.row_count
                else "pass"
            ),
        ),
        _quality(
            "formal_status_excluded_count",
            observation.excluded_status_order_count,
            limitation=(
                SALES_STATUS_OUTSIDE_FORMAL_BUCKET_EXCLUDED
                if observation.excluded_status_order_count
                else None
            ),
        ),
        _quality("null_total_amount_count", observation.null_total_amount_count),
        _quality("null_actual_payable_count", observation.null_actual_payable_count),
        _quality("negative_total_amount_count", observation.negative_total_amount_count),
        _quality(
            "negative_actual_payable_count",
            observation.negative_actual_payable_count,
        ),
    ]
    limitations.extend(
        item["limitation_code"]
        for item in quality
        if item["limitation_code"] is not None
    )
    return SingleSourceDataProfileV1.create(
        profile_id=profile_id,
        revision=revision,
        profile_version=profile_version,
        profile_family=LF_ACCEPTANCE_PROFILE_FAMILY,
        source_system=SALES_LF_SOURCE_ID,
        source_role="sales",
        source_binding_version=LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2.binding_version,
        schema_fingerprint=observation.schema_fingerprint,
        content_fingerprint=_observation_fingerprint(observation),
        source_observed_at=observation.observed_at,
        data_as_of=observation.max_order_date,
        row_count=observation.row_count,
        date_ranges=(
            {
                "time_role_id": "sales_order_period",
                "range_start": observation.min_order_date,
                "range_end": observation.max_order_date,
                "non_null_row_count": observation.non_null_order_date_count,
            },
        ),
        key_uniqueness=(
            {
                "semantic_key_id": "source_order_id",
                "observed_row_count": observation.row_count,
                "distinct_key_count": observation.distinct_order_count,
                "null_key_count": observation.null_order_num_count,
                "duplicate_key_count": observation.joined_duplicate_row_count,
                "is_unique": observation.joined_duplicate_row_count == 0,
                "is_non_null": observation.null_order_num_count == 0,
            },
        ),
        data_quality=tuple(quality),
        limitations=tuple(sorted(set(limitations))),
    )


def build_lf_logistics_data_profile(
    observation: LfLogisticsAggregateObservation,
    *,
    profile_id: str = "profile:logistics-lf-2024-2025",
    profile_version: str = "logistics-lf-2024-2025.2026-08-24.v1",
    revision: int = 1,
) -> SingleSourceDataProfileV1:
    """Build the joined-candidate profile while retaining safe-collapse evidence."""

    if observation.null_transport_tonne_count or observation.negative_transport_tonne_count:
        raise ValueError("LF logistics tonne observations are not aggregation-safe")
    duplicate_limitation = (
        SOURCE_JOIN_DUPLICATE_ROWS_COLLAPSED
        if observation.joined_duplicate_row_count
        else None
    )
    quality = [
        _quality(
            "source_shipment_id_valid_ratio",
            _ratio(
                observation.row_count - observation.null_express_num_count,
                observation.row_count,
            ),
            unit="ratio",
            limitation=(
                "SOURCE_SHIPMENT_ID_NULL" if observation.null_express_num_count else None
            ),
            status="fail" if observation.null_express_num_count else "pass",
        ),
        _quality(
            "source_shipment_id_unique_ratio",
            _ratio(
                observation.distinct_shipment_count,
                observation.row_count - observation.null_express_num_count,
            ),
            unit="ratio",
            limitation=duplicate_limitation,
        ),
        _quality("eligible_logical_fact_count", observation.eligible_logical_fact_count),
        _quality(
            "conflict_group_count",
            observation.conflict_group_count,
            limitation=(
                "SHIPMENT_CONFLICT_EXCLUDED" if observation.conflict_group_count else None
            ),
        ),
        _quality(
            "joined_duplicate_row_count",
            observation.joined_duplicate_row_count,
            limitation=duplicate_limitation,
        ),
        _quality(
            "invalid_date_sentinel_count",
            observation.invalid_date_sentinel_count,
            limitation=(
                "INVALID_DATE_SENTINEL"
                if observation.invalid_date_sentinel_count
                else None
            ),
        ),
        _quality(
            "invalid_leave_out_date_count",
            observation.invalid_leave_out_date_count,
            limitation=(
                "LEAVE_OUT_DATE_INVALID"
                if observation.invalid_leave_out_date_count
                else None
            ),
        ),
        _quality(
            "actual_outbound_transport_tonne_valid_ratio",
            _ratio(
                observation.row_count - observation.null_transport_tonne_count,
                observation.row_count,
            ),
            unit="ratio",
            limitation=(
                "ACTUAL_OUTBOUND_TRANSPORT_TONNE_NULL"
                if observation.null_transport_tonne_count
                else None
            ),
            status="fail" if observation.null_transport_tonne_count else "pass",
        ),
        _quality(
            "negative_transport_tonne_count",
            observation.negative_transport_tonne_count,
            limitation=(
                "ACTUAL_OUTBOUND_TRANSPORT_TONNE_NEGATIVE"
                if observation.negative_transport_tonne_count
                else None
            ),
            status="fail" if observation.negative_transport_tonne_count else "pass",
        ),
        _quality(
            "order_num_multivalue_cell_count",
            observation.order_num_multivalue_cell_count,
            limitation=(
                ORDER_NUM_MULTIVALUE_UNRESOLVED
                if observation.order_num_multivalue_cell_count
                else None
            ),
        ),
        _quality(
            "receipt_upload_date_null_count",
            observation.receipt_upload_date_null_count,
            limitation=(
                RECEIPT_UPLOAD_DATE_NULL
                if observation.receipt_upload_date_null_count
                else None
            ),
        ),
        _quality("out_time_mismatch_count", observation.out_time_mismatch_count),
        _quality(
            "carrier_freight_semantics_confirmed_ratio",
            0,
            unit="ratio",
            limitation=CARRIER_FREIGHT_RAW_SEMANTICS_UNCONFIRMED,
            status="unconfirmed",
        ),
    ]
    limitations = tuple(
        sorted(
            {
                str(item["limitation_code"])
                for item in quality
                if item["limitation_code"] is not None
            }
        )
    )
    return SingleSourceDataProfileV1.create(
        profile_id=profile_id,
        revision=revision,
        profile_version=profile_version,
        profile_family=LF_ACCEPTANCE_PROFILE_FAMILY,
        source_system=LOGISTICS_LF_SOURCE_ID,
        source_role="logistics",
        source_binding_version=(
            LF_LOGISTICS_SHIPMENT_SOURCE_BINDING_TEMPLATE_V2.binding_version
        ),
        schema_fingerprint=observation.schema_fingerprint,
        content_fingerprint=_observation_fingerprint(observation),
        source_observed_at=observation.observed_at,
        data_as_of=observation.max_leave_out_date,
        row_count=observation.row_count,
        date_ranges=(
            {
                "time_role_id": "shipment_leave_out_period",
                "range_start": observation.min_leave_out_date,
                "range_end": observation.max_leave_out_date,
                "non_null_row_count": observation.non_null_leave_out_date_count,
            },
        ),
        key_uniqueness=(
            {
                "semantic_key_id": "source_shipment_id",
                "observed_row_count": observation.row_count,
                "distinct_key_count": observation.distinct_shipment_count,
                "null_key_count": observation.null_express_num_count,
                "duplicate_key_count": observation.joined_duplicate_row_count,
                "is_unique": observation.joined_duplicate_row_count == 0,
                "is_non_null": observation.null_express_num_count == 0,
            },
        ),
        data_quality=tuple(quality),
        limitations=limitations,
    )


__all__ = [
    "LfLogisticsAggregateObservation",
    "LfSalesAggregateObservation",
    "build_lf_logistics_data_profile",
    "build_lf_sales_data_profile",
]
