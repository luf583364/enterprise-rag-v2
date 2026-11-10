from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.application.data_services.analytics_data_profile_registry import (
    AnalyticsDataProfileRegistryError,
    FileSystemAnalyticsDataProfileRegistry,
)
from app.application.data_services.analytics_data_quality_gate_registry import (
    FileSystemAnalyticsDataQualityGateRegistry,
)
from app.application.data_services.analytics_source_binding_registry import (
    FileSystemAnalyticsSourceBindingRegistry,
)
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.analytics.data_quality import SalesLogisticsDataQualityGateRefV1

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.profile_oracle_sales import (  # noqa: E402
    ORACLE_SALES_PROFILE_QUERY_ID,
    P0_OR_PROFILE_OBSERVATION_POLICY_ID,
    P0_OR_PROFILE_OBSERVATION_POLICY_REVISION,
    P0_OR_PROFILE_OBSERVATION_POLICY_VERSION,
    P0_SALES_ANALYTICS_OWNER_DECISION_REF,
    OracleSalesProfileObservationV1,
    main,
    profile_oracle_sales,
    publish_sales_order_profile_quality_gate,
    publish_sales_order_source_binding,
)

NOW = datetime(2026, 8, 21, 12, tzinfo=UTC)


class _ProfileQueryFake:
    def __init__(self) -> None:
        self.calls: list[tuple[str, bool, datetime]] = []

    def execute_profile_observation(
        self,
        *,
        query_id: str,
        readonly: bool,
        observed_at: datetime,
    ) -> OracleSalesProfileObservationV1:
        self.calls.append((query_id, readonly, observed_at))
        return OracleSalesProfileObservationV1(
            query_id=ORACLE_SALES_PROFILE_QUERY_ID,
            transaction_mode="read_only",
            detail_rows_returned=False,
            row_count=2,
            distinct_order_id_count=2,
            null_order_id_count=0,
            duplicate_order_id_count=0,
            non_null_order_date_count=2,
            min_order_date=datetime(2020, 1, 1, tzinfo=UTC),
            max_order_date=datetime(2022, 6, 6, tzinfo=UTC),
            data_as_of=datetime(2022, 6, 6, tzinfo=UTC),
            observed_at=observed_at,
            schema_fingerprint="a" * 64,
            content_fingerprint="b" * 64,
        )


def _published_profile(root: Path):
    query = _ProfileQueryFake()
    profile = profile_oracle_sales(
        query,
        profile_id="profile:or-sales-offline-publish",
        revision=1,
        profile_version="or-sales-offline-publish.v1",
        observed_at=NOW,
    )
    ref = FileSystemAnalyticsDataProfileRegistry(root).publish(profile)
    return query, profile, ref


def test_offline_function_publishes_exact_gate_idempotently_without_oracle(
    tmp_path: Path,
) -> None:
    profile_root = tmp_path / "profiles"
    gate_root = tmp_path / "gates"
    query, profile, profile_ref = _published_profile(profile_root)
    calls_before_publish = tuple(query.calls)

    first = publish_sales_order_profile_quality_gate(
        profile_ref=profile_ref,
        profile_registry_root=profile_root,
        quality_gate_registry_root=gate_root,
        gate_id="data-quality-gate:or-sales-offline-publish",
        gate_revision=1,
    )
    second = publish_sales_order_profile_quality_gate(
        profile_ref=profile_ref,
        profile_registry_root=profile_root,
        quality_gate_registry_root=gate_root,
        gate_id="data-quality-gate:or-sales-offline-publish",
        gate_revision=1,
    )

    assert first == second
    assert tuple(query.calls) == calls_before_publish
    assert set(first) == {"gate_ref", "profile_ref", "policy_ref", "row_counts"}
    assert first["profile_ref"] == profile_ref.model_dump(mode="json", round_trip=True)
    assert first["row_counts"] == {
        "sales_order": {"input": 2, "unique": 2, "duplicate": 0},
        "sales_order_item": {"input": 0, "unique": 0, "duplicate": 0},
        "logistics_shipment": {"input": 0, "unique": 0, "duplicate": 0},
        "bridge": {"input": 0, "unique": 0, "duplicate": 0},
    }

    gate_ref = SalesLogisticsDataQualityGateRefV1.model_validate(first["gate_ref"])
    policy_ref = VersionedArtifactRefV1.model_validate(first["policy_ref"])
    restored = FileSystemAnalyticsDataQualityGateRegistry(gate_root).load(
        gate_ref,
        expected_data_profile_refs=(profile_ref,),
        expected_policy_ref=policy_ref,
    )
    assert restored.data_profile_refs == (profile.to_ref(),)
    assert policy_ref.artifact_id == P0_OR_PROFILE_OBSERVATION_POLICY_ID
    assert policy_ref.revision == P0_OR_PROFILE_OBSERVATION_POLICY_REVISION
    assert P0_OR_PROFILE_OBSERVATION_POLICY_VERSION == "or-sales-profile-observation.v1"


def test_offline_function_publishes_exact_source_binding_idempotently_without_oracle(
    tmp_path: Path,
) -> None:
    profile_root = tmp_path / "profiles"
    binding_root = tmp_path / "bindings"
    query, profile, profile_ref = _published_profile(profile_root)
    calls_before_publish = tuple(query.calls)

    first = publish_sales_order_source_binding(
        profile_ref=profile_ref,
        profile_registry_root=profile_root,
        source_binding_registry_root=binding_root,
    )
    second = publish_sales_order_source_binding(
        profile_ref=profile_ref,
        profile_registry_root=profile_root,
        source_binding_registry_root=binding_root,
    )

    assert first == second
    assert tuple(query.calls) == calls_before_publish
    assert set(first) == {"binding_ref", "profile_ref", "binding_version", "status"}
    assert first["profile_ref"] == profile_ref.model_dump(mode="json", round_trip=True)
    assert first["status"] == "enabled"

    binding_ref = VersionedArtifactRefV1.model_validate(first["binding_ref"])
    restored = FileSystemAnalyticsSourceBindingRegistry(binding_root).load(
        binding_ref,
        expected_binding_version=str(first["binding_version"]),
        expected_profile_ref=profile_ref,
    )
    assert restored.profile_ref == profile.to_ref()
    assert restored.source_ref == "DISSUSER.OR_ORDER"


@pytest.mark.parametrize(
    "ref_field",
    ("artifact_id", "artifact_schema_version", "revision", "artifact_hash"),
)
def test_offline_function_rejects_wrong_exact_profile_ref(
    tmp_path: Path,
    ref_field: str,
) -> None:
    profile_root = tmp_path / "profiles"
    _, _, profile_ref = _published_profile(profile_root)
    replacements = {
        "artifact_id": "profile:wrong",
        "artifact_schema_version": "composite-data-profile.v1",
        "revision": 2,
        "artifact_hash": "0" * 64,
    }
    wrong_ref = profile_ref.model_copy(update={ref_field: replacements[ref_field]})

    with pytest.raises(AnalyticsDataProfileRegistryError):
        publish_sales_order_profile_quality_gate(
            profile_ref=wrong_ref,
            profile_registry_root=profile_root,
            quality_gate_registry_root=tmp_path / "gates",
            gate_id="data-quality-gate:wrong-ref",
            gate_revision=1,
        )


def test_publish_quality_gate_cli_is_offline_auditable_and_pii_safe(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    profile_root = tmp_path / "profiles"
    gate_root = tmp_path / "gates"
    _, _, ref = _published_profile(profile_root)

    result = main(
        [
            "publish-quality-gate",
            "--profile-registry-root",
            str(profile_root),
            "--quality-gate-registry-root",
            str(gate_root),
            "--profile-id",
            ref.artifact_id,
            "--profile-schema-version",
            ref.artifact_schema_version,
            "--profile-revision",
            str(ref.revision),
            "--profile-hash",
            ref.artifact_hash,
            "--gate-id",
            "data-quality-gate:or-sales-cli",
            "--gate-revision",
            "1",
        ]
    )

    assert result == 0
    output = capsys.readouterr().out.strip()
    payload = json.loads(output)
    assert set(payload) == {"gate_ref", "profile_ref", "policy_ref", "row_counts"}
    lowered = output.lower()
    for forbidden in (
        "schema_descriptor",
        "schema_fingerprint",
        "content_fingerprint",
        "cellphone",
        "address",
        "driver",
        "vehicle",
        "order_num",
        "select ",
    ):
        assert forbidden not in lowered


def test_publish_quality_gate_cli_help_binds_owner_adr(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as stopped:
        main(["publish-quality-gate", "--help"])

    assert stopped.value.code == 0
    assert P0_SALES_ANALYTICS_OWNER_DECISION_REF in capsys.readouterr().out


def test_publish_source_binding_cli_is_offline_auditable_and_pii_safe(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    profile_root = tmp_path / "profiles"
    binding_root = tmp_path / "bindings"
    _, _, ref = _published_profile(profile_root)

    result = main(
        [
            "publish-source-binding",
            "--profile-registry-root",
            str(profile_root),
            "--source-binding-registry-root",
            str(binding_root),
            "--profile-id",
            ref.artifact_id,
            "--profile-schema-version",
            ref.artifact_schema_version,
            "--profile-revision",
            str(ref.revision),
            "--profile-hash",
            ref.artifact_hash,
        ]
    )

    assert result == 0
    output = capsys.readouterr().out.strip()
    payload = json.loads(output)
    assert set(payload) == {"binding_ref", "profile_ref", "binding_version", "status"}
    lowered = output.lower()
    for forbidden in (
        "totalamount",
        "realtotalprice",
        "buycompanyname",
        "cellphone",
        "address",
        "select ",
    ):
        assert forbidden not in lowered
