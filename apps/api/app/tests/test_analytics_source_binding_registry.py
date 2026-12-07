from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from app.application.data_services.analytics_source_binding_registry import (
    AnalyticsSourceBindingRegistryError,
    FileSystemAnalyticsSourceBindingRegistry,
)
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.analytics.data_profile import SingleSourceDataProfileV1
from app.domain.analytics.source_binding import P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2


def _profile(*, content_fingerprint: str = "b" * 64) -> SingleSourceDataProfileV1:
    now = datetime(2026, 8, 24, 12, tzinfo=UTC)
    return SingleSourceDataProfileV1.create(
        profile_id="profile:or-sales-observed-20260824",
        revision=1,
        profile_version="or-sales-observed.2026-08-24.1",
        profile_family="or-ep-operational.v1",
        source_system="or-sales-operational",
        source_role="sales",
        source_binding_version=P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2.binding_version,
        schema_fingerprint="a" * 64,
        content_fingerprint=content_fingerprint,
        source_observed_at=now,
        data_as_of=now,
        row_count=1,
        date_ranges=(
            {
                "time_role_id": "sales_order_period",
                "range_start": now,
                "range_end": now,
                "non_null_row_count": 1,
            },
        ),
        key_uniqueness=(
            {
                "semantic_key_id": "source_order_id",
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


def _binding():
    return P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2.publish(profile=_profile(), status="enabled")


def test_publish_and_load_retain_exact_profile_binding_closure(tmp_path: Path) -> None:
    registry = FileSystemAnalyticsSourceBindingRegistry(tmp_path)
    binding = _binding()

    ref = registry.publish(binding)
    loaded = registry.load(
        ref,
        expected_binding_version=binding.binding_version,
        expected_profile_ref=binding.profile_ref,
    )

    assert loaded == binding
    assert registry.publish(binding) == ref


def test_registry_rejects_missing_wrong_type_profile_or_tampered_binding(tmp_path: Path) -> None:
    registry = FileSystemAnalyticsSourceBindingRegistry(tmp_path)
    binding = _binding()
    ref = registry.publish(binding)

    with pytest.raises(AnalyticsSourceBindingRegistryError) as missing:
        registry.load(
            ref.model_copy(update={"artifact_id": "binding:missing"}),
            expected_binding_version=binding.binding_version,
            expected_profile_ref=binding.profile_ref,
        )
    assert missing.value.code == "ANALYTICS_SOURCE_BINDING_NOT_FOUND"

    with pytest.raises(AnalyticsSourceBindingRegistryError) as wrong_type:
        registry.load(
            VersionedArtifactRefV1(
                artifact_id=ref.artifact_id,
                artifact_schema_version="single-source-data-profile.v1",
                revision=ref.revision,
                artifact_hash=ref.artifact_hash,
            ),
            expected_binding_version=binding.binding_version,
            expected_profile_ref=binding.profile_ref,
        )
    assert wrong_type.value.code == "ANALYTICS_SOURCE_BINDING_TYPE_MISMATCH"

    with pytest.raises(AnalyticsSourceBindingRegistryError) as cross_profile:
        registry.load(
            ref,
            expected_binding_version=binding.binding_version,
            expected_profile_ref=_profile(content_fingerprint="c" * 64).to_ref(),
        )
    assert cross_profile.value.code == "ANALYTICS_SOURCE_BINDING_TYPE_MISMATCH"

    with pytest.raises(AnalyticsSourceBindingRegistryError) as forged:
        registry.publish(binding.model_copy(update={"content_hash": "0" * 64}))
    assert forged.value.code == "ANALYTICS_SOURCE_BINDING_INVALID"
