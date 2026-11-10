from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from app.application.data_services.analytics_data_profile_registry import (
    FileSystemAnalyticsDataProfileRegistry,
)
from app.application.orchestration.governed_sales_runtime_artifacts import (
    GovernedP0SalesRuntimeArtifactProvider,
    GovernedSalesRuntimeArtifactError,
)
from app.domain.agent_run.governed_analytics_policy import (
    P0_SALES_ALLOWED_LOGICAL_FIELDS,
    P0_SALES_DIMENSION_IDS,
    P0_SALES_FIELD_POLICY_ID,
    P0_SALES_METRIC_IDS,
    P0_SALES_POLICY_VERSION,
    P0_SALES_ROW_POLICY_ID,
    P0_SALES_SOURCE_IDS,
    FieldPolicyArtifactV1,
    GovernedAnalyticsPolicyScopeV1,
    RowPolicyArtifactV1,
    SalesStatusBucketPredicateV1,
)
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.analytics.data_profile import SingleSourceDataProfileV1
from app.domain.analytics.data_quality import (
    SalesLogisticsDataQualityGateV1,
    SalesLogisticsDataQualityPolicyV1,
    evaluate_sales_logistics_batch,
)
from app.domain.analytics.metric_registry import (
    SALES_ORDER_PERIOD_V1,
    governed_metric_by_id,
)
from app.domain.analytics.sales_logistics_model import SalesOrder
from app.domain.analytics.semantic_refs import (
    DimensionRefV2,
    MetricRefV2,
    StatusPolicyRefV1,
    TimeRoleRefV2,
)
from app.domain.analytics.source_binding import (
    P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2,
    SourceBindingV2,
)
from app.domain.db.catalog import P0_SALES_MONTHLY_QUERY_ID
from app.domain.query_routing.analysis_directive_v2 import AnalysisDirectiveV2
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant

NOW = datetime(2026, 8, 21, 12, tzinfo=UTC)


def _profile(**updates: object) -> SingleSourceDataProfileV1:
    values: dict[str, object] = {
        "profile_id": "profile:or-sales-observed-20260821",
        "revision": 1,
        "profile_version": "or-sales-observed.2026-08-21.1",
        "profile_family": "or-ep-operational.v1",
        "source_system": "or-sales-operational",
        "source_role": "sales",
        "source_binding_version": P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2.binding_version,
        "schema_fingerprint": "a" * 64,
        "content_fingerprint": "b" * 64,
        "source_observed_at": NOW,
        "data_as_of": datetime(2022, 6, 6, 18, tzinfo=UTC),
        "row_count": 2,
        "date_ranges": (
            {
                "time_role_id": "sales_order_period",
                "range_start": datetime(2020, 1, 1, tzinfo=UTC),
                "range_end": datetime(2022, 6, 6, 18, tzinfo=UTC),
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
        "data_quality": (
            {
                "quality_metric_id": "key_valid_ratio",
                "value": Decimal("1"),
                "unit": "ratio",
                "status": "pass",
            },
        ),
        "limitations": (),
    }
    values.update(updates)
    return SingleSourceDataProfileV1.create(**values)


def _grant(profile: SingleSourceDataProfileV1, **updates: object) -> AuthorizedScopeGrant:
    values: dict[str, object] = {
        "grant_id": "grant:p0-sales-monthly",
        "request_id": "request:p0-sales-monthly",
        "trace_id": "request:p0-sales-monthly",
        "actor_id": "owner-1",
        "role": "analyst",
        "workspace": "business",
        "capability_registry_version": "capability-registry.v1",
        "data_profile_version": profile.profile_version,
        "source_binding_version": profile.source_binding_version,
        "requested_goal_types": ("business.descriptive_analysis",),
        "authorized_goal_types": ("business.descriptive_analysis",),
        "authorized_capability_ids": ("descriptive_analytics",),
        "authorized_source_ids": P0_SALES_SOURCE_IDS,
        "authorized_entity_ids": (),
        "row_policy_refs": (P0_SALES_ROW_POLICY_ID,),
        "field_policy_refs": (P0_SALES_FIELD_POLICY_ID,),
        "scope_outcome": "full",
        "issued_at": NOW,
        "expires_at": NOW + timedelta(minutes=5),
    }
    values.update(updates)
    return AuthorizedScopeGrant.model_validate(values)


def _policies() -> tuple[RowPolicyArtifactV1, FieldPolicyArtifactV1]:
    scope = GovernedAnalyticsPolicyScopeV1(
        authorized_source_ids=P0_SALES_SOURCE_IDS,
        authorized_entity_ids=(),
        allowed_metric_ids=P0_SALES_METRIC_IDS,
        allowed_dimension_ids=P0_SALES_DIMENSION_IDS,
    )
    return (
        RowPolicyArtifactV1.create(
            policy_id=P0_SALES_ROW_POLICY_ID,
            revision=1,
            policy_version=P0_SALES_POLICY_VERSION,
            scope=scope,
            logical_predicates=(SalesStatusBucketPredicateV1(),),
        ),
        FieldPolicyArtifactV1.create(
            policy_id=P0_SALES_FIELD_POLICY_ID,
            revision=1,
            policy_version=P0_SALES_POLICY_VERSION,
            scope=scope,
            allowlisted_logical_fields=P0_SALES_ALLOWED_LOGICAL_FIELDS,
        ),
    )


def _binding(profile: SingleSourceDataProfileV1) -> SourceBindingV2:
    return P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2.publish(profile=profile, status="enabled")


class _SourceBindingRegistry:
    def __init__(self, profile: SingleSourceDataProfileV1) -> None:
        self.binding = _binding(profile)

    def load(
        self,
        ref: VersionedArtifactRefV1,
        *,
        expected_binding_version: str,
        expected_profile_ref: VersionedArtifactRefV1,
    ) -> SourceBindingV2:
        if (
            ref != self.binding.to_ref()
            or expected_binding_version != self.binding.binding_version
            or expected_profile_ref != self.binding.profile_ref
        ):
            raise KeyError(ref)
        return self.binding


def _provider(
    registry: FileSystemAnalyticsDataProfileRegistry,
    profile: SingleSourceDataProfileV1,
    *,
    row_policy: RowPolicyArtifactV1 | None = None,
    field_policy: FieldPolicyArtifactV1 | None = None,
    data_quality_gate: SalesLogisticsDataQualityGateV1 | None = None,
) -> GovernedP0SalesRuntimeArtifactProvider:
    default_row, default_field = _policies()
    row = row_policy or default_row
    field = field_policy or default_field
    gate = data_quality_gate or _quality_gate(profile)
    return GovernedP0SalesRuntimeArtifactProvider(
        profile_registry=registry,
        source_binding_registry=_SourceBindingRegistry(profile),
        row_policy_loader=lambda policy_id: {row.policy_id: row}[policy_id],
        field_policy_loader=lambda policy_id: {field.policy_id: field}[policy_id],
        data_quality_gate_loader=lambda gate_ref: (
            gate if gate_ref == gate.to_ref() else (_ for _ in ()).throw(KeyError(gate_ref))
        ),
    )


def _quality_gate(
    profile: SingleSourceDataProfileV1,
    *,
    data_profile_refs: tuple[VersionedArtifactRefV1, ...] | None = None,
    orders: tuple[SalesOrder, ...] | None = None,
) -> SalesLogisticsDataQualityGateV1:
    policy = SalesLogisticsDataQualityPolicyV1.create(
        policy_id="data-quality:p0-sales",
        revision=1,
        policy_version="p0-sales.v1",
        sentinel_date_rules=(),
    )
    return evaluate_sales_logistics_batch(
        gate_id="data-quality-gate:p0-sales-monthly",
        orders=orders if orders is not None else _orders(profile.row_count),
        order_items=(),
        shipments=(),
        bridges=(),
        policy=policy,
        data_profile_refs=data_profile_refs or (profile.to_ref(),),
    )


def _orders(count: int) -> tuple[SalesOrder, ...]:
    return tuple(
        SalesOrder(
            source_order_id=f"order-{index}",
            order_num=f"SO-{index}",
            order_date=datetime(2022, 6, 1 + index, tzinfo=UTC),
            order_status=4,
            sales_customer="governed-customer",
            total_amount=Decimal("10"),
            actual_payable_amount=Decimal("9"),
        )
        for index in range(count)
    )


def _directive() -> AnalysisDirectiveV2:
    return AnalysisDirectiveV2(
        directive_id="directive:p0-sales-monthly",
        analysis_kind="descriptive_analysis",
        resolved_query="governed monthly sales",
        goal_refs=("business.descriptive_analysis",),
        subject_refs=("sales_order",),
        metric_refs=tuple(
            MetricRefV2(
                metric_id=metric_id,
                definition_version=governed_metric_by_id(metric_id).definition_version,
            )
            for metric_id in P0_SALES_METRIC_IDS
        ),
        dimension_refs=(DimensionRefV2(dimension_id="sales_month", definition_version="v1"),),
        time_scope="2022-04-01/2022-07-01",
        time_role_ref=TimeRoleRefV2(
            time_role_id=SALES_ORDER_PERIOD_V1.time_role_id,
            definition_version=SALES_ORDER_PERIOD_V1.definition_version,
        ),
        filter_policy_refs=tuple(
            StatusPolicyRefV1(status_policy_id=value, definition_version="v1")
            for value in ("sales_order_metric_validity", "locked_sales_order_only")
        ),
        semantic_registry_version="sales-logistics-semantics.v1",
    )


def test_provider_resolves_real_profile_binding_policies_catalog_and_compiler(
    tmp_path: Path,
) -> None:
    registry = FileSystemAnalyticsDataProfileRegistry(tmp_path)
    profile = _profile()
    profile_ref = registry.publish(profile)
    grant = _grant(profile)
    gate = _quality_gate(profile)
    bundle = _provider(registry, profile, data_quality_gate=gate).resolve(
        profile_id=profile.profile_id,
        profile_version=profile.profile_version,
        profile_ref=profile_ref,
        source_binding_ref=_binding(profile).to_ref(),
        data_quality_gate_ref=gate.to_ref(),
        scope_grant=grant,
    )

    assert bundle.data_profile == profile
    assert bundle.source_binding.profile_ref == profile_ref
    assert bundle.source_binding.status == "enabled"
    assert (
        bundle.catalog.resolve_analytics(P0_SALES_MONTHLY_QUERY_ID).data_profile_ref == profile_ref
    )
    assert bundle.source_reference_date == date(2022, 6, 7)

    runtime = RuntimeLineageRefV1.build(
        release_id="release:p0-sales",
        runtime_data_profile_refs=(profile_ref,),
        capability_registry_version=grant.capability_registry_version,
        source_binding_versions=(bundle.source_binding.binding_version,),
        policy_snapshot_version="policy-snapshot:p0-sales.v1",
    )
    compiled = bundle.build_monthly_execution_input(
        execution_input_id="p0-sales-monthly-2022-q2",
        analysis_directive=_directive(),
        runtime_lineage=runtime,
        period_start=date(2022, 4, 1),
        period_end_exclusive=date(2022, 7, 1),
    )

    assert compiled.data_profile == profile
    assert compiled.source_binding == bundle.source_binding
    assert compiled.scope_grant == grant


@pytest.mark.parametrize("identity_field", ("profile_id", "profile_version", "profile_hash"))
def test_provider_rejects_wrong_explicit_profile_identity(
    tmp_path: Path,
    identity_field: str,
) -> None:
    registry = FileSystemAnalyticsDataProfileRegistry(tmp_path)
    profile = _profile()
    profile_ref = registry.publish(profile)
    values = {
        "profile_id": profile.profile_id,
        "profile_version": profile.profile_version,
        "profile_ref": profile_ref,
        "source_binding_ref": _binding(profile).to_ref(),
        "data_quality_gate_ref": _quality_gate(profile).to_ref(),
        "scope_grant": _grant(profile),
    }
    if identity_field == "profile_id":
        values["profile_id"] = "profile:wrong"
    elif identity_field == "profile_version":
        values["profile_version"] = "or-sales-observed.wrong"
    else:
        values["profile_ref"] = profile_ref.model_copy(update={"artifact_hash": "0" * 64})

    with pytest.raises(GovernedSalesRuntimeArtifactError):
        _provider(registry, profile).resolve(**values)


@pytest.mark.parametrize(
    ("source_system", "profile_family", "source_role"),
    (
        ("ep-logistics-operational", "or-ep-operational.v1", "logistics"),
        ("lf-sales-validation", "lf-validation.v1", "sales"),
    ),
)
def test_provider_rejects_wrong_profile_source_or_family(
    tmp_path: Path,
    source_system: str,
    profile_family: str,
    source_role: str,
) -> None:
    registry = FileSystemAnalyticsDataProfileRegistry(tmp_path)
    profile = _profile(
        profile_id=f"profile:{source_system}",
        profile_version=f"{source_system}.v1",
        source_system=source_system,
        profile_family=profile_family,
        source_role=source_role,
    )
    profile_ref = registry.publish(profile)

    with pytest.raises(GovernedSalesRuntimeArtifactError):
        gate = _quality_gate(profile)
        _provider(registry, _profile(), data_quality_gate=gate).resolve(
            profile_id=profile.profile_id,
            profile_version=profile.profile_version,
            profile_ref=profile_ref,
            source_binding_ref=_binding(_profile()).to_ref(),
            data_quality_gate_ref=gate.to_ref(),
            scope_grant=_grant(profile),
        )


@pytest.mark.parametrize(
    "grant_update",
    (
        {"authorized_source_ids": ("or-sales-operational", "sqlite-validation")},
        {"authorized_capability_ids": ("descriptive_analytics", "rag_retrieval")},
        {"authorized_entity_ids": ("sales-order:1",)},
        {"data_profile_version": "cross-profile.v1"},
        {"source_binding_version": "cross-binding.v1"},
        {"row_policy_refs": ("row-policy:other",)},
        {"field_policy_refs": ("field-policy:other",)},
    ),
)
def test_provider_rejects_scope_cross_profile_or_policy_mismatch(
    tmp_path: Path,
    grant_update: dict[str, object],
) -> None:
    registry = FileSystemAnalyticsDataProfileRegistry(tmp_path)
    profile = _profile()
    profile_ref = registry.publish(profile)
    grant = _grant(profile, **grant_update)

    with pytest.raises(GovernedSalesRuntimeArtifactError):
        gate = _quality_gate(profile)
        _provider(registry, profile, data_quality_gate=gate).resolve(
            profile_id=profile.profile_id,
            profile_version=profile.profile_version,
            profile_ref=profile_ref,
            source_binding_ref=_binding(profile).to_ref(),
            data_quality_gate_ref=gate.to_ref(),
            scope_grant=grant,
        )


def test_provider_and_bundle_reject_tampered_policy_or_binding(tmp_path: Path) -> None:
    registry = FileSystemAnalyticsDataProfileRegistry(tmp_path)
    profile = _profile()
    profile_ref = registry.publish(profile)
    grant = _grant(profile)
    row_policy, _ = _policies()
    forged_row = row_policy.model_copy(update={"content_hash": "0" * 64})

    with pytest.raises(GovernedSalesRuntimeArtifactError):
        gate = _quality_gate(profile)
        _provider(
            registry,
            profile,
            row_policy=forged_row,
            data_quality_gate=gate,
        ).resolve(
            profile_id=profile.profile_id,
            profile_version=profile.profile_version,
            profile_ref=profile_ref,
            source_binding_ref=_binding(profile).to_ref(),
            data_quality_gate_ref=gate.to_ref(),
            scope_grant=grant,
        )

    bundle = _provider(registry, profile, data_quality_gate=gate).resolve(
        profile_id=profile.profile_id,
        profile_version=profile.profile_version,
        profile_ref=profile_ref,
        source_binding_ref=_binding(profile).to_ref(),
        data_quality_gate_ref=gate.to_ref(),
        scope_grant=grant,
    )
    forged_binding = bundle.source_binding.model_copy(update={"content_hash": "0" * 64})
    with pytest.raises(GovernedSalesRuntimeArtifactError):
        replace(bundle, source_binding=forged_binding)


def test_provider_requires_the_exact_published_source_binding_ref(tmp_path: Path) -> None:
    registry = FileSystemAnalyticsDataProfileRegistry(tmp_path)
    profile = _profile()
    profile_ref = registry.publish(profile)
    gate = _quality_gate(profile)

    with pytest.raises(GovernedSalesRuntimeArtifactError):
        _provider(registry, profile, data_quality_gate=gate).resolve(
            profile_id=profile.profile_id,
            profile_version=profile.profile_version,
            profile_ref=profile_ref,
            source_binding_ref=_binding(profile)
            .to_ref()
            .model_copy(update={"artifact_hash": "0" * 64}),
            data_quality_gate_ref=gate.to_ref(),
            scope_grant=_grant(profile),
        )


def test_provider_rejects_gate_ref_hash_profile_grain_and_decision_mismatch(
    tmp_path: Path,
) -> None:
    registry = FileSystemAnalyticsDataProfileRegistry(tmp_path)
    profile = _profile()
    profile_ref = registry.publish(profile)
    grant = _grant(profile)
    accepted = _quality_gate(profile)

    wrong_ref = accepted.to_ref().model_copy(update={"artifact_hash": "0" * 64})
    with pytest.raises(GovernedSalesRuntimeArtifactError):
        _provider(registry, profile, data_quality_gate=accepted).resolve(
            profile_id=profile.profile_id,
            profile_version=profile.profile_version,
            profile_ref=profile_ref,
            source_binding_ref=_binding(profile).to_ref(),
            data_quality_gate_ref=wrong_ref,
            scope_grant=grant,
        )

    other_profile = _profile(
        profile_id="profile:other-or-sales",
        profile_version="or-sales-observed.other",
        content_fingerprint="c" * 64,
    )
    cross_profile = _quality_gate(
        profile,
        data_profile_refs=(other_profile.to_ref(),),
    )

    grain_payload = accepted.model_dump(exclude={"schema_version", "content_hash"})
    grain_gates = [dict(item) for item in grain_payload["grain_gates"]]
    grain_gates[0]["dedupe_key_id"] = "wrong_order_key"
    grain_payload["grain_gates"] = tuple(grain_gates)
    wrong_grain = SalesLogisticsDataQualityGateV1.create(**grain_payload)

    rejected_payload = accepted.model_dump(exclude={"schema_version", "content_hash"})
    rejected_grains = [dict(item) for item in rejected_payload["grain_gates"]]
    rejected_grains[0].update(
        input_row_count=2,
        unique_row_count=1,
        duplicate_row_count=1,
        aggregation_eligible=False,
    )
    rejected_payload.update(
        grain_gates=tuple(rejected_grains),
        accepted_for_aggregation=False,
        fact_row_count=2,
    )
    rejected = SalesLogisticsDataQualityGateV1.create(**rejected_payload)
    forged = accepted.model_copy(update={"content_hash": "0" * 64})
    zero_row_observation = _quality_gate(profile, orders=())
    unrelated_count_observation = _quality_gate(profile, orders=_orders(1))

    for candidate in (
        cross_profile,
        wrong_grain,
        rejected,
        forged,
        zero_row_observation,
        unrelated_count_observation,
    ):
        with pytest.raises(GovernedSalesRuntimeArtifactError):
            _provider(registry, profile, data_quality_gate=candidate).resolve(
                profile_id=profile.profile_id,
                profile_version=profile.profile_version,
                profile_ref=profile_ref,
                source_binding_ref=_binding(profile).to_ref(),
                data_quality_gate_ref=candidate.to_ref(),
                scope_grant=grant,
            )


def test_provider_has_no_latest_or_system_profile_fallback(tmp_path: Path) -> None:
    registry = FileSystemAnalyticsDataProfileRegistry(tmp_path)
    profile = _profile()
    registry.publish(profile)
    gate = _quality_gate(profile)
    provider = _provider(registry, profile, data_quality_gate=gate)

    with pytest.raises(TypeError):
        provider.resolve(  # type: ignore[call-arg]
            profile_version=profile.profile_version,
            profile_ref=profile.to_ref(),
            source_binding_ref=_binding(profile).to_ref(),
            data_quality_gate_ref=gate.to_ref(),
            scope_grant=_grant(profile),
        )
    with pytest.raises(GovernedSalesRuntimeArtifactError):
        provider.resolve(
            profile_id="profile:unpublished",
            profile_version=profile.profile_version,
            profile_ref=profile.to_ref().model_copy(update={"artifact_id": "profile:unpublished"}),
            source_binding_ref=_binding(profile).to_ref(),
            data_quality_gate_ref=gate.to_ref(),
            scope_grant=_grant(profile),
        )
