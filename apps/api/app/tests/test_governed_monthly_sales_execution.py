from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.application.execution.governed_monthly_sales_execution import (
    GOVERNED_MONTHLY_SALES_EXECUTION_INPUT_V1_SCHEMA_VERSION,
    PARTIAL_PERIOD_DATA_AS_OF,
    GovernedMonthlySalesAggregateRowV1,
    GovernedMonthlySalesExecutionInputV1,
    compile_governed_monthly_sales_execution,
    map_monthly_sales_rows_to_data_view,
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
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1
from app.domain.analytics.data_profile import SingleSourceDataProfileV1
from app.domain.analytics.data_quality import (
    SalesLogisticsDataQualityPolicyV1,
    evaluate_sales_logistics_batch,
)
from app.domain.analytics.dimension_registry import governed_dimension_by_id
from app.domain.analytics.metric_registry import (
    SALES_ORDER_PERIOD_V1,
    SOURCE_CURRENCY_UNCONFIRMED_LIMITATION,
    governed_metric_by_id,
    governed_status_policy_by_id,
)
from app.domain.analytics.semantic_refs import (
    DimensionRefV2,
    MetricRefV2,
    StatusPolicyRefV1,
    TimeRoleRefV2,
)
from app.domain.analytics.sales_logistics_model import SalesOrder
from app.domain.analytics.source_binding import P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2
from app.domain.db.catalog import (
    P0_SALES_MONTHLY_QUERY_ID,
    build_p0_sales_analytics_catalog,
)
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
        "data_as_of": NOW - timedelta(minutes=5),
        "row_count": 10,
        "date_ranges": (
            {
                "time_role_id": "sales_order_period",
                "range_start": datetime(2020, 1, 1, tzinfo=UTC),
                "range_end": datetime(2026, 8, 1, tzinfo=UTC),
                "non_null_row_count": 10,
            },
        ),
        "key_uniqueness": (
            {
                "semantic_key_id": "source_order_id",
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
                "value": Decimal("1"),
                "unit": "ratio",
                "status": "pass",
            },
        ),
        "limitations": (),
    }
    values.update(updates)
    return SingleSourceDataProfileV1.create(**values)


def _grant(profile: SingleSourceDataProfileV1) -> AuthorizedScopeGrant:
    return AuthorizedScopeGrant.model_validate(
        {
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
    )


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


def _directive() -> AnalysisDirectiveV2:
    return AnalysisDirectiveV2(
        directive_id="directive:p0-sales-monthly",
        analysis_kind="descriptive_analysis",
        resolved_query="monthly sales order totals with locked orders reported separately",
        goal_refs=("business.descriptive_analysis",),
        subject_refs=("sales_order",),
        metric_refs=tuple(
            MetricRefV2(
                metric_id=value,
                definition_version=governed_metric_by_id(value).definition_version,
            )
            for value in P0_SALES_METRIC_IDS
        ),
        dimension_refs=(DimensionRefV2(dimension_id="sales_month", definition_version="v1"),),
        time_scope="2022-06-01/2022-08-01",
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


def _compiled(
    *,
    data_as_of: datetime | None = None,
    period_start: date = date(2022, 6, 1),
    period_end_exclusive: date = date(2022, 8, 1),
) -> GovernedMonthlySalesExecutionInputV1:
    profile = _profile(**({"data_as_of": data_as_of} if data_as_of is not None else {}))
    grant = _grant(profile)
    binding = P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2.publish(
        profile=profile,
        status="enabled",
    )
    quality_policy = SalesLogisticsDataQualityPolicyV1.create(
        policy_id="data-quality:p0-sales",
        revision=1,
        policy_version="p0-sales.v1",
        sentinel_date_rules=(),
    )
    observed_order = SalesOrder(
        source_order_id="source-order:p0-sales-fixture",
        order_num="RD202206010001",
        order_date=datetime(2022, 6, 1, 8, tzinfo=UTC),
        order_status=4,
        sales_customer="fixture-customer",
        total_amount=Decimal("120.50"),
        actual_payable_amount=Decimal("118.00"),
    )
    gate = evaluate_sales_logistics_batch(
        gate_id="data-quality-gate:p0-sales-monthly",
        orders=(observed_order,),
        order_items=(),
        shipments=(),
        bridges=(),
        policy=quality_policy,
        data_profile_refs=(profile.to_ref(),),
    )
    row_policy, field_policy = _policies()
    runtime = RuntimeLineageRefV1.build(
        release_id="release:p0-sales",
        runtime_data_profile_refs=(profile.to_ref(),),
        capability_registry_version=grant.capability_registry_version,
        source_binding_versions=(binding.binding_version,),
        policy_snapshot_version="policy-snapshot:p0-sales.v1",
    )
    return compile_governed_monthly_sales_execution(
        execution_input_id="p0-sales-monthly-2022-06",
        catalog=build_p0_sales_analytics_catalog(profile=profile, grant=grant),
        query_id=P0_SALES_MONTHLY_QUERY_ID,
        grant=grant,
        analysis_directive=_directive(),
        data_profile=profile,
        source_binding=binding,
        data_quality_gate=gate,
        row_policy=row_policy,
        field_policy=field_policy,
        runtime_lineage=runtime,
        period_start=period_start,
        period_end_exclusive=period_end_exclusive,
    )


def _row(**updates: object) -> GovernedMonthlySalesAggregateRowV1:
    values: dict[str, object] = {
        "period_month": date(2022, 6, 1),
        "sales_order_count": Decimal("3"),
        "sales_amount_total": Decimal("120.50"),
        "sales_actual_payable_total": None,
        "locked_sales_order_count": Decimal("1"),
        "locked_sales_amount_total": Decimal("20.00"),
        "locked_sales_actual_payable_total": Decimal("18.00"),
    }
    values.update(updates)
    return GovernedMonthlySalesAggregateRowV1.model_validate(values)


def test_compiler_closes_every_resolved_artifact_without_runtime_or_sql() -> None:
    compiled = _compiled()

    assert compiled == _compiled()
    assert compiled.query_spec.matches_analysis_directive(compiled.analysis_directive)
    assert compiled.query_spec.parameter_bindings_ref == compiled.parameter_bindings.to_ref()
    assert (
        tuple(
            item.to_parameter_ref()
            for item in sorted(compiled.parameter_schemas, key=lambda value: value.parameter_name)
        )
        == compiled.parameter_bindings.parameter_schema_refs
    )
    assert compiled.query_spec.data_profile_refs == (compiled.data_profile.to_ref(),)
    assert compiled.query_spec.source_binding_refs == (compiled.source_binding.to_ref(),)
    assert compiled.query_spec.row_policy_refs == (compiled.row_policy.to_ref(),)
    assert compiled.query_spec.field_policy_refs == (compiled.field_policy.to_ref(),)
    assert compiled.semantic_closure.query_spec == compiled.query_spec
    serialized = (
        compiled.analysis_directive.model_dump_json()
        + compiled.query_spec.model_dump_json()
        + compiled.parameter_bindings.model_dump_json()
    ).lower()
    assert "select " not in serialized
    assert "dissuser" not in serialized
    assert "totalamount" not in serialized
    assert "phone" not in serialized


def test_execution_input_is_a_versioned_self_verifying_artifact() -> None:
    compiled = _compiled()
    restored = GovernedMonthlySalesExecutionInputV1.model_validate_json(compiled.model_dump_json())

    assert restored == compiled
    assert compiled.schema_version == GOVERNED_MONTHLY_SALES_EXECUTION_INPUT_V1_SCHEMA_VERSION
    assert compiled.revision == 1
    assert compiled.to_ref().artifact_id == compiled.execution_input_id
    assert compiled.to_ref().artifact_schema_version == compiled.schema_version
    assert compiled.to_ref().revision == compiled.revision
    assert compiled.to_ref().artifact_hash == compiled.content_hash

    missing_hash = compiled.model_dump(mode="json", exclude={"content_hash"})
    with pytest.raises(ValidationError, match="content_hash"):
        GovernedMonthlySalesExecutionInputV1.model_validate(missing_hash)

    tampered = compiled.model_dump(mode="json")
    tampered["execution_input_id"] = "p0-sales-monthly-tampered"
    with pytest.raises(ValidationError, match="content hash mismatch"):
        GovernedMonthlySalesExecutionInputV1.model_validate(tampered)

    wrong_schema = compiled.model_dump(mode="json")
    wrong_schema["schema_version"] = "governed-monthly-sales-execution-input.v2"
    with pytest.raises(ValidationError, match="schema_version"):
        GovernedMonthlySalesExecutionInputV1.model_validate(wrong_schema)


def test_mapper_emits_six_decimal_observations_and_keeps_status_7_separate() -> None:
    payload = map_monthly_sales_rows_to_data_view(
        execution_input=_compiled(),
        rows=(_row(),),
        data_view_id="monthly-sales-view",
        source_provenance_hash="a" * 64,
    )

    assert payload.row_count == 1
    assert len(payload.observations) == 6
    by_metric = {item.metric_id: item for item in payload.observations}
    assert set(by_metric) == set(P0_SALES_METRIC_IDS)
    assert by_metric["sales_amount_total"].value_decimal == Decimal("120.50")
    assert by_metric["sales_actual_payable_total"].value_decimal is None
    assert by_metric["sales_actual_payable_total"].null_state == "missing"
    assert SOURCE_CURRENCY_UNCONFIRMED_LIMITATION in (
        by_metric["sales_actual_payable_total"].limitation_codes
    )
    assert {
        item.filter_policy_id for item in by_metric["sales_order_count"].filter_policy_refs
    } == {"sales_order_metric_validity"}
    assert {
        item.filter_policy_id for item in by_metric["locked_sales_order_count"].filter_policy_refs
    } == {"locked_sales_order_only"}
    assert by_metric["sales_order_count"].dimension_coordinates[0].coordinate_value == "2022-06"
    assert by_metric["sales_order_count"].period_end == date(2022, 6, 30)

    from_mapping = map_monthly_sales_rows_to_data_view(
        execution_input=_compiled(),
        rows=(_row().model_dump(),),
        data_view_id="monthly-sales-mapping-view",
        source_provenance_hash="b" * 64,
    )
    assert len(from_mapping.observations) == 6


def test_mapper_marks_only_months_beyond_business_timezone_cutoff_as_partial() -> None:
    compiled = _compiled(data_as_of=datetime(2022, 7, 6, 15, 30, tzinfo=UTC))
    payload = map_monthly_sales_rows_to_data_view(
        execution_input=compiled,
        rows=(
            _row(),
            _row(period_month=date(2022, 7, 1)),
        ),
        data_view_id="monthly-sales-partial-cutoff",
        source_provenance_hash="c" * 64,
    )
    by_month_metric = {
        (item.period_start, item.metric_id): item.limitation_codes for item in payload.observations
    }

    assert by_month_metric[(date(2022, 6, 1), "sales_order_count")] == ()
    assert by_month_metric[(date(2022, 7, 1), "sales_order_count")] == (PARTIAL_PERIOD_DATA_AS_OF,)
    assert by_month_metric[(date(2022, 6, 1), "sales_amount_total")] == (
        SOURCE_CURRENCY_UNCONFIRMED_LIMITATION,
    )
    assert by_month_metric[(date(2022, 7, 1), "sales_amount_total")] == (
        SOURCE_CURRENCY_UNCONFIRMED_LIMITATION,
        PARTIAL_PERIOD_DATA_AS_OF,
    )

    asia_month_end = _compiled(
        data_as_of=datetime(2022, 7, 30, 16, 30, tzinfo=UTC),
    )
    complete_in_business_timezone = map_monthly_sales_rows_to_data_view(
        execution_input=asia_month_end,
        rows=(_row(period_month=date(2022, 7, 1)),),
        data_view_id="monthly-sales-business-timezone-cutoff",
        source_provenance_hash="d" * 64,
    )
    count = next(
        item
        for item in complete_in_business_timezone.observations
        if item.metric_id == "sales_order_count"
    )
    assert count.limitation_codes == ()


@pytest.mark.parametrize("value", (1.5, 1, "1.5", True))
def test_monthly_row_rejects_non_decimal_metric_values(value: object) -> None:
    with pytest.raises(ValidationError, match="Decimal or NULL"):
        _row(sales_amount_total=value)


def test_monthly_row_rejects_non_month_boundary_and_datetime() -> None:
    with pytest.raises(ValidationError, match="first day"):
        _row(period_month=date(2022, 6, 2))
    with pytest.raises(ValidationError, match="calendar date"):
        _row(period_month=datetime(2022, 6, 1, tzinfo=UTC))


def test_mapper_rejects_unregistered_or_pii_row_fields() -> None:
    unsafe = {**_row().model_dump(), "customer_phone": "13800000000"}
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        map_monthly_sales_rows_to_data_view(
            execution_input=_compiled(),
            rows=(unsafe,),
            data_view_id="unsafe-monthly-sales-view",
            source_provenance_hash="a" * 64,
        )


def test_mapper_rejects_duplicate_months_and_bad_provenance() -> None:
    with pytest.raises(ValueError, match="unique by period_month"):
        map_monthly_sales_rows_to_data_view(
            execution_input=_compiled(),
            rows=(_row(), _row()),
            data_view_id="monthly-sales-view",
            source_provenance_hash="a" * 64,
        )
    with pytest.raises(ValueError, match="lowercase SHA-256"):
        map_monthly_sales_rows_to_data_view(
            execution_input=_compiled(),
            rows=(_row(),),
            data_view_id="monthly-sales-view",
            source_provenance_hash="not-a-hash",
        )
    with pytest.raises(ValueError, match="outside governed parameter bounds"):
        map_monthly_sales_rows_to_data_view(
            execution_input=_compiled(),
            rows=(_row(period_month=date(2022, 8, 1)),),
            data_view_id="monthly-sales-view",
            source_provenance_hash="a" * 64,
        )


def test_execution_input_rejects_profile_tamper_and_missing_parameter_schema() -> None:
    compiled = _compiled()
    tampered = compiled.model_dump()
    tampered["data_profile"]["content_hash"] = "f" * 64
    with pytest.raises(ValidationError):
        GovernedMonthlySalesExecutionInputV1.model_validate(tampered)

    missing_schema = compiled.model_dump()
    missing_schema["parameter_schemas"] = missing_schema["parameter_schemas"][:-1]
    with pytest.raises(ValidationError, match="schema artifacts"):
        GovernedMonthlySalesExecutionInputV1.model_validate(missing_schema)

    mixed_profile = _profile(
        profile_id="profile:other-or-sales-observation",
        content_fingerprint="c" * 64,
    )
    mixed = compiled.model_dump()
    mixed["data_profile"] = mixed_profile.model_dump()
    with pytest.raises(ValidationError, match="DataProfile does not match"):
        GovernedMonthlySalesExecutionInputV1.model_validate(mixed)


def test_compiler_rejects_metric_policy_or_month_scope_widening() -> None:
    directive = _directive().model_copy(
        update={
            "metric_refs": (
                *_directive().metric_refs,
                MetricRefV2(metric_id="fulfillment_ratio", definition_version="v1"),
            )
        }
    )
    profile = _profile()
    grant = _grant(profile)
    binding = P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2.publish(profile=profile, status="enabled")
    quality_policy = SalesLogisticsDataQualityPolicyV1.create(
        policy_id="data-quality:p0-sales",
        revision=1,
        policy_version="p0-sales.v1",
        sentinel_date_rules=(),
    )
    gate = evaluate_sales_logistics_batch(
        gate_id="data-quality-gate:p0-sales-monthly",
        orders=(),
        order_items=(),
        shipments=(),
        bridges=(),
        policy=quality_policy,
        data_profile_refs=(profile.to_ref(),),
    )
    row_policy, field_policy = _policies()
    runtime = RuntimeLineageRefV1.build(
        release_id="release:p0-sales",
        runtime_data_profile_refs=(profile.to_ref(),),
        capability_registry_version=grant.capability_registry_version,
        source_binding_versions=(binding.binding_version,),
        policy_snapshot_version="policy-snapshot:p0-sales.v1",
    )
    kwargs = {
        "execution_input_id": "widened",
        "catalog": build_p0_sales_analytics_catalog(profile=profile, grant=grant),
        "query_id": P0_SALES_MONTHLY_QUERY_ID,
        "grant": grant,
        "analysis_directive": directive,
        "data_profile": profile,
        "source_binding": binding,
        "data_quality_gate": gate,
        "row_policy": row_policy,
        "field_policy": field_policy,
        "runtime_lineage": runtime,
        "period_start": date(2022, 6, 1),
        "period_end_exclusive": date(2022, 8, 1),
    }
    with pytest.raises(ValueError, match="metrics do not match"):
        compile_governed_monthly_sales_execution(**kwargs)

    expanded_policy = field_policy.model_copy(
        update={
            "allowlisted_logical_fields": (
                *field_policy.allowlisted_logical_fields,
                "customer_phone",
            )
        }
    )
    kwargs["analysis_directive"] = _directive()
    kwargs["field_policy"] = expanded_policy
    with pytest.raises((ValidationError, ValueError)):
        compile_governed_monthly_sales_execution(**kwargs)

    kwargs["field_policy"] = field_policy
    kwargs["period_start"] = date(2022, 6, 2)
    with pytest.raises(ValueError, match="month boundaries"):
        compile_governed_monthly_sales_execution(**kwargs)


def test_registry_helpers_resolve_all_compiler_semantics() -> None:
    assert tuple(governed_metric_by_id(value).metric_id for value in P0_SALES_METRIC_IDS) == (
        P0_SALES_METRIC_IDS
    )
    assert governed_dimension_by_id("sales_month").dimension_id == "sales_month"
    assert governed_status_policy_by_id("sales_order_metric_validity").included_statuses == (
        4,
        5,
    )
    assert governed_status_policy_by_id("locked_sales_order_only").included_statuses == (7,)
