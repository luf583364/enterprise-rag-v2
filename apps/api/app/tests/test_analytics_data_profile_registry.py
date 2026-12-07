from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.application.data_services.analytics_data_profile_registry import (
    AnalyticsDataProfileRegistryError,
    FileSystemAnalyticsDataProfileRegistry,
    _publish_if_absent,
)
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.profile_oracle_sales import (  # noqa: E402
    ORACLE_SALES_PROFILE_QUERY_ID,
    OracleSalesProfileObservationV1,
    profile_oracle_sales,
)

NOW = datetime(2026, 8, 21, 12, tzinfo=UTC)


class _GovernedProfileQueryFake:
    def __init__(self, observation: OracleSalesProfileObservationV1 | None = None) -> None:
        self.calls: list[tuple[str, bool, datetime]] = []
        self.observation = observation or _observation()
        self.raw_sql_execute_calls = 0

    def execute_profile_observation(
        self,
        *,
        query_id: str,
        readonly: bool,
        observed_at: datetime,
    ) -> OracleSalesProfileObservationV1:
        self.calls.append((query_id, readonly, observed_at))
        return self.observation

    def execute(self, _query: object) -> None:
        self.raw_sql_execute_calls += 1
        raise AssertionError("profiler must not submit raw SQL or DDL/DML")


def _observation(**updates: object) -> OracleSalesProfileObservationV1:
    values: dict[str, object] = {
        "query_id": ORACLE_SALES_PROFILE_QUERY_ID,
        "transaction_mode": "read_only",
        "detail_rows_returned": False,
        "row_count": 10,
        "distinct_order_id_count": 10,
        "null_order_id_count": 0,
        "duplicate_order_id_count": 0,
        "non_null_order_date_count": 10,
        "min_order_date": datetime(2020, 1, 1, tzinfo=UTC),
        "max_order_date": datetime(2026, 8, 1, tzinfo=UTC),
        "data_as_of": datetime(2026, 8, 1, tzinfo=UTC),
        "observed_at": NOW,
        "schema_fingerprint": "a" * 64,
        "content_fingerprint": "b" * 64,
    }
    values.update(updates)
    return OracleSalesProfileObservationV1.model_validate(values)


def _profile(**observation_updates: object):
    return profile_oracle_sales(
        _GovernedProfileQueryFake(_observation(**observation_updates)),
        profile_id="profile:or-sales-observed-20260821",
        revision=1,
        profile_version="or-sales-observed.2026-08-21.1",
        observed_at=NOW,
    )


def test_profiler_uses_only_fixed_governed_readonly_aggregate_query() -> None:
    query = _GovernedProfileQueryFake()
    profile = profile_oracle_sales(
        query,
        profile_id="profile:or-sales-observed-20260821",
        revision=1,
        profile_version="or-sales-observed.2026-08-21.1",
        observed_at=NOW,
    )

    assert query.calls == [(ORACLE_SALES_PROFILE_QUERY_ID, True, NOW)]
    assert query.raw_sql_execute_calls == 0
    assert profile.source_system == "or-sales-operational"
    assert profile.source_binding_version == "or-order-sales-order.v1"
    assert profile.row_count == 10
    assert profile.key_uniqueness[0].is_unique
    assert profile.key_uniqueness[0].is_non_null
    assert profile.date_ranges[0].time_role_id == "sales_order_period"
    assert profile.data_as_of == datetime(2026, 8, 1, tzinfo=UTC)
    serialized = profile.model_dump_json().lower()
    for forbidden in (
        "cellphone",
        "address",
        "shipto",
        "driver",
        "vehicle",
        "detail_rows",
        "select ",
        "insert ",
        "update ",
        "delete ",
    ):
        assert forbidden not in serialized


def test_profiler_preserves_quality_failures_as_limitations_without_repair() -> None:
    profile = _profile(
        distinct_order_id_count=8,
        null_order_id_count=1,
        duplicate_order_id_count=1,
        non_null_order_date_count=9,
    )

    assert not profile.key_uniqueness[0].is_unique
    assert not profile.key_uniqueness[0].is_non_null
    assert profile.key_uniqueness[0].duplicate_key_count == 1
    assert profile.key_uniqueness[0].null_key_count == 1
    assert profile.limitations == (
        "SALES_ORDER_PERIOD_NULL",
        "SOURCE_ORDER_ID_DUPLICATE",
        "SOURCE_ORDER_ID_NULL",
    )
    assert {item.status for item in profile.data_quality} == {"fail"}


def test_observation_rejects_inconsistent_counts_naive_time_and_detail_rows() -> None:
    with pytest.raises(ValidationError, match="duplicate count"):
        _observation(distinct_order_id_count=9, duplicate_order_id_count=0)
    with pytest.raises(ValidationError, match="timezone-aware"):
        _observation(data_as_of=datetime(2026, 8, 21, 12))
    with pytest.raises(ValidationError):
        _observation(detail_rows_returned=True)


def test_registry_atomically_publishes_and_loads_exact_profile(tmp_path: Path) -> None:
    registry = FileSystemAnalyticsDataProfileRegistry(tmp_path)
    profile = _profile()

    ref = registry.publish(profile)
    assert registry.publish(profile) == ref
    restored = registry.load(
        ref,
        expected_profile_family="or-ep-operational.v1",
        expected_source_system="or-sales-operational",
        expected_source_binding_version="or-order-sales-order.v1",
    )

    assert restored == profile
    assert restored.to_ref() == ref
    assert registry.artifact_path(ref).is_file()
    assert not tuple(tmp_path.rglob("*.tmp"))


def test_registry_rejects_missing_tampered_and_wrong_schema_artifacts(tmp_path: Path) -> None:
    registry = FileSystemAnalyticsDataProfileRegistry(tmp_path)
    profile = _profile()
    ref = profile.to_ref()

    with pytest.raises(AnalyticsDataProfileRegistryError) as missing:
        registry.load(
            ref,
            expected_profile_family=profile.profile_family,
            expected_source_system=profile.source_system,
            expected_source_binding_version=profile.source_binding_version,
        )
    assert missing.value.code == "ANALYTICS_DATA_PROFILE_NOT_FOUND"

    registry.publish(profile)
    path = registry.artifact_path(ref)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["row_count"] = 999
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(AnalyticsDataProfileRegistryError) as tampered:
        registry.load(
            ref,
            expected_profile_family=profile.profile_family,
            expected_source_system=profile.source_system,
            expected_source_binding_version=profile.source_binding_version,
        )
    assert tampered.value.code == "ANALYTICS_DATA_PROFILE_INVALID"

    wrong_schema = VersionedArtifactRefV1(
        artifact_id=ref.artifact_id,
        artifact_schema_version="composite-data-profile.v1",
        revision=ref.revision,
        artifact_hash=ref.artifact_hash,
    )
    with pytest.raises(AnalyticsDataProfileRegistryError) as wrong_type:
        registry.load(
            wrong_schema,
            expected_profile_family=profile.profile_family,
            expected_source_system=profile.source_system,
            expected_source_binding_version=profile.source_binding_version,
        )
    assert wrong_type.value.code == "ANALYTICS_DATA_PROFILE_TYPE_MISMATCH"


def test_registry_rejects_identity_conflict_and_mixed_profile_expectations(
    tmp_path: Path,
) -> None:
    registry = FileSystemAnalyticsDataProfileRegistry(tmp_path)
    profile = _profile()
    ref = registry.publish(profile)
    changed = _profile(content_fingerprint="c" * 64)

    with pytest.raises(AnalyticsDataProfileRegistryError) as conflict:
        registry.publish(changed)
    assert conflict.value.code == "ANALYTICS_DATA_PROFILE_CONFLICT"

    with pytest.raises(AnalyticsDataProfileRegistryError) as mixed:
        registry.load(
            ref,
            expected_profile_family="lf-validation.v1",
            expected_source_system="lf-sales-validation",
            expected_source_binding_version=profile.source_binding_version,
        )
    assert mixed.value.code == "ANALYTICS_DATA_PROFILE_TYPE_MISMATCH"


def test_registry_rejects_forged_profile_object_before_publish(tmp_path: Path) -> None:
    registry = FileSystemAnalyticsDataProfileRegistry(tmp_path)
    profile = _profile()
    forged = profile.model_copy(update={"content_hash": "0" * 64})

    with pytest.raises(AnalyticsDataProfileRegistryError) as invalid:
        registry.publish(forged)
    assert invalid.value.code == "ANALYTICS_DATA_PROFILE_INVALID"


def test_registry_load_uses_one_bounded_descriptor_read(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry = FileSystemAnalyticsDataProfileRegistry(tmp_path)
    profile = _profile()
    ref = registry.publish(profile)

    def explode(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("load must not use a separate Path stat/text read")

    monkeypatch.setattr(Path, "read_text", explode)
    monkeypatch.setattr(Path, "stat", explode)
    assert (
        registry.load(
            ref,
            expected_profile_family=profile.profile_family,
            expected_source_system=profile.source_system,
            expected_source_binding_version=profile.source_binding_version,
        )
        == profile
    )


def test_registry_rejects_symlink_root_when_platform_supports_it(tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.mkdir()
    linked = tmp_path / "linked"
    try:
        linked.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("directory symlinks are not available for this Windows account")

    with pytest.raises(AnalyticsDataProfileRegistryError) as invalid:
        FileSystemAnalyticsDataProfileRegistry(linked)
    assert invalid.value.code == "ANALYTICS_DATA_PROFILE_INVALID"


def test_registry_cleanup_failure_does_not_mask_stable_publish_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "identity" / "revision-1.json"

    def fail_link(_source: object, _target: object) -> None:
        raise OSError("simulated link failure")

    def fail_cleanup(self: Path, *, missing_ok: bool = False) -> None:
        raise OSError("simulated cleanup failure")

    monkeypatch.setattr("os.link", fail_link)
    monkeypatch.setattr(Path, "unlink", fail_cleanup)
    with pytest.raises(AnalyticsDataProfileRegistryError) as unavailable:
        _publish_if_absent(path, b"{}")
    assert unavailable.value.code == "ANALYTICS_DATA_PROFILE_UNAVAILABLE"
