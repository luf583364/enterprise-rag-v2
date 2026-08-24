from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.analytics.data_profile import (
    CROSS_SOURCE_NOT_ATOMIC,
    LF_ACCEPTANCE_PROFILE_FAMILY,
    OR_EP_OPERATIONAL_PROFILE_FAMILY,
    CompositeDataProfileV1,
    DataQualityObservationV1,
    SingleSourceDataProfileV1,
)

HASH_A = "a" * 64
HASH_B = "b" * 64


def _single_values(source_system: str = "or-sales-operational") -> dict[str, object]:
    logistics = source_system == "ep-logistics-operational"
    validation = source_system.startswith("lf-")
    return {
        "profile_id": f"profile:{source_system}",
        "revision": 1,
        "profile_version": "2026-08-21.1",
        "profile_family": ("lf-validation.v1" if validation else OR_EP_OPERATIONAL_PROFILE_FAMILY),
        "source_system": source_system,
        "source_role": "logistics" if logistics or "logistics" in source_system else "sales",
        "source_binding_version": "binding.v1",
        "schema_fingerprint": HASH_A,
        "content_fingerprint": HASH_B,
        "source_observed_at": datetime(2026, 8, 21, 12, tzinfo=UTC),
        "data_as_of": datetime(2026, 8, 21, 11, tzinfo=UTC),
        "row_count": 10,
        "date_ranges": (
            {
                "time_role_id": (
                    "shipment_leave_out_period" if logistics else "sales_order_period"
                ),
                "range_start": datetime(2020, 1, 1, tzinfo=UTC),
                "range_end": datetime(2022, 1, 1, tzinfo=UTC),
                "non_null_row_count": 9,
            },
        ),
        "key_uniqueness": (
            {
                "semantic_key_id": ("source_shipment_id" if logistics else "source_order_id"),
                "observed_row_count": 10,
                "distinct_key_count": 10,
                "null_key_count": 0,
                "duplicate_key_count": 0,
                "is_unique": True,
                "is_non_null": True,
            },
        ),
        "data_quality": (
            {
                "quality_metric_id": "key_valid_ratio",
                "value": Decimal("1.000"),
                "unit": "ratio",
                "status": "pass",
            },
        ),
        "limitations": (),
    }


def _composite_values() -> dict[str, object]:
    return {
        "profile_id": "profile:or-ep-operational",
        "revision": 1,
        "profile_version": "2026-08-21.1",
        "profile_family": OR_EP_OPERATIONAL_PROFILE_FAMILY,
        "members": (
            SingleSourceDataProfileV1.create(**_single_values()),
            SingleSourceDataProfileV1.create(**_single_values("ep-logistics-operational")),
        ),
        "atomic_snapshot": False,
        "limitations": (CROSS_SOURCE_NOT_ATOMIC,),
    }


def test_single_source_hash_is_canonical_and_deterministic() -> None:
    first = SingleSourceDataProfileV1.create(**_single_values())
    reordered = dict(reversed(tuple(_single_values().items())))
    second = SingleSourceDataProfileV1.create(**reordered)

    assert first == second
    assert first.content_hash == second.content_hash
    assert isinstance(first.to_ref(), VersionedArtifactRefV1)
    assert first.to_ref().artifact_hash == first.content_hash
    assert "profile_family" not in VersionedArtifactRefV1.model_fields
    with pytest.raises(ValidationError):
        first.row_count = 11


@pytest.mark.parametrize(
    ("source_system", "source_role"),
    (
        ("sales_lf_2024_2025", "sales"),
        ("logistics_lf_2024_2025", "logistics"),
    ),
)
def test_lf_acceptance_profile_family_is_closed_to_exact_source_system_and_role(
    source_system: str,
    source_role: str,
) -> None:
    values = _single_values()
    values.update(
        profile_family=LF_ACCEPTANCE_PROFILE_FAMILY,
        source_system=source_system,
        source_role=source_role,
    )

    profile = SingleSourceDataProfileV1.create(**values)

    assert profile.profile_family == LF_ACCEPTANCE_PROFILE_FAMILY
    assert profile.source_system == source_system
    assert profile.source_role == source_role


def test_lf_acceptance_source_cannot_use_validation_family() -> None:
    values = _single_values()
    values.update(
        profile_family="lf-validation.v1",
        source_system="sales_lf_2024_2025",
        source_role="sales",
    )

    with pytest.raises(ValidationError, match="source system, profile family"):
        SingleSourceDataProfileV1.create(**values)


@pytest.mark.parametrize(
    ("field", "replacement"),
    (
        ("profile_version", "2026-08-21.2"),
        ("source_binding_version", "binding.v2"),
        ("schema_fingerprint", "c" * 64),
        ("content_fingerprint", "d" * 64),
    ),
)
def test_any_source_version_or_fingerprint_change_changes_hash(
    field: str, replacement: str
) -> None:
    baseline = SingleSourceDataProfileV1.create(**_single_values())
    changed_values = _single_values()
    changed_values[field] = replacement

    assert SingleSourceDataProfileV1.create(**changed_values).content_hash != baseline.content_hash


def test_or_and_ep_same_family_form_explicit_non_atomic_composite() -> None:
    composite = CompositeDataProfileV1.create(**_composite_values())

    assert composite.atomic_snapshot is False
    assert {member.source_role for member in composite.members} == {"sales", "logistics"}
    assert CROSS_SOURCE_NOT_ATOMIC in composite.limitations
    assert isinstance(composite.to_ref(), VersionedArtifactRefV1)
    assert composite.to_ref().artifact_schema_version == "composite-data-profile.v1"


def test_runtime_lineage_accepts_single_and_composite_profile_refs_directly() -> None:
    single = SingleSourceDataProfileV1.create(**_single_values())
    composite = CompositeDataProfileV1.create(**_composite_values())

    lineage = RuntimeLineageRefV1.build(
        release_id="release-2026.08.21",
        runtime_data_profile_refs=(single.to_ref(), composite.to_ref()),
        capability_registry_version="capability-registry.1",
        source_binding_versions=("source-binding.sales.1", "source-binding.composite.1"),
        policy_snapshot_version="policy-snapshot.1",
    )

    assert lineage.runtime_data_profile_refs == (single.to_ref(), composite.to_ref())
    assert lineage.lineage_hash == lineage.computed_lineage_hash


def test_composite_hash_changes_when_member_version_or_fingerprint_changes() -> None:
    baseline = CompositeDataProfileV1.create(**_composite_values())
    changed_source = _single_values("ep-logistics-operational")
    changed_source["content_fingerprint"] = "e" * 64
    changed = _composite_values()
    changed["members"] = (
        SingleSourceDataProfileV1.create(**_single_values()),
        SingleSourceDataProfileV1.create(**changed_source),
    )

    assert CompositeDataProfileV1.create(**changed).content_hash != baseline.content_hash


def test_different_profile_families_cannot_be_composed() -> None:
    values = _composite_values()
    values["members"] = (
        SingleSourceDataProfileV1.create(**_single_values()),
        SingleSourceDataProfileV1.create(**_single_values("lf-logistics-validation")),
    )

    with pytest.raises(ValidationError, match="exactly one profile family"):
        CompositeDataProfileV1.create(**values)


def test_cross_source_composite_cannot_claim_atomic_snapshot() -> None:
    values = _composite_values()
    values["atomic_snapshot"] = True

    with pytest.raises(ValidationError):
        CompositeDataProfileV1.create(**values)


@pytest.mark.parametrize(
    "missing_field",
    (
        "profile_family",
        "source_binding_version",
        "schema_fingerprint",
        "content_fingerprint",
        "source_observed_at",
        "data_as_of",
        "row_count",
        "date_ranges",
        "key_uniqueness",
        "data_quality",
        "limitations",
    ),
)
def test_single_source_missing_governance_field_fails_closed(missing_field: str) -> None:
    values = deepcopy(_single_values())
    del values[missing_field]

    with pytest.raises(ValidationError):
        SingleSourceDataProfileV1.create(**values)


def test_naive_source_observation_time_fails_closed() -> None:
    values = _single_values()
    values["source_observed_at"] = datetime(2026, 8, 21, 12)

    with pytest.raises(ValidationError, match="timezone-aware"):
        SingleSourceDataProfileV1.create(**values)


def test_stored_hash_cannot_be_tampered() -> None:
    serialized = SingleSourceDataProfileV1.create(**_single_values()).model_dump()
    serialized["content_hash"] = "f" * 64

    with pytest.raises(ValidationError, match="content hash mismatch"):
        SingleSourceDataProfileV1.model_validate(serialized)


@pytest.mark.parametrize("value", (1.0, float("nan"), float("inf")))
def test_data_quality_decimal_rejects_every_float_before_coercion(value: float) -> None:
    with pytest.raises(ValidationError, match="must not use float"):
        DataQualityObservationV1(
            quality_metric_id="key_valid_ratio",
            value=value,
            unit="ratio",
            status="pass",
        )


@pytest.mark.parametrize("value", (Decimal("NaN"), Decimal("Infinity")))
def test_data_quality_decimal_must_be_finite(value: Decimal) -> None:
    with pytest.raises(ValidationError, match="finite number"):
        DataQualityObservationV1(
            quality_metric_id="key_valid_ratio",
            value=value,
            unit="ratio",
            status="pass",
        )
