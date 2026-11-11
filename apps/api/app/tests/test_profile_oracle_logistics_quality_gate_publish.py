from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
import sys

import pytest

from app.application.data_services.analytics_data_profile_registry import (
    AnalyticsDataProfileRegistryError,
    FileSystemAnalyticsDataProfileRegistry,
)
from app.application.data_services.analytics_data_quality_gate_registry import (
    FileSystemAnalyticsDataQualityGateRegistry,
)
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.analytics.data_quality import SalesLogisticsDataQualityGateRefV1

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.profile_oracle_logistics import (  # noqa: E402
    ORACLE_LOGISTICS_PROFILE_QUERY_ID,
    P0_EP_PROFILE_OBSERVATION_POLICY_ID,
    P0_EP_PROFILE_OBSERVATION_POLICY_REVISION,
    P0_EP_PROFILE_OBSERVATION_POLICY_VERSION,
    P0_LOGISTICS_ANALYTICS_OWNER_DECISION_REF,
    OracleLogisticsProfileObservationV1,
    main,
    profile_oracle_logistics,
    publish_logistics_shipment_profile_quality_gate,
)

NOW = datetime(2026, 8, 21, 12, tzinfo=UTC)


class _ProfileQueryFake:
    def __init__(
        self,
        *,
        distinct_count: int = 2,
        tonne_count: int = 2,
        min_tonne: Decimal = Decimal("1"),
    ) -> None:
        self.calls: list[tuple[str, bool, datetime]] = []
        self.distinct_count = distinct_count
        self.tonne_count = tonne_count
        self.min_tonne = min_tonne

    def execute_profile_observation(
        self,
        *,
        query_id: str,
        readonly: bool,
        observed_at: datetime,
    ) -> OracleLogisticsProfileObservationV1:
        self.calls.append((query_id, readonly, observed_at))
        return OracleLogisticsProfileObservationV1(
            query_id=ORACLE_LOGISTICS_PROFILE_QUERY_ID,
            transaction_mode="read_only",
            detail_rows_returned=False,
            row_count=2,
            distinct_shipment_id_count=self.distinct_count,
            null_shipment_id_count=0,
            duplicate_shipment_id_count=2 - self.distinct_count,
            non_null_leave_out_date_count=2,
            min_leave_out_date=datetime(2022, 1, 1, tzinfo=UTC),
            max_leave_out_date=datetime(2022, 6, 6, tzinfo=UTC),
            non_null_transport_tonne_count=self.tonne_count,
            min_transport_tonne=(self.min_tonne if self.tonne_count else None),
            max_transport_tonne=(Decimal("2") if self.tonne_count else None),
            data_as_of=datetime(2022, 6, 6, tzinfo=UTC),
            observed_at=observed_at,
            schema_fingerprint="a" * 64,
            content_fingerprint="b" * 64,
        )


def _published_profile(root: Path, query: _ProfileQueryFake | None = None):
    resolved_query = query or _ProfileQueryFake()
    profile = profile_oracle_logistics(
        resolved_query,
        profile_id="profile:ep-logistics-offline-publish",
        revision=1,
        profile_version="ep-logistics-offline-publish.v1",
        observed_at=NOW,
    )
    ref = FileSystemAnalyticsDataProfileRegistry(root).publish(profile)
    return resolved_query, profile, ref


def test_offline_publish_reuses_exact_profile_and_gate_registries_idempotently(
    tmp_path: Path,
) -> None:
    profile_root = tmp_path / "profiles"
    gate_root = tmp_path / "gates"
    query, profile, profile_ref = _published_profile(profile_root)
    calls_before_publish = tuple(query.calls)

    first = publish_logistics_shipment_profile_quality_gate(
        profile_ref=profile_ref,
        profile_registry_root=profile_root,
        quality_gate_registry_root=gate_root,
        gate_id="data-quality-gate:ep-logistics-offline-publish",
        gate_revision=1,
    )
    second = publish_logistics_shipment_profile_quality_gate(
        profile_ref=profile_ref,
        profile_registry_root=profile_root,
        quality_gate_registry_root=gate_root,
        gate_id="data-quality-gate:ep-logistics-offline-publish",
        gate_revision=1,
    )

    assert first == second
    assert tuple(query.calls) == calls_before_publish
    assert set(first) == {"gate_ref", "profile_ref", "policy_ref", "row_counts"}
    assert first["profile_ref"] == profile_ref.model_dump(mode="json", round_trip=True)
    assert first["row_counts"] == {
        "sales_order": {"input": 0, "unique": 0, "duplicate": 0},
        "sales_order_item": {"input": 0, "unique": 0, "duplicate": 0},
        "logistics_shipment": {"input": 2, "unique": 2, "duplicate": 0},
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
    assert restored.accepted_for_aggregation is True
    restored.require_query_scope(
        data_profile_refs=(profile_ref,),
        fact_grain="logistics_shipment",
        dedupe_key_ids=("source_shipment_id",),
    )
    assert restored.deduplicated_bridge_pairs == ()
    assert policy_ref.artifact_id == P0_EP_PROFILE_OBSERVATION_POLICY_ID
    assert policy_ref.revision == P0_EP_PROFILE_OBSERVATION_POLICY_REVISION
    assert P0_EP_PROFILE_OBSERVATION_POLICY_VERSION == ("ep-logistics-profile-observation.v1")


@pytest.mark.parametrize(
    ("query", "message"),
    (
        (_ProfileQueryFake(distinct_count=1), "source_shipment_id"),
        (_ProfileQueryFake(tonne_count=1), "quality observations"),
        (
            _ProfileQueryFake(min_tonne=Decimal("-1")),
            "transport-tonne observations",
        ),
    ),
)
def test_gate_publish_rejects_duplicate_missing_or_negative_shipment_facts(
    tmp_path: Path,
    query: _ProfileQueryFake,
    message: str,
) -> None:
    profile_root = tmp_path / "profiles"
    _, _, profile_ref = _published_profile(profile_root, query)

    with pytest.raises(ValueError, match=message):
        publish_logistics_shipment_profile_quality_gate(
            profile_ref=profile_ref,
            profile_registry_root=profile_root,
            quality_gate_registry_root=tmp_path / "gates",
            gate_id="data-quality-gate:ep-logistics-invalid",
            gate_revision=1,
        )


@pytest.mark.parametrize(
    "ref_field",
    ("artifact_id", "artifact_schema_version", "revision", "artifact_hash"),
)
def test_offline_publish_rejects_wrong_exact_profile_ref(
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
        publish_logistics_shipment_profile_quality_gate(
            profile_ref=wrong_ref,
            profile_registry_root=profile_root,
            quality_gate_registry_root=tmp_path / "gates",
            gate_id="data-quality-gate:wrong-ref",
            gate_revision=1,
        )


def test_publish_cli_is_offline_auditable_and_excludes_sensitive_or_cost_claims(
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
            "data-quality-gate:ep-logistics-cli",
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
        "ordernums",
        "deliverytime",
        "driver",
        "vehicle",
        "cost",
        "select ",
    ):
        assert forbidden not in lowered


def test_publish_cli_help_binds_owner_adr(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stopped:
        main(["publish-quality-gate", "--help"])

    assert stopped.value.code == 0
    assert P0_LOGISTICS_ANALYTICS_OWNER_DECISION_REF in capsys.readouterr().out
