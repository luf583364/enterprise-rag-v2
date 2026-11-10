from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from app.application.data_services import (
    analytics_data_quality_gate_registry as gate_registry_module,
)
from app.application.data_services.analytics_data_quality_gate_registry import (
    AnalyticsDataQualityGateRegistryError,
    FileSystemAnalyticsDataQualityGateRegistry,
)
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.analytics.data_profile import (
    CROSS_SOURCE_NOT_ATOMIC,
    CompositeDataProfileV1,
    SingleSourceDataProfileV1,
)
from app.domain.analytics.data_quality import (
    SalesLogisticsDataQualityPolicyV1,
    build_sales_order_profile_quality_gate,
)
from app.domain.analytics.source_binding import P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2

OBSERVED_AT = datetime(2026, 8, 21, 12, tzinfo=UTC)
DATA_AS_OF = datetime(2022, 6, 6, 8, tzinfo=UTC)


def _profile(**updates: object) -> SingleSourceDataProfileV1:
    values: dict[str, object] = {
        "profile_id": "profile:or-sales-quality-observed",
        "revision": 1,
        "profile_version": "or-sales-quality.2026-08-21.1",
        "profile_family": "or-ep-operational.v1",
        "source_system": "or-sales-operational",
        "source_role": "sales",
        "source_binding_version": P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2.binding_version,
        "schema_fingerprint": "a" * 64,
        "content_fingerprint": "b" * 64,
        "source_observed_at": OBSERVED_AT,
        "data_as_of": DATA_AS_OF,
        "row_count": 2,
        "date_ranges": (
            {
                "time_role_id": "sales_order_period",
                "range_start": datetime(2020, 1, 1, tzinfo=UTC),
                "range_end": DATA_AS_OF,
                "non_null_row_count": 2,
            },
        ),
        "key_uniqueness": (
            {
                "semantic_key_id": "source_order_id",
                "observed_row_count": 2,
                "distinct_key_count": 2,
                "null_key_count": 0,
                "duplicate_key_count": 0,
                "is_unique": True,
                "is_non_null": True,
            },
        ),
        "data_quality": tuple(
            {
                "quality_metric_id": quality_id,
                "value": Decimal("1"),
                "unit": "ratio",
                "status": "pass",
            }
            for quality_id in (
                "source_order_id_valid_ratio",
                "source_order_id_unique_ratio",
                "sales_order_period_valid_ratio",
            )
        ),
        "limitations": (),
    }
    values.update(updates)
    return SingleSourceDataProfileV1.create(**values)


def _policy(
    *,
    policy_version: str = "or-profile-quality.v1",
    sentinel_date_rules: tuple[dict[str, object], ...] = (),
) -> SalesLogisticsDataQualityPolicyV1:
    return SalesLogisticsDataQualityPolicyV1.create(
        policy_id="data-quality-policy:or-profile-observation",
        revision=1,
        policy_version=policy_version,
        sentinel_date_rules=sentinel_date_rules,
    )


def _gate(
    *,
    profile: SingleSourceDataProfileV1 | None = None,
    policy: SalesLogisticsDataQualityPolicyV1 | None = None,
    revision: int = 1,
):
    return build_sales_order_profile_quality_gate(
        gate_id="data-quality-gate:or-sales-profile",
        revision=revision,
        profile=profile or _profile(),
        policy=policy or _policy(),
    )


def test_profile_builder_projects_only_observed_sales_order_quality() -> None:
    profile = _profile()
    policy = _policy()
    first = _gate(profile=profile, policy=policy)
    second = _gate(profile=profile, policy=policy)

    assert first == second
    assert first.to_ref() == second.to_ref()
    assert first.data_profile_refs == (profile.to_ref(),)
    assert first.policy_ref == policy.to_ref()
    assert first.accepted_for_aggregation is True
    assert tuple(item.entity_kind for item in first.grain_gates) == (
        "sales_order",
        "sales_order_item",
        "logistics_shipment",
        "bridge",
    )
    assert tuple(item.input_row_count for item in first.grain_gates) == (2, 0, 0, 0)
    assert tuple(item.unique_row_count for item in first.grain_gates) == (2, 0, 0, 0)
    assert first.fact_row_count == 2
    assert first.child_relation_row_count == 0
    assert {item.entity_kind for item in first.findings} == {
        "sales_order_item",
        "logistics_shipment",
        "bridge",
    }
    assert {item.code for item in first.findings} == {"GRAIN_NOT_OBSERVED"}
    assert first.deduplicated_bridge_pairs == ()
    first.require_query_scope(
        data_profile_refs=(profile.to_ref(),),
        fact_grain="sales_order_head",
        dedupe_key_ids=("source_order_id",),
    )
    with pytest.raises(ValueError, match="does not observe"):
        first.require_query_scope(
            data_profile_refs=(profile.to_ref(),),
            fact_grain="sales_order_item",
            dedupe_key_ids=("source_order_item_id",),
        )


@pytest.mark.parametrize(
    "profile",
    (
        _profile(
            row_count=0,
            date_ranges=(
                {
                    "time_role_id": "sales_order_period",
                    "range_start": DATA_AS_OF,
                    "range_end": DATA_AS_OF,
                    "non_null_row_count": 0,
                },
            ),
            key_uniqueness=(
                {
                    "semantic_key_id": "source_order_id",
                    "observed_row_count": 0,
                    "distinct_key_count": 0,
                    "null_key_count": 0,
                    "duplicate_key_count": 0,
                    "is_unique": True,
                    "is_non_null": True,
                },
            ),
        ),
        _profile(
            key_uniqueness=(
                {
                    "semantic_key_id": "source_order_id",
                    "observed_row_count": 2,
                    "distinct_key_count": 1,
                    "null_key_count": 0,
                    "duplicate_key_count": 1,
                    "is_unique": False,
                    "is_non_null": True,
                },
            ),
        ),
        _profile(
            key_uniqueness=(
                {
                    "semantic_key_id": "source_order_id",
                    "observed_row_count": 2,
                    "distinct_key_count": 1,
                    "null_key_count": 1,
                    "duplicate_key_count": 0,
                    "is_unique": True,
                    "is_non_null": False,
                },
            ),
        ),
    ),
    ids=("empty", "duplicate", "null"),
)
def test_profile_builder_rejects_empty_duplicate_and_null_key_observations(
    profile: SingleSourceDataProfileV1,
) -> None:
    with pytest.raises(ValueError):
        _gate(profile=profile)


def test_profile_builder_rejects_wrong_source_family_binding_and_composite() -> None:
    lf_profile = _profile(
        profile_id="profile:lf-sales",
        profile_version="lf-sales.v1",
        profile_family="lf-validation.v1",
        source_system="lf-sales-validation",
        source_binding_version="lf-sales-binding.v1",
    )
    wrong_binding = _profile(source_binding_version="or-order-wrong.v1")
    logistics = _profile(
        profile_id="profile:ep-logistics",
        profile_version="ep-logistics.v1",
        source_system="ep-logistics-operational",
        source_role="logistics",
        source_binding_version="ep-expressorder-logistics-shipment.v1",
    )
    composite = CompositeDataProfileV1.create(
        profile_id="profile:or-ep-composite",
        revision=1,
        profile_version="or-ep-composite.v1",
        profile_family="or-ep-operational.v1",
        members=(_profile(), logistics),
        limitations=(CROSS_SOURCE_NOT_ATOMIC,),
    )

    for profile in (lf_profile, wrong_binding, logistics, composite):
        with pytest.raises(ValueError):
            build_sales_order_profile_quality_gate(
                gate_id="data-quality-gate:invalid",
                revision=1,
                profile=profile,  # type: ignore[arg-type]
                policy=_policy(),
            )


def test_profile_builder_rejects_incomplete_date_quality_and_unexecuted_policy() -> None:
    incomplete_date = _profile(
        date_ranges=(
            {
                "time_role_id": "sales_order_period",
                "range_start": datetime(2020, 1, 1, tzinfo=UTC),
                "range_end": DATA_AS_OF,
                "non_null_row_count": 1,
            },
        )
    )
    missing_signal = _profile(data_quality=_profile().data_quality[:2])
    sentinel_policy = _policy(
        sentinel_date_rules=(
            {
                "rule_id": "sentinel-1900",
                "suspected_value": datetime(1900, 1, 1, tzinfo=UTC),
                "affected_time_role_ids": ("sales_order_period",),
                "disposition": "reject_time_aggregation",
                "limitation_code": "SUSPECTED_1900_DATE",
            },
        )
    )

    with pytest.raises(ValueError, match="sales_order_period"):
        _gate(profile=incomplete_date)
    with pytest.raises(ValueError, match="quality observations"):
        _gate(profile=missing_signal)
    with pytest.raises(ValueError, match="unexecuted row-level"):
        _gate(policy=sentinel_policy)


def test_profile_builder_rejects_forged_profile_and_policy_hashes() -> None:
    profile = _profile().model_copy(update={"content_hash": "0" * 64})
    policy = _policy().model_copy(update={"content_hash": "0" * 64})

    with pytest.raises(ValueError):
        _gate(profile=profile)
    with pytest.raises(ValueError):
        _gate(policy=policy)


def test_registry_publishes_idempotently_and_loads_exact_gate(tmp_path: Path) -> None:
    registry = FileSystemAnalyticsDataQualityGateRegistry(tmp_path)
    gate = _gate()

    ref = registry.publish(gate)
    assert registry.publish(gate) == ref
    restored = registry.load(
        ref,
        expected_data_profile_refs=gate.data_profile_refs,
        expected_policy_ref=gate.policy_ref,
    )

    assert restored == gate
    assert restored.to_ref() == ref
    assert registry.artifact_path(ref).is_file()
    assert not tuple(tmp_path.rglob("*.tmp"))


def test_registry_rejects_missing_wrong_type_tamper_and_cross_profile(tmp_path: Path) -> None:
    registry = FileSystemAnalyticsDataQualityGateRegistry(tmp_path)
    gate = _gate()
    ref = gate.to_ref()

    with pytest.raises(AnalyticsDataQualityGateRegistryError) as missing:
        registry.load(
            ref,
            expected_data_profile_refs=gate.data_profile_refs,
            expected_policy_ref=gate.policy_ref,
        )
    assert missing.value.code == "ANALYTICS_DATA_QUALITY_GATE_NOT_FOUND"

    wrong_type = VersionedArtifactRefV1(
        artifact_id=ref.artifact_id,
        artifact_schema_version="single-source-data-profile.v1",
        revision=ref.revision,
        artifact_hash=ref.artifact_hash,
    )
    with pytest.raises(AnalyticsDataQualityGateRegistryError) as type_mismatch:
        registry.load(
            wrong_type,
            expected_data_profile_refs=gate.data_profile_refs,
            expected_policy_ref=gate.policy_ref,
        )
    assert type_mismatch.value.code == "ANALYTICS_DATA_QUALITY_GATE_TYPE_MISMATCH"

    registry.publish(gate)
    path = registry.artifact_path(ref)
    wrong_hash = ref.model_copy(update={"artifact_hash": "0" * 64})
    with pytest.raises(AnalyticsDataQualityGateRegistryError) as hash_mismatch:
        registry.load(
            wrong_hash,
            expected_data_profile_refs=gate.data_profile_refs,
            expected_policy_ref=gate.policy_ref,
        )
    assert hash_mismatch.value.code == "ANALYTICS_DATA_QUALITY_GATE_INVALID"

    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["fact_row_count"] = 999
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(AnalyticsDataQualityGateRegistryError) as tampered:
        registry.load(
            ref,
            expected_data_profile_refs=gate.data_profile_refs,
            expected_policy_ref=gate.policy_ref,
        )
    assert tampered.value.code == "ANALYTICS_DATA_QUALITY_GATE_INVALID"

    clean_root = tmp_path / "clean"
    clean_registry = FileSystemAnalyticsDataQualityGateRegistry(clean_root)
    clean_registry.publish(gate)
    with pytest.raises(AnalyticsDataQualityGateRegistryError) as cross_profile:
        clean_registry.load(
            ref,
            expected_data_profile_refs=(_profile(content_fingerprint="c" * 64).to_ref(),),
            expected_policy_ref=gate.policy_ref,
        )
    assert cross_profile.value.code == "ANALYTICS_DATA_QUALITY_GATE_TYPE_MISMATCH"
    with pytest.raises(AnalyticsDataQualityGateRegistryError) as wrong_policy:
        clean_registry.load(
            ref,
            expected_data_profile_refs=gate.data_profile_refs,
            expected_policy_ref=_policy(policy_version="wrong-policy.v1").to_ref(),
        )
    assert wrong_policy.value.code == "ANALYTICS_DATA_QUALITY_GATE_TYPE_MISMATCH"


def test_registry_rejects_identity_conflict_forgery_and_oversize(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry = FileSystemAnalyticsDataQualityGateRegistry(tmp_path)
    gate = _gate()
    registry.publish(gate)
    conflict = _gate(policy=_policy(policy_version="or-profile-quality.v2"))

    with pytest.raises(AnalyticsDataQualityGateRegistryError) as conflict_error:
        registry.publish(conflict)
    assert conflict_error.value.code == "ANALYTICS_DATA_QUALITY_GATE_CONFLICT"

    forged = gate.model_copy(update={"content_hash": "0" * 64})
    with pytest.raises(AnalyticsDataQualityGateRegistryError) as invalid:
        registry.publish(forged)
    assert invalid.value.code == "ANALYTICS_DATA_QUALITY_GATE_INVALID"

    monkeypatch.setattr(gate_registry_module, "_MAX_ARTIFACT_BYTES", 1)
    with pytest.raises(AnalyticsDataQualityGateRegistryError) as oversized:
        registry.serialize(gate)
    assert oversized.value.code == "ANALYTICS_DATA_QUALITY_GATE_INVALID"
    with pytest.raises(AnalyticsDataQualityGateRegistryError) as oversized_load:
        registry.load(
            gate.to_ref(),
            expected_data_profile_refs=gate.data_profile_refs,
            expected_policy_ref=gate.policy_ref,
        )
    assert oversized_load.value.code == "ANALYTICS_DATA_QUALITY_GATE_INVALID"


def test_registry_load_uses_one_bounded_descriptor_read(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry = FileSystemAnalyticsDataQualityGateRegistry(tmp_path)
    gate = _gate()
    ref = registry.publish(gate)

    def explode(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("load must not use a separate Path stat/text read")

    monkeypatch.setattr(Path, "read_text", explode)
    monkeypatch.setattr(Path, "stat", explode)
    assert (
        registry.load(
            ref,
            expected_data_profile_refs=gate.data_profile_refs,
            expected_policy_ref=gate.policy_ref,
        )
        == gate
    )


def test_registry_rejects_symlink_root_when_supported(tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.mkdir()
    linked = tmp_path / "linked"
    try:
        linked.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("directory symlinks are not available for this Windows account")

    with pytest.raises(AnalyticsDataQualityGateRegistryError) as invalid:
        FileSystemAnalyticsDataQualityGateRegistry(linked)
    assert invalid.value.code == "ANALYTICS_DATA_QUALITY_GATE_INVALID"
