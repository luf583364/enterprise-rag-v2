from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

import app.application.data_services.lf_runtime_closure as runtime_module
from app.application.data_services.analytics_data_profile_registry import (
    FileSystemAnalyticsDataProfileRegistry,
)
from app.application.data_services.analytics_data_quality_gate_registry import (
    FileSystemAnalyticsDataQualityGateRegistry,
)
from app.application.data_services.analytics_source_binding_registry import (
    FileSystemAnalyticsSourceBindingRegistry,
)
from app.application.data_services.lf_acceptance_publication import (
    LfLogisticsAggregateObservation,
    LfSalesAggregateObservation,
    build_lf_logistics_data_profile,
    build_lf_sales_data_profile,
)
from app.application.orchestration.governed_analytics_chat_primary import _same_source_closure
from app.application.data_services.lf_runtime_closure import (
    ExactLfRuntimeClosureProvider,
    LF_LOGISTICS_BINDING_REF,
    LF_LOGISTICS_GATE_REF,
    LF_LOGISTICS_PROFILE_REF,
    LF_SALES_BINDING_REF,
    LF_SALES_GATE_REF,
    LF_SALES_PROFILE_REF,
    LfOracleSchemaFingerprintPreflight,
    LfRuntimeClosureError,
    lf_schema_fingerprint_from_rows,
    require_lf_execution_policy_scope,
    resolve_lf_policy_refs,
)
from app.domain.analytics.data_quality import (
    SalesLogisticsDataQualityPolicyV1,
    SentinelDateRuleV1,
    build_lf_logistics_shipment_profile_quality_gate,
    build_lf_sales_order_profile_quality_gate,
)
from app.domain.analytics.source_binding import (
    LF_LOGISTICS_SHIPMENT_SOURCE_BINDING_TEMPLATE_V2,
    LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2,
)
from app.domain.db.catalog import LF_LOGISTICS_SOURCE_ID, LF_SALES_SOURCE_ID
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant

NOW = datetime(2026, 8, 24, 12, tzinfo=UTC)


def test_execution_policy_scope_binds_each_query_to_exact_metric_and_dimension() -> None:
    policy = runtime_module._LF_RUNTIME_POLICIES[LF_SALES_SOURCE_ID]
    grant = _grant(
        source_id=LF_SALES_SOURCE_ID,
        profile_version=policy.profile_version,
        binding_version=policy.binding_version,
    )
    row_refs, field_refs = resolve_lf_policy_refs(
        grant=grant,
        source_id=LF_SALES_SOURCE_ID,
    )
    require_lf_execution_policy_scope(
        query_id="sales_order_count_by_month",
        source_id=LF_SALES_SOURCE_ID,
        row_policy_refs=row_refs,
        field_policy_refs=field_refs,
        metric_ids=("sales_order_count",),
        dimension_ids=("sales_month",),
    )
    with pytest.raises(LfRuntimeClosureError, match="LF_RUNTIME_POLICY_SCOPE_INVALID"):
        require_lf_execution_policy_scope(
            query_id="sales_order_count_by_month",
            source_id=LF_SALES_SOURCE_ID,
            row_policy_refs=row_refs,
            field_policy_refs=field_refs,
            metric_ids=("sales_amount_total",),
            dimension_ids=("sales_month",),
        )


class _Cursor:
    def __init__(self, rows: tuple[tuple[object, ...], ...]) -> None:
        self._rows = rows
        self.execute_calls: list[tuple[str, dict[str, object]]] = []
        self.closed = False

    def execute(self, sql: str, **params: object) -> None:
        self.execute_calls.append((sql, params))

    def fetchall(self) -> tuple[tuple[object, ...], ...]:
        return self._rows

    def close(self) -> None:
        self.closed = True


class _Connection:
    def __init__(self, rows: tuple[tuple[object, ...], ...]) -> None:
        self.cursor_instance = _Cursor(rows)

    def cursor(self) -> _Cursor:
        return self.cursor_instance


def _schema_rows(owner: str) -> tuple[tuple[object, ...], ...]:
    return (
        (owner, "LF_CESHI", "ORDER_NUM", "VARCHAR2", "Y", 1, 128, None, None),
        (owner, "LF_CESHI", "STATE_NAME", "VARCHAR2", "Y", 2, 64, None, None),
    )


def _grant(*, source_id: str, profile_version: str, binding_version: str) -> AuthorizedScopeGrant:
    return AuthorizedScopeGrant(
        grant_id=f"grant:{source_id}",
        request_id="request-1",
        trace_id="request-1",
        actor_id="actor-1",
        role="analyst",
        workspace="business",
        capability_registry_version="capability-registry.v1",
        data_profile_version=profile_version,
        source_binding_version=binding_version,
        requested_goal_types=("business.descriptive_analysis",),
        authorized_goal_types=("business.descriptive_analysis",),
        authorized_capability_ids=("descriptive_analytics",),
        authorized_source_ids=(source_id,),
        row_policy_refs=("row-policy:analyst-smoke-v1",),
        field_policy_refs=("field-policy:analyst-smoke-v1",),
        scope_outcome="full",
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=4),
    )


def _sales_observation(schema_fingerprint: str) -> LfSalesAggregateObservation:
    return LfSalesAggregateObservation(
        observed_at=NOW,
        schema_fingerprint=schema_fingerprint,
        row_count=5,
        distinct_order_count=5,
        null_order_num_count=0,
        joined_duplicate_row_count=0,
        conflict_group_count=0,
        eligible_logical_fact_count=5,
        non_null_order_date_count=5,
        min_order_date=datetime(2024, 1, 1, tzinfo=UTC),
        max_order_date=datetime(2025, 12, 31, tzinfo=UTC),
        formal_status_order_count=5,
        excluded_status_order_count=0,
        null_total_amount_count=0,
        null_actual_payable_count=0,
        negative_total_amount_count=0,
        negative_actual_payable_count=0,
    )


def _logistics_observation(schema_fingerprint: str) -> LfLogisticsAggregateObservation:
    return LfLogisticsAggregateObservation(
        observed_at=NOW,
        schema_fingerprint=schema_fingerprint,
        row_count=4,
        distinct_shipment_count=3,
        null_express_num_count=0,
        joined_duplicate_row_count=1,
        conflict_group_count=0,
        eligible_logical_fact_count=3,
        non_null_leave_out_date_count=3,
        min_leave_out_date=datetime(2024, 1, 1, tzinfo=UTC),
        max_leave_out_date=datetime(2025, 12, 31, tzinfo=UTC),
        invalid_leave_out_date_count=0,
        invalid_date_sentinel_count=0,
        null_transport_tonne_count=0,
        negative_transport_tonne_count=0,
        order_num_multivalue_cell_count=0,
        receipt_upload_date_null_count=0,
        out_time_mismatch_count=0,
    )


def _install_test_policy(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    source_id: str,
) -> tuple[
    runtime_module._LfRuntimeSourcePolicy,
    FileSystemAnalyticsDataProfileRegistry,
    FileSystemAnalyticsSourceBindingRegistry,
    FileSystemAnalyticsDataQualityGateRegistry,
    tuple[tuple[object, ...], ...],
]:
    owner = "DISSUSER" if source_id == LF_SALES_SOURCE_ID else "EXPUSER"
    rows = _schema_rows(owner)
    fingerprint = lf_schema_fingerprint_from_rows(rows, owner=owner, table="LF_CESHI")
    profiles = FileSystemAnalyticsDataProfileRegistry(tmp_path / "profiles")
    bindings = FileSystemAnalyticsSourceBindingRegistry(tmp_path / "bindings")
    gates = FileSystemAnalyticsDataQualityGateRegistry(tmp_path / "gates")

    if source_id == LF_SALES_SOURCE_ID:
        profile = build_lf_sales_data_profile(_sales_observation(fingerprint))
        template = LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2
        policy_artifact = SalesLogisticsDataQualityPolicyV1.create(
            policy_id="data-quality-policy:test-sales-lf",
            revision=1,
            policy_version="test-sales-lf.v1",
            sentinel_date_rules=(),
        )
        gate = build_lf_sales_order_profile_quality_gate(
            gate_id="data-quality-gate:test-sales-lf",
            revision=1,
            profile=profile,
            policy=policy_artifact,
        )
        query_ids = ("sales_order_count_by_month", "sales_amount_total_by_month")
        fact_grain = "sales_order_head"
        dedupe_keys = ("source_order_id",)
        source_role = "sales"
    else:
        profile = build_lf_logistics_data_profile(_logistics_observation(fingerprint))
        template = LF_LOGISTICS_SHIPMENT_SOURCE_BINDING_TEMPLATE_V2
        policy_artifact = SalesLogisticsDataQualityPolicyV1.create(
            policy_id="data-quality-policy:test-logistics-lf",
            revision=1,
            policy_version="test-logistics-lf.v1",
            sentinel_date_rules=(
                SentinelDateRuleV1(
                    rule_id="invalid-date-sentinel-1900-01-01",
                    suspected_value=datetime(1900, 1, 1, tzinfo=UTC),
                    affected_time_role_ids=("shipment_leave_out_period",),
                    disposition="reject_time_aggregation",
                    limitation_code="INVALID_DATE_SENTINEL",
                ),
            ),
        )
        gate = build_lf_logistics_shipment_profile_quality_gate(
            gate_id="data-quality-gate:test-logistics-lf",
            revision=1,
            profile=profile,
            policy=policy_artifact,
        )
        query_ids = ("shipment_count_by_outbound_month",)
        fact_grain = "logistics_shipment"
        dedupe_keys = ("source_shipment_id",)
        source_role = "logistics"
    binding = template.publish(profile=profile, status="enabled")
    profile_ref = profiles.publish(profile)
    binding_ref = bindings.publish(binding)
    gate_ref = gates.publish(gate)
    exact = runtime_module._LfRuntimeSourcePolicy(
        source_id=source_id,
        source_role=source_role,
        owner=owner,
        table="LF_CESHI",
        profile_version=profile.profile_version,
        binding_version=binding.binding_version,
        schema_fingerprint=fingerprint,
        profile_ref=profile_ref,
        binding_ref=binding_ref,
        gate_ref=gate_ref,
        quality_policy_ref=policy_artifact.to_ref(),
        binding_template=template,
        query_ids=query_ids,
        fact_grain=fact_grain,
        dedupe_key_ids=dedupe_keys,
    )
    monkeypatch.setattr(runtime_module, "_LF_RUNTIME_POLICIES", {source_id: exact})
    return exact, profiles, bindings, gates, rows


def _provider(
    *,
    profiles: FileSystemAnalyticsDataProfileRegistry,
    bindings: FileSystemAnalyticsSourceBindingRegistry,
    gates: FileSystemAnalyticsDataQualityGateRegistry,
    rows: tuple[tuple[object, ...], ...],
    calls: list[str],
) -> ExactLfRuntimeClosureProvider:
    @contextmanager
    def connection(source_id: str):
        calls.append(source_id)
        yield _Connection(rows)

    return ExactLfRuntimeClosureProvider(
        profile_registry=profiles,
        source_binding_registry=bindings,
        data_quality_gate_registry=gates,
        schema_preflight=LfOracleSchemaFingerprintPreflight(
            readonly_connection_for_source=connection
        ),
    )


@pytest.mark.parametrize(
    ("source_id", "query_id"),
    [
        (LF_SALES_SOURCE_ID, "sales_order_count_by_month"),
        (LF_LOGISTICS_SOURCE_ID, "shipment_count_by_outbound_month"),
    ],
)
def test_provider_loads_exact_filesystem_closure_and_preflights_once(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    source_id: str,
    query_id: str,
) -> None:
    exact, profiles, bindings, gates, rows = _install_test_policy(
        monkeypatch, tmp_path, source_id=source_id
    )
    calls: list[str] = []
    provider = _provider(
        profiles=profiles,
        bindings=bindings,
        gates=gates,
        rows=rows,
        calls=calls,
    )
    grant = _grant(
        source_id=source_id,
        profile_version=exact.profile_version,
        binding_version=exact.binding_version,
    )

    first = provider.resolve(
        query_id=query_id,
        scope_grant=grant,
        request_id="request-1",
        now=NOW,
    )
    second = provider.resolve(
        query_id=query_id,
        scope_grant=grant,
        request_id="request-1",
        now=NOW,
    )

    assert first == second
    assert first.source_id == source_id
    assert first.data_profile.to_ref() == exact.profile_ref
    assert first.source_binding.to_ref() == exact.binding_ref
    assert first.data_quality_gate.to_ref() == exact.gate_ref
    assert tuple(item.artifact_id for item in first.row_policy_refs) == (
        "row-policy:analyst-smoke-v1",
    )
    assert tuple(item.artifact_id for item in first.field_policy_refs) == (
        "field-policy:analyst-smoke-v1",
    )
    assert first.row_policy_refs[0].artifact_schema_version == ("row-policy.lf-aggregate.v1")
    assert first.field_policy_refs[0].artifact_schema_version == ("field-policy.lf-aggregate.v1")
    assert calls == [source_id]


def test_fixed_report_source_closure_comparison_allows_distinct_query_ids() -> None:
    shared = {
        "source_id": LF_SALES_SOURCE_ID,
        "data_profile": object(),
        "source_binding": object(),
        "data_quality_gate": object(),
        "schema_fingerprint": "schema-hash",
        "provider_data_version": None,
        "row_policy_refs": ("row-policy",),
        "field_policy_refs": ("field-policy",),
    }
    count = SimpleNamespace(query_id="sales_order_count_by_month", **shared)
    amount = SimpleNamespace(query_id="sales_amount_total_by_month", **shared)

    assert _same_source_closure(count, amount)
    assert not _same_source_closure(
        count, SimpleNamespace(**{**shared, "provider_data_version": "d" * 64})
    )
    assert not _same_source_closure(
        count,
        SimpleNamespace(
            query_id="sales_amount_total_by_month",
            **{**shared, "schema_fingerprint": "drifted-schema-hash"},
        ),
    )


def test_scope_failure_happens_before_registry_or_oracle(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    exact, profiles, bindings, gates, rows = _install_test_policy(
        monkeypatch, tmp_path, source_id=LF_SALES_SOURCE_ID
    )
    calls: list[str] = []
    provider = _provider(
        profiles=profiles,
        bindings=bindings,
        gates=gates,
        rows=rows,
        calls=calls,
    )
    grant = _grant(
        source_id=LF_SALES_SOURCE_ID,
        profile_version=exact.profile_version,
        binding_version=exact.binding_version,
    )
    query = dict(
        query_id="sales_order_count_by_month",
        request_id="request-1",
        now=NOW,
        period_bounds=((date(2019, 1, 1), date(2020, 1, 1)),),
    )
    for update, code in (
        ({"authorized_source_ids": (LF_LOGISTICS_SOURCE_ID,)}, "LF_RUNTIME_SCOPE_SOURCE_MISMATCH"),
        ({"data_profile_version": "stale"}, "LF_RUNTIME_SCOPE_PROFILE_VERSION_MISMATCH"),
        ({"source_binding_version": "stale"}, "LF_RUNTIME_SCOPE_BINDING_VERSION_MISMATCH"),
        ({"field_policy_refs": ()}, "LF_RUNTIME_SCOPE_FIELD_POLICY_INVALID"),
    ):
        with pytest.raises(LfRuntimeClosureError) as failure:
            provider.resolve(scope_grant=grant.model_copy(update=update), **query)
        assert failure.value.code == code
    with pytest.raises(runtime_module.LfAnalyticsPeriodOutsideCoverageError) as outside:
        provider.resolve(scope_grant=grant, **query)
    assert outside.value.period_coverage.requested_first_month == date(2019, 1, 1)
    assert outside.value.period_coverage.covered_last_month == date(2025, 12, 1)
    assert calls == []


def test_published_profile_checks_exact_local_closure_without_oracle_or_grant(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    provider, expected_profile, _, calls = _metadata_reader_fixture(monkeypatch, tmp_path)
    profile = provider.published_profile("sales_order_count_by_month")
    assert profile == expected_profile
    assert calls == []
    with pytest.raises(LfRuntimeClosureError, match="LF_RUNTIME_QUERY_NOT_APPROVED"):
        provider.published_profile("unpublished-query")
    assert calls == []


@pytest.mark.parametrize("registry_name", ["profile", "binding", "gate"])
def test_published_profile_rejects_unavailable_artifacts_before_oracle(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    registry_name: str,
) -> None:
    provider, _, paths, calls = _metadata_reader_fixture(monkeypatch, tmp_path)
    paths[registry_name].write_text("{}", encoding="utf-8")
    with pytest.raises(LfRuntimeClosureError, match="LF_RUNTIME_ARTIFACT_INVALID"):
        provider.published_profile("sales_order_count_by_month")
    assert calls == []


def _metadata_reader_fixture(monkeypatch, tmp_path):
    from app.tests.test_governed_analytics_execution_v2 import _fixture

    _, closure, *_ = _fixture(monkeypatch, "sales_order_count_by_month")
    profiles = FileSystemAnalyticsDataProfileRegistry(tmp_path / "profiles")
    bindings = FileSystemAnalyticsSourceBindingRegistry(tmp_path / "bindings")
    gates = FileSystemAnalyticsDataQualityGateRegistry(tmp_path / "gates")
    paths = {}
    # Fixtures exercise exact read validation; publication has its own atomic-write tests.
    for name, registry, artifact in (
        ("profile", profiles, closure.data_profile),
        ("binding", bindings, closure.source_binding),
        ("gate", gates, closure.data_quality_gate),
    ):
        path = registry.artifact_path(artifact.to_ref())
        path.parent.mkdir(parents=True)
        path.write_bytes(registry.serialize(artifact))
        paths[name] = path
    calls = []
    provider = _provider(profiles=profiles, bindings=bindings, gates=gates, rows=(), calls=calls)
    return provider, closure.data_profile, paths, calls


def test_preflight_drift_and_read_failure_are_cached_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    exact, _, _, _, rows = _install_test_policy(monkeypatch, tmp_path, source_id=LF_SALES_SOURCE_ID)
    drifted = rows + (("DISSUSER", "LF_CESHI", "UNEXPECTED", "NUMBER", "Y", 3, 0, 10, 0),)
    calls: list[str] = []

    @contextmanager
    def drift_connection(source_id: str):
        calls.append(source_id)
        yield _Connection(drifted)

    preflight = LfOracleSchemaFingerprintPreflight(readonly_connection_for_source=drift_connection)
    for _ in range(2):
        with pytest.raises(LfRuntimeClosureError) as drift:
            preflight.verify(request_id="request-1", source_id=exact.source_id)
        assert drift.value.code == "LF_RUNTIME_SCHEMA_FINGERPRINT_MISMATCH"
    assert calls == [LF_SALES_SOURCE_ID]

    failures: list[str] = []

    @contextmanager
    def failed_connection(source_id: str):
        failures.append(source_id)
        raise PermissionError("dictionary access denied")
        yield  # pragma: no cover

    failed = LfOracleSchemaFingerprintPreflight(readonly_connection_for_source=failed_connection)
    for _ in range(2):
        with pytest.raises(LfRuntimeClosureError) as unavailable:
            failed.verify(request_id="request-2", source_id=exact.source_id)
        assert unavailable.value.code == "LF_RUNTIME_SCHEMA_PREFLIGHT_FAILED"
    assert failures == [LF_SALES_SOURCE_ID]


def test_fixed_runtime_refs_pin_the_owner_accepted_revisions_and_hashes() -> None:
    assert LF_SALES_PROFILE_REF.artifact_hash == (
        "7c3bc6436f39abed25d7c6d8d7b2dc20d545885585006a8de8e8f4b93ca5ea40"
    )
    assert LF_SALES_BINDING_REF.artifact_hash == (
        "b92710d7fdd9b81833d5099bec0fe2829ea3c69ed59de564e17c83dd166358c4"
    )
    assert LF_SALES_GATE_REF.artifact_hash == (
        "d0dbfcbaeda05424f0662985757d49db2979b7b5a36a59b2ebd95dfcf53c6f69"
    )
    assert LF_LOGISTICS_PROFILE_REF.artifact_hash == (
        "e6487bb980e568223602b5bf281f97621aa2728ec8b9b24f5272bcfdb50e4c67"
    )
    assert LF_LOGISTICS_BINDING_REF.artifact_hash == (
        "9475db28fa2fdaf6a4a6ec8522d3c64955b24aa6e869a2fc3da65f075005481a"
    )
    assert LF_LOGISTICS_GATE_REF.artifact_hash == (
        "238323bded0d9902800f24c2a5f03c17464efa31d50ae90dd27b2b1370c2ddfa"
    )


def test_provider_rejects_unapproved_query_without_any_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(runtime_module, "_LF_RUNTIME_POLICIES", {})
    with pytest.raises(LfRuntimeClosureError) as failure:
        runtime_module._policy_for_query("p0_monthly_sales")
    assert failure.value.code == "LF_RUNTIME_QUERY_NOT_APPROVED"


def test_policy_refs_are_deterministic_and_unknown_grant_ids_fail_closed() -> None:
    grant = _grant(
        source_id=LF_SALES_SOURCE_ID,
        profile_version="sales-lf-2024-2025.2026-08-24.v1",
        binding_version="sales-lf-2024-2025-sales-order.v1",
    )
    first = resolve_lf_policy_refs(grant=grant, source_id=LF_SALES_SOURCE_ID)
    second = resolve_lf_policy_refs(grant=grant, source_id=LF_SALES_SOURCE_ID)

    assert first == second
    assert all(item.revision == 1 for refs in first for item in refs)
    assert all(len(item.artifact_hash) == 64 for refs in first for item in refs)

    unknown = grant.model_copy(update={"row_policy_refs": ("row-policy:unpublished-lf",)})
    with pytest.raises(LfRuntimeClosureError) as failure:
        resolve_lf_policy_refs(grant=unknown, source_id=LF_SALES_SOURCE_ID)
    assert failure.value.code == "LF_RUNTIME_SCOPE_ROW_POLICY_INVALID"
