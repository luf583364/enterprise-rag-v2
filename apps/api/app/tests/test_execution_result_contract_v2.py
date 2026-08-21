from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.domain.agent_run.execution_result import (
    AggregateMetric,
    AggregateMetricsPayload,
    BudgetUsage,
    CapabilityRef,
    DependencySummary,
    ExecutionMetrics,
    ExecutionResultBatch,
    Freshness,
    NodeRef,
    PlanRef,
    PolicyProof,
    RequestRef,
    RuntimeRef,
    ScopeGrantRef,
    SourceProvenance,
    ToolResultEnvelope,
    derive_batch_status,
    describe_inline_payload,
    summarize_content,
    summarize_failures,
)
from app.domain.agent_run.execution_result_v2 import (
    P0_MONTHLY_SALES_RESULT_SCHEMA_VERSION,
    AnalyticsComputationProvenanceV1,
    AnalyticsDataViewPayloadV1,
    AnalyticsDimensionCoordinateV1,
    AnalyticsFieldPolicyProjectionV1,
    AnalyticsObservationV1,
    AnalyticsSemanticClosureV1,
    ExecutionResultBatchV2,
    ToolResultEnvelopeV2,
    adapt_execution_result_batch_v1_to_v2,
    adapt_tool_result_v1_to_v2,
    derive_batch_status_v2,
    describe_inline_payload_v2,
    summarize_content_v2,
    summarize_failures_v2,
)
from app.domain.agent_run.governed_analytics_query_spec import (
    GovernedAnalyticsQuerySpecV1,
    QueryCancellationPolicyV1,
    QueryExecutionBudgetV1,
)
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.analytics.sales_model import (
    DimensionDefinitionV2,
    LogicalFieldRefV1,
    MetricDefinitionV2,
    StatusPolicyDefinitionV1,
    TimeRoleDefinitionV1,
)
from app.domain.analytics.data_profile import (
    DataQualityObservationV1,
    DateRangeObservationV1,
    KeyUniquenessObservationV1,
    SingleSourceDataProfileV1,
)
from app.domain.analytics.data_quality import (
    GrainGateV1,
    SalesLogisticsDataQualityGateV1,
    SalesLogisticsDataQualityPolicyV1,
)
from app.domain.analytics.metric_registry import (
    LOCKED_SALES_ORDER_COUNT_V1,
    LOCKED_SALES_ORDER_ONLY_V1,
    SALES_ORDER_COUNT_V1,
    SALES_ORDER_METRIC_VALIDITY_V1,
    SALES_ORDER_PERIOD_V1,
)
from app.domain.analytics.source_binding import P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2
from app.domain.analytics.semantic_refs import (
    DimensionRefV2,
    MetricRefV2,
    StatusPolicyRefV1,
    TimeRoleRefV2,
)
from app.domain.query_routing.analysis_directive_v2 import AnalysisDirectiveV2

NOW = datetime(2026, 8, 21, 9, 0, tzinfo=UTC)
HASH = "a" * 64


def _artifact(artifact_id: str, schema: str, fill: str = "9") -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=artifact_id,
        artifact_schema_version=schema,
        revision=1,
        artifact_hash=fill * 64,
    )


def _field(field_id: str) -> LogicalFieldRefV1:
    return LogicalFieldRefV1(
        source_entity="sales_order",
        logical_field_id=field_id,
        definition_version="v1",
    )


def _profile() -> SingleSourceDataProfileV1:
    return SingleSourceDataProfileV1.create(
        profile_id="profile-sales",
        revision=1,
        profile_version="or-sales-operational.v1",
        profile_family="or-ep-operational.v1",
        source_system="or-sales-operational",
        source_role="sales",
        source_binding_version=P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2.binding_version,
        schema_fingerprint="e" * 64,
        content_fingerprint="f" * 64,
        source_observed_at=NOW,
        data_as_of=NOW,
        row_count=2,
        date_ranges=(
            DateRangeObservationV1(
                time_role_id="sales_order_period",
                range_start=NOW,
                range_end=NOW,
                non_null_row_count=2,
            ),
        ),
        key_uniqueness=(
            KeyUniquenessObservationV1(
                semantic_key_id="source_order_id",
                observed_row_count=2,
                distinct_key_count=2,
                null_key_count=0,
                duplicate_key_count=0,
                is_unique=True,
                is_non_null=True,
            ),
        ),
        data_quality=(
            DataQualityObservationV1(
                quality_metric_id="key_completeness",
                value=Decimal("1"),
                unit="ratio",
                status="pass",
            ),
        ),
        limitations=(),
    )


def _source_binding():
    return P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2.publish(profile=_profile(), status="enabled")


def _data_quality_gate(*, accepted: bool = True) -> SalesLogisticsDataQualityGateV1:
    duplicate_count = 0 if accepted else 1
    order_gate = GrainGateV1(
        entity_kind="sales_order",
        dedupe_key_id="source_order_id",
        input_row_count=2,
        unique_row_count=2 - duplicate_count,
        duplicate_row_count=duplicate_count,
        aggregation_eligible=accepted,
    )
    empty = (
        GrainGateV1(
            entity_kind="sales_order_item",
            dedupe_key_id="source_order_item_id",
            input_row_count=0,
            unique_row_count=0,
            duplicate_row_count=0,
            aggregation_eligible=True,
        ),
        GrainGateV1(
            entity_kind="logistics_shipment",
            dedupe_key_id="source_shipment_id",
            input_row_count=0,
            unique_row_count=0,
            duplicate_row_count=0,
            aggregation_eligible=True,
        ),
        GrainGateV1(
            entity_kind="bridge",
            dedupe_key_id="source_order_id+source_shipment_id",
            input_row_count=0,
            unique_row_count=0,
            duplicate_row_count=0,
            aggregation_eligible=True,
        ),
    )
    policy = SalesLogisticsDataQualityPolicyV1.create(
        policy_id="dq-policy-sales", policy_version="v1", sentinel_date_rules=()
    )
    findings = (
        ()
        if accepted
        else (
            {
                "code": "DUPLICATE_GRAIN_KEY",
                "severity": "error",
                "entity_kind": "sales_order",
                "record_ref": "dup",
                "field_name": "source_order_id",
                "limitation_code": "FACT_GRAIN_DUPLICATE",
            },
        )
    )
    return SalesLogisticsDataQualityGateV1.create(
        gate_id="dq-gate-sales",
        policy_ref=policy.to_ref(),
        data_profile_refs=(_profile().to_ref(),),
        accepted_for_aggregation=accepted,
        grain_gates=(order_gate, *empty),
        deduplicated_bridge_pairs=(),
        findings=findings,
        fact_row_count=2,
        child_relation_row_count=0,
    )


def _metric_definition() -> MetricDefinitionV2:
    return MetricDefinitionV2(
        metric_id="sales_order_count",
        definition_version="v1",
        display_name="Sales order count",
        description="Distinct valid sales orders at order-head grain.",
        source_entity="sales_order",
        fact_grain="sales_order_head",
        dedupe_key_refs=(_field("source_order_id"),),
        logical_source_field=_field("source_order_id"),
        aggregation="count_distinct",
        unit_code="count",
        unit_semantics_status="CONFIRMED",
        time_role_id="sales_order_period",
        time_role_version="v1",
        allowed_dimensions=(
            DimensionRefV2(dimension_id="sales_customer", definition_version="v1"),
        ),
        status_policy_refs=(
            StatusPolicyRefV1(
                status_policy_id="sales_order_metric_validity", definition_version="v1"
            ),
        ),
        null_policy="reject",
        availability="production_ready",
        owner_decision_ref="DA-P0-2026-08-21",
        limitation_codes=(),
    )


def _dimension_definition() -> DimensionDefinitionV2:
    return DimensionDefinitionV2(
        dimension_id="sales_customer",
        definition_version="v1",
        display_name="Sales customer",
        description="Order-head sales customer.",
        source_entity="sales_order",
        fact_grain="sales_order_head",
        logical_source_field=_field("sales_customer"),
        normalization="exact",
        semantic_role="sales_customer",
        cross_domain_resolution="exact_order_shipment_bridge_then_sales_customer",
        availability="production_ready",
        owner_decision_ref="DA-P0-2026-08-21",
        limitation_codes=(),
    )


def _time_role_definition() -> TimeRoleDefinitionV1:
    return TimeRoleDefinitionV1(
        time_role_id="sales_order_period",
        definition_version="v1",
        display_name="Sales order period",
        description="Period assigned by canonical order date.",
        source_entity="sales_order",
        logical_source_field=_field("order_date"),
        applicable_metric_refs=(
            MetricRefV2(metric_id="sales_order_count", definition_version="v1"),
        ),
        semantic_kind="sales_order_period",
        availability="production_ready",
        owner_decision_ref="DA-P0-2026-08-21",
        limitation_codes=(),
    )


def _status_policy_definition() -> StatusPolicyDefinitionV1:
    return StatusPolicyDefinitionV1(
        status_policy_id="sales_order_metric_validity",
        definition_version="v1",
        display_name="Valid sales status",
        description="Include status 4 and 5; report 7 separately.",
        source_entity="sales_order",
        included_statuses=(4, 5),
        separately_reported_statuses=(7,),
        excluded_statuses=(-1, 0, 1, 2, 3, 6),
        required_non_null_fields=(),
        owner_decision_ref="DA-P0-2026-08-21",
    )


def _refs():
    request = RequestRef(
        request_id="req-1",
        trace_id="req-1",
        agent_run_id="run-1",
        actor_id="user-1",
        workspace="business",
        query_envelope_hash=HASH,
        context_packet_id="packet-1",
        context_packet_revision=1,
    )
    plan = PlanRef(
        route_plan_id="route-1",
        route_plan_revision=1,
        route_plan_hash="b" * 64,
        execution_plan_id="exec-1",
        execution_plan_revision=1,
        execution_plan_hash="c" * 64,
    )
    grant = ScopeGrantRef(
        grant_id="grant-1",
        grant_version="authorized-scope-grant.v1",
        grant_hash="d" * 64,
        scope_outcome="full",
        issued_at=NOW,
        expires_at=NOW + timedelta(minutes=5),
    )
    runtime = RuntimeLineageRefV1.build(
        release_id="rel-1",
        runtime_data_profile_refs=(_profile().to_ref(),),
        capability_registry_version="cap-v1",
        source_binding_versions=(_source_binding().binding_version,),
        policy_snapshot_version="policy-v1",
    )
    return request, plan, grant, runtime


def _provenance() -> SourceProvenance:
    return SourceProvenance(
        source_kind="governed_database",
        source_id="sales-source",
        source_version="or-order.v1",
        release_id="rel-1",
        connector_id="oracle-readonly",
        connector_version="v1",
        data_profile_id="profile-sales",
        data_profile_version="or-sales-operational.v1",
        retrieved_at=NOW,
    )


def _raw_observation(**updates: object) -> AnalyticsObservationV1:
    spec = _query_spec()
    values: dict[str, object] = {
        "observation_id": "obs-total",
        "observation_kind": "source_fact",
        "metric_id": "sales_order_count",
        "metric_definition_version": "v1",
        "value_decimal": Decimal("2"),
        "null_state": "present",
        "unit_code": "count",
        "unit_semantics_status": "confirmed",
        "fact_grain": "sales_order_head",
        "dedupe_key_refs": (_field("source_order_id"),),
        "source_logical_field_ref": _field("source_order_id"),
        "dimension_coordinates": (
            AnalyticsDimensionCoordinateV1(
                dimension_id="sales_customer",
                dimension_definition_version="v1",
                coordinate_value="customer-a",
            ),
        ),
        "time_role_id": "sales_order_period",
        "time_role_definition_version": "v1",
        "period_start": date(2022, 6, 1),
        "period_end": date(2022, 6, 30),
        "timezone": "Asia/Shanghai",
        "filter_policy_refs": (
            StatusPolicyRefV1(
                status_policy_id="sales_order_metric_validity",
                definition_version="v1",
            ),
        ),
        "source_query_ref": spec.to_ref(),
        "source_provenance_refs": (_provenance().provenance_hash,),
        "limitation_codes": (),
    }
    values.update(updates)
    return AnalyticsObservationV1.model_validate(values)


def _directive() -> AnalysisDirectiveV2:
    return AnalysisDirectiveV2(
        directive_id="directive-sales-count",
        analysis_kind="descriptive_analysis",
        resolved_query="count valid sales orders by customer",
        goal_refs=("business.descriptive_analysis",),
        subject_refs=("sales-order",),
        metric_refs=(MetricRefV2(metric_id="sales_order_count", definition_version="v1"),),
        dimension_refs=(DimensionRefV2(dimension_id="sales_customer", definition_version="v1"),),
        time_scope="2022-06-01/2022-06-30",
        time_role_ref=TimeRoleRefV2(time_role_id="sales_order_period", definition_version="v1"),
        filter_policy_refs=(
            StatusPolicyRefV1(
                status_policy_id="sales_order_metric_validity",
                definition_version="v1",
            ),
        ),
        semantic_registry_version="sales-logistics-semantics.v1",
    )


def _query_spec() -> GovernedAnalyticsQuerySpecV1:
    _, _, grant, _ = _refs()
    directive = _directive()
    return GovernedAnalyticsQuerySpecV1.create(
        analysis_directive=directive,
        metric_definitions=(_metric_definition(),),
        dimension_definitions=(_dimension_definition(),),
        time_role_definition=_time_role_definition(),
        status_policy_definitions=(_status_policy_definition(),),
        source_bindings=(_source_binding(),),
        data_quality_gate=_data_quality_gate(),
        spec_id="query-spec-sales-count",
        revision=1,
        query_id="sales_order_count_by_customer",
        query_version="v1",
        capability_id="business.descriptive_analysis",
        metric_refs=directive.metric_refs,
        dimension_refs=directive.dimension_refs,
        time_role_ref=directive.time_role_ref,
        filter_policy_refs=directive.filter_policy_refs,
        data_profile_refs=_refs()[3].runtime_data_profile_refs,
        scope_grant_ref=grant,
        row_policy_refs=(_artifact("row-policy-sales", "row-policy.v1", "7"),),
        field_policy_refs=(_artifact("field-policy-sales", "field-policy.v1", "8"),),
        expected_fact_grain="sales_order_head",
        dedupe_key_refs=(_field("source_order_id"),),
        result_schema_ref=_artifact("analytics-data-view", "analytics-data-view.v1"),
        parameter_bindings_ref=_artifact(
            "parameter-bindings-sales-count", "governed-parameter-bindings.v1"
        ),
        budget=QueryExecutionBudgetV1(timeout_ms=5_000, row_limit=1_000, byte_budget=1_000_000),
        cancellation_policy=QueryCancellationPolicyV1(),
    )


def _semantic_closure() -> AnalyticsSemanticClosureV1:
    spec = _query_spec()
    return AnalyticsSemanticClosureV1(
        query_spec=spec,
        metric_definitions=(_metric_definition(),),
        dimension_definitions=(_dimension_definition(),),
        time_role_definition=_time_role_definition(),
        status_policy_definitions=(_status_policy_definition(),),
        field_policy_projection=AnalyticsFieldPolicyProjectionV1(
            query_spec_ref=spec.to_ref(),
            field_policy_refs=spec.field_policy_refs,
            allowed_dimension_refs=spec.dimension_refs,
            allowed_logical_field_refs=(
                _field("source_order_id"),
                _field("sales_customer"),
                _field("order_date"),
            ),
        ),
        data_profile_refs=spec.data_profile_refs,
        source_bindings=(_source_binding(),),
        data_quality_gate=_data_quality_gate(),
        parameter_bindings_ref=spec.parameter_bindings_ref,
    )


def _mixed_status_semantic_closure() -> AnalyticsSemanticClosureV1:
    request, plan, grant, runtime = _refs()
    del request, plan
    directive = AnalysisDirectiveV2(
        directive_id="directive-mixed-sales-status",
        analysis_kind="descriptive_analysis",
        resolved_query="default and locked sales order counts by customer",
        goal_refs=("business.descriptive_analysis",),
        subject_refs=("sales_order",),
        metric_refs=(
            MetricRefV2(metric_id="sales_order_count", definition_version="v1"),
            MetricRefV2(metric_id="locked_sales_order_count", definition_version="v1"),
        ),
        dimension_refs=(DimensionRefV2(dimension_id="sales_customer", definition_version="v1"),),
        time_role_ref=TimeRoleRefV2(
            time_role_id="sales_order_period",
            definition_version="v1",
        ),
        filter_policy_refs=(
            StatusPolicyRefV1(
                status_policy_id="sales_order_metric_validity",
                definition_version="v1",
            ),
            StatusPolicyRefV1(
                status_policy_id="locked_sales_order_only",
                definition_version="v1",
            ),
        ),
        semantic_registry_version="sales-logistics-semantics.v1",
    )
    spec = GovernedAnalyticsQuerySpecV1.create(
        analysis_directive=directive,
        metric_definitions=(SALES_ORDER_COUNT_V1, LOCKED_SALES_ORDER_COUNT_V1),
        dimension_definitions=(_dimension_definition(),),
        time_role_definition=SALES_ORDER_PERIOD_V1,
        status_policy_definitions=(
            SALES_ORDER_METRIC_VALIDITY_V1,
            LOCKED_SALES_ORDER_ONLY_V1,
        ),
        source_bindings=(_source_binding(),),
        data_quality_gate=_data_quality_gate(),
        spec_id="query-spec-mixed-sales-status",
        revision=1,
        query_id="sales_order_count_by_customer",
        query_version="v1",
        capability_id="business.descriptive_analysis",
        metric_refs=directive.metric_refs,
        dimension_refs=directive.dimension_refs,
        time_role_ref=directive.time_role_ref,
        filter_policy_refs=directive.filter_policy_refs,
        data_profile_refs=runtime.runtime_data_profile_refs,
        scope_grant_ref=grant,
        row_policy_refs=(_artifact("row-policy-sales", "row-policy.v1", "7"),),
        field_policy_refs=(_artifact("field-policy-sales", "field-policy.v1", "8"),),
        expected_fact_grain="sales_order_head",
        dedupe_key_refs=(_field("source_order_id"),),
        result_schema_ref=_artifact("analytics-data-view", "analytics-data-view.v1"),
        parameter_bindings_ref=_artifact(
            "parameter-bindings-mixed-sales", "governed-parameter-bindings.v1"
        ),
        budget=QueryExecutionBudgetV1(
            timeout_ms=5_000,
            row_limit=1_000,
            byte_budget=1_000_000,
        ),
        cancellation_policy=QueryCancellationPolicyV1(),
    )
    projection = AnalyticsFieldPolicyProjectionV1(
        query_spec_ref=spec.to_ref(),
        field_policy_refs=spec.field_policy_refs,
        allowed_dimension_refs=spec.dimension_refs,
        allowed_logical_field_refs=(
            _field("source_order_id"),
            _field("sales_customer"),
            _field("order_date"),
        ),
    )
    return AnalyticsSemanticClosureV1(
        query_spec=spec,
        metric_definitions=(SALES_ORDER_COUNT_V1, LOCKED_SALES_ORDER_COUNT_V1),
        dimension_definitions=(_dimension_definition(),),
        time_role_definition=SALES_ORDER_PERIOD_V1,
        status_policy_definitions=(
            SALES_ORDER_METRIC_VALIDITY_V1,
            LOCKED_SALES_ORDER_ONLY_V1,
        ),
        field_policy_projection=projection,
        data_profile_refs=spec.data_profile_refs,
        source_bindings=(_source_binding(),),
        data_quality_gate=_data_quality_gate(),
        parameter_bindings_ref=spec.parameter_bindings_ref,
    )


def test_analytics_payload_supports_metric_specific_subsets_of_query_status_policies() -> None:
    closure = _mixed_status_semantic_closure()
    spec = closure.query_spec
    default_observation = _raw_observation(
        observation_id="obs-default-count",
        source_query_ref=spec.to_ref(),
        filter_policy_refs=(
            StatusPolicyRefV1(
                status_policy_id="sales_order_metric_validity",
                definition_version="v1",
            ),
        ),
    )
    locked_observation = _raw_observation(
        observation_id="obs-locked-count",
        metric_id="locked_sales_order_count",
        source_query_ref=spec.to_ref(),
        filter_policy_refs=(
            StatusPolicyRefV1(
                status_policy_id="locked_sales_order_only",
                definition_version="v1",
            ),
        ),
    )

    payload = AnalyticsDataViewPayloadV1.create(
        resolved_query_specs=(spec,),
        semantic_closures=(closure,),
        data_view_id="mixed-status-sales-view",
        observations=(default_observation, locked_observation),
        row_count=1,
    )
    assert len(payload.observations) == 2


def test_analytics_payload_rejects_empty_dangling_or_cross_metric_status_policy() -> None:
    closure = _mixed_status_semantic_closure()
    spec = closure.query_spec
    with pytest.raises(ValidationError):
        _raw_observation(filter_policy_refs=())

    dangling = _raw_observation(
        source_query_ref=spec.to_ref(),
        filter_policy_refs=(
            StatusPolicyRefV1(status_policy_id="unknown_status", definition_version="v1"),
        ),
    )
    with pytest.raises(ValidationError, match="filter/status policy"):
        AnalyticsDataViewPayloadV1.create(
            resolved_query_specs=(spec,),
            semantic_closures=(closure,),
            data_view_id="dangling-status-view",
            observations=(dangling,),
            row_count=1,
        )

    cross_metric = _raw_observation(
        metric_id="locked_sales_order_count",
        source_query_ref=spec.to_ref(),
        filter_policy_refs=(
            StatusPolicyRefV1(
                status_policy_id="sales_order_metric_validity",
                definition_version="v1",
            ),
        ),
    )
    with pytest.raises(ValidationError, match="filter/status policy"):
        AnalyticsDataViewPayloadV1.create(
            resolved_query_specs=(spec,),
            semantic_closures=(closure,),
            data_view_id="cross-status-view",
            observations=(cross_metric,),
            row_count=1,
        )


def test_analytics_payload_requires_selected_dimensions_not_every_allowed_dimension() -> None:
    closure = _mixed_status_semantic_closure()
    spec = closure.query_spec
    selected = _raw_observation(source_query_ref=spec.to_ref())
    payload = AnalyticsDataViewPayloadV1.create(
        resolved_query_specs=(spec,),
        semantic_closures=(closure,),
        data_view_id="selected-dimension-view",
        observations=(selected,),
        row_count=1,
    )
    assert payload.observations[0].dimension_coordinates[0].dimension_id == "sales_customer"

    unknown = _raw_observation(
        source_query_ref=spec.to_ref(),
        dimension_coordinates=(
            AnalyticsDimensionCoordinateV1(
                dimension_id="logistics_customer",
                dimension_definition_version="v1",
                coordinate_value="customer-a",
            ),
        ),
    )
    with pytest.raises(ValidationError, match="dimension/version projection"):
        AnalyticsDataViewPayloadV1.create(
            resolved_query_specs=(spec,),
            semantic_closures=(closure,),
            data_view_id="unknown-dimension-view",
            observations=(unknown,),
            row_count=1,
        )


def _analytics_payload() -> AnalyticsDataViewPayloadV1:
    spec = _query_spec()
    return AnalyticsDataViewPayloadV1.create(
        resolved_query_specs=(spec,),
        semantic_closures=(_semantic_closure(),),
        data_view_id="sales-month-view",
        observations=(_raw_observation(),),
        row_count=2,
    )


def _revised_query_spec(**updates: object) -> GovernedAnalyticsQuerySpecV1:
    base = _query_spec()
    values = base.model_dump(exclude={"schema_version", "content_hash", "analysis_directive_ref"})
    values.update(updates)
    return GovernedAnalyticsQuerySpecV1.create(
        analysis_directive=_directive(),
        metric_definitions=(_metric_definition(),),
        dimension_definitions=(_dimension_definition(),),
        time_role_definition=_time_role_definition(),
        status_policy_definitions=(_status_policy_definition(),),
        source_bindings=(_source_binding(),),
        data_quality_gate=_data_quality_gate(),
        **values,
    )


def _payload_for_spec(spec: GovernedAnalyticsQuerySpecV1) -> AnalyticsDataViewPayloadV1:
    projection = _semantic_closure().field_policy_projection.model_copy(
        update={"query_spec_ref": spec.to_ref()}
    )
    closure = AnalyticsSemanticClosureV1.model_validate(
        {
            **_semantic_closure().model_dump(),
            "query_spec": spec,
            "field_policy_projection": projection,
            "data_profile_refs": spec.data_profile_refs,
            "source_bindings": (_source_binding(),),
            "data_quality_gate": _data_quality_gate(),
            "parameter_bindings_ref": spec.parameter_bindings_ref,
        }
    )
    observation = _raw_observation(
        source_query_ref=spec.to_ref(),
    )
    return AnalyticsDataViewPayloadV1.create(
        resolved_query_specs=(spec,),
        semantic_closures=(closure,),
        data_view_id="sales-count-rebound",
        observations=(observation,),
        row_count=2,
    )


def _result(payload: AnalyticsDataViewPayloadV1 | None = None, **updates: object):
    request, plan, grant, runtime = _refs()
    payload = payload or _analytics_payload()
    values: dict[str, object] = {
        "tool_call_id": "call-1",
        "idempotency_key": "batch-key:node-1:attempt-1",
        "request_ref": request,
        "plan_ref": plan,
        "scope_grant_ref": grant,
        "runtime_lineage_ref": runtime,
        "node_ref": NodeRef(node_id="node-1", attempt=1, execution_round=1, superstep=0),
        "capability_ref": CapabilityRef(
            capability_id="business.descriptive_analysis",
            capability_version="v1",
            adapter_id="governed-analytics",
            adapter_version="v1",
        ),
        "status": "ok",
        "policy_proof": PolicyProof(
            grant_id=grant.grant_id,
            grant_version=grant.grant_version,
            grant_hash=grant.grant_hash,
            authorized_capability_id="business.descriptive_analysis",
            authorized_source_ids=("sales-source",),
            authorized_entity_refs=("sales-order",),
            decision="allowed",
            row_policy_refs=("row-policy-sales",),
            field_policy_refs=("field-policy-sales",),
            output_classification="confidential",
            policy_snapshot_version="policy-v1",
        ),
        "provenance": (_provenance(),),
        "entity_refs": ("sales-order",),
        "temporal_scope": {
            "period_start": date(2022, 6, 1),
            "period_end": date(2022, 6, 30),
            "timezone": "Asia/Shanghai",
        },
        "freshness": Freshness(status="known", data_as_of=NOW),
        "payload_descriptor": describe_inline_payload_v2(payload),
        "payload": payload,
        "execution_metrics": ExecutionMetrics(
            started_at=NOW,
            completed_at=NOW + timedelta(milliseconds=8),
            duration_ms=8,
        ),
    }
    values.update(updates)
    return ToolResultEnvelopeV2.model_validate(values)


def _batch(result: ToolResultEnvelopeV2) -> ExecutionResultBatchV2:
    request, plan, grant, runtime = _refs()
    results = (result,)
    return ExecutionResultBatchV2(
        batch_id="batch-v2",
        idempotency_key="batch-key",
        request_ref=request,
        plan_ref=plan,
        scope_grant_ref=grant,
        runtime_lineage_ref=runtime,
        execution_round=1,
        superstep=0,
        status=derive_batch_status_v2(results),
        results=results,
        dependency_summary=DependencySummary(
            total_nodes=1,
            terminal_nodes=1,
            dependency_blocked_nodes=0,
            max_parallel_nodes=1,
        ),
        budget_usage=BudgetUsage(
            max_calls=2,
            used_calls=1,
            max_elapsed_ms=1_000,
            elapsed_ms=8,
        ),
        failure_summary=summarize_failures_v2(results),
        content_summary=summarize_content_v2(results),
        started_at=NOW,
        completed_at=NOW + timedelta(milliseconds=8),
    )


def test_v2_analytics_envelope_and_batch_round_trip_with_stable_hashes() -> None:
    result = _result()
    batch = _batch(result)

    restored = ExecutionResultBatchV2.model_validate(batch.model_dump(mode="json"))
    assert restored == batch
    assert restored.batch_hash == batch.batch_hash
    assert restored.results[0].envelope_hash == result.envelope_hash
    assert restored.results[0].payload.payload_kind == "analytics_data_view.v1"
    assert restored.results[0].payload.observations[0].value_decimal == Decimal("2")


def test_analytics_envelope_accepts_exact_p0_schema_and_multi_month_containment() -> None:
    spec = _revised_query_spec(
        result_schema_ref=_artifact(
            "analytics-data-view-p0-monthly",
            P0_MONTHLY_SALES_RESULT_SCHEMA_VERSION,
        )
    )
    base_payload = _payload_for_spec(spec)
    june = base_payload.observations[0].model_copy(update={"observation_id": "obs-june"})
    july = base_payload.observations[0].model_copy(
        update={
            "observation_id": "obs-july",
            "period_start": date(2022, 7, 1),
            "period_end": date(2022, 7, 31),
        }
    )
    payload = AnalyticsDataViewPayloadV1.create(
        resolved_query_specs=(spec,),
        semantic_closures=base_payload.semantic_closures,
        data_view_id="multi-month-sales",
        observations=(june, july),
        row_count=2,
    )

    result = _result(
        payload,
        temporal_scope={
            "period_start": date(2022, 6, 1),
            "period_end": date(2022, 7, 31),
            "timezone": "Asia/Shanghai",
        },
    )
    assert len(result.payload.observations) == 2


@pytest.mark.parametrize(
    "temporal_scope",
    (
        {
            "period_start": date(2022, 6, 2),
            "period_end": date(2022, 6, 30),
            "timezone": "Asia/Shanghai",
        },
        {
            "period_start": date(2022, 6, 1),
            "period_end": date(2022, 6, 29),
            "timezone": "Asia/Shanghai",
        },
        {
            "period_start": date(2022, 6, 1),
            "period_end": date(2022, 6, 30),
            "timezone": "UTC",
        },
    ),
)
def test_analytics_envelope_rejects_observation_outside_query_temporal_scope(
    temporal_scope: dict[str, object],
) -> None:
    with pytest.raises(ValidationError, match="temporal scope mismatch"):
        _result(temporal_scope=temporal_scope)


def test_analytics_envelope_rejects_partial_scope_and_unpublished_schema() -> None:
    with pytest.raises(ValidationError, match="complete temporal scope"):
        _result(
            temporal_scope={
                "period_start": date(2022, 6, 1),
                "timezone": "Asia/Shanghai",
            }
        )

    spec = _revised_query_spec(
        result_schema_ref=_artifact(
            "analytics-data-view-unpublished",
            "analytics-data-view.unpublished.v9",
        )
    )
    with pytest.raises(ValidationError, match="result schema mismatch"):
        _result(_payload_for_spec(spec))


def test_analytics_values_coordinates_and_computation_reject_float_or_open_refs() -> None:
    with pytest.raises(ValidationError, match="Decimal, not float"):
        _raw_observation(value_decimal=1.25)
    with pytest.raises(ValidationError, match="must not use float"):
        AnalyticsDimensionCoordinateV1(
            dimension_id="month",
            dimension_definition_version="month.v1",
            coordinate_value=1.25,
        )
    with pytest.raises(ValidationError, match="require computation provenance"):
        _raw_observation(observation_kind="calculated")

    calculated = _raw_observation(
        observation_id="obs-calculated",
        observation_kind="calculated",
        computation_provenance=AnalyticsComputationProvenanceV1(
            formula_ref=MetricRefV2(metric_id="sales_order_count", definition_version="v1"),
            input_observation_refs=("missing-input",),
            method_id="decimal_multiply",
            method_version="v1",
        ),
    )
    with pytest.raises(ValidationError, match="formula provenance"):
        AnalyticsDataViewPayloadV1(
            data_view_id="calculated-view",
            observations=(calculated,),
            source_query_refs=(_query_spec().to_ref(),),
            semantic_closures=(_semantic_closure(),),
            row_count=1,
        )


def test_envelope_rejects_unresolved_provenance_and_temporal_mismatch() -> None:
    bad_ref = _raw_observation(source_provenance_refs=("0" * 64,))
    bad_payload = AnalyticsDataViewPayloadV1(
        data_view_id="bad-source-view",
        observations=(bad_ref,),
        source_query_refs=(_query_spec().to_ref(),),
        semantic_closures=(_semantic_closure(),),
        row_count=1,
    )
    with pytest.raises(ValidationError, match="provenance does not resolve"):
        _result(bad_payload)

    with pytest.raises(ValidationError, match="temporal scope mismatch"):
        _result(
            temporal_scope={
                "period_start": date(2022, 6, 1),
                "period_end": date(2022, 6, 29),
                "timezone": "Asia/Shanghai",
            }
        )


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"metric_definition_version": "v2"}, "metric/version"),
        (
            {
                "dimension_coordinates": (
                    AnalyticsDimensionCoordinateV1(
                        dimension_id="sales_customer",
                        dimension_definition_version="v2",
                        coordinate_value="customer-a",
                    ),
                )
            },
            "dimension/version",
        ),
        ({"time_role_definition_version": "v2"}, "time role/version"),
        (
            {
                "filter_policy_refs": (
                    StatusPolicyRefV1(
                        status_policy_id="sales_order_metric_validity",
                        definition_version="v2",
                    ),
                )
            },
            "filter/status policy versions",
        ),
        ({"fact_grain": "sales_order_item"}, "fact grain"),
        ({"dedupe_key_refs": (_field("sales_customer"),)}, "dedupe keys"),
    ],
)
def test_observation_semantics_must_exactly_match_resolved_query_spec(
    updates: dict[str, object],
    message: str,
) -> None:
    with pytest.raises(ValidationError, match=message):
        AnalyticsDataViewPayloadV1.create(
            resolved_query_specs=(_query_spec(),),
            semantic_closures=(_semantic_closure(),),
            data_view_id="semantic-drift",
            observations=(_raw_observation(**updates),),
            row_count=1,
        )


def test_query_refs_and_governance_refs_are_typed_and_exact() -> None:
    wrong_schema = (
        _query_spec().to_ref().model_copy(update={"artifact_schema_version": "free-query.v1"})
    )
    with pytest.raises(ValidationError, match="governed query spec ref"):
        _raw_observation(source_query_ref=wrong_schema)

    closure = _semantic_closure()
    with pytest.raises(ValidationError, match="parameter bindings"):
        AnalyticsSemanticClosureV1.model_validate(
            {
                **closure.model_dump(),
                "parameter_bindings_ref": _artifact(
                    "other-parameters", "governed-parameter-bindings.v1"
                ),
            }
        )

    other_profile = _artifact("profile-other", "single-source-data-profile.v1")
    with pytest.raises(ValueError, match="SourceBinding DataProfile refs mismatch"):
        _revised_query_spec(data_profile_refs=(other_profile,))


@pytest.mark.parametrize(
    "unsafe_alias",
    (
        "phone",
        "address",
        "driver",
        "vehicle",
        "TOTALAMOUNT",
        "OR_ORDER.TOTALAMOUNT",
    ),
)
def test_dimension_projection_rejects_pii_relations_and_physical_aliases(
    unsafe_alias: str,
) -> None:
    with pytest.raises(ValidationError):
        AnalyticsDimensionCoordinateV1(
            dimension_id=unsafe_alias,
            dimension_definition_version="v1",
            coordinate_value="redacted",
        )


def test_batch_rejects_mixed_request_plan_runtime_or_scope() -> None:
    result = _result()
    batch = _batch(result)
    other_runtime = RuntimeLineageRefV1.build(
        release_id="rel-other",
        runtime_data_profile_refs=batch.runtime_lineage_ref.runtime_data_profile_refs,
        capability_registry_version="cap-v1",
        source_binding_versions=(_source_binding().binding_version,),
        policy_snapshot_version="policy-v1",
    )

    with pytest.raises(ValidationError, match="runtime lineage must match"):
        ExecutionResultBatchV2.model_validate(
            {**batch.model_dump(), "runtime_lineage_ref": other_runtime}
        )
    with pytest.raises(ValidationError):
        ExecutionResultBatchV2.model_validate(
            {
                **batch.model_dump(),
                "results": [result.model_dump() | {"schema_version": "tool-result.v1"}],
            }
        )


def _v1_result() -> ToolResultEnvelope:
    request, plan, grant, _ = _refs()
    runtime = RuntimeRef(
        release_id="rel-1",
        runtime_data_profile_id="profile-sales",
        runtime_data_profile_version="or-sales-operational.v1",
        capability_registry_version="cap-v1",
        source_binding_version=_source_binding().binding_version,
        policy_snapshot_version="policy-v1",
    )
    payload = AggregateMetricsPayload(
        metrics=(AggregateMetric(metric_id="legacy_total", value="100.00"),),
        source_query_refs=("legacy-query",),
        row_count=1,
    )
    return ToolResultEnvelope(
        tool_call_id="legacy-call",
        idempotency_key="legacy:node-1",
        request_ref=request,
        plan_ref=plan,
        scope_grant_ref=grant,
        runtime_ref=runtime,
        node_ref=NodeRef(node_id="node-1", attempt=1, execution_round=1, superstep=0),
        capability_ref=CapabilityRef(
            capability_id="legacy.analytics",
            capability_version="v1",
            adapter_id="legacy-adapter",
            adapter_version="v1",
        ),
        status="ok",
        policy_proof=PolicyProof(
            grant_id=grant.grant_id,
            grant_version=grant.grant_version,
            grant_hash=grant.grant_hash,
            authorized_capability_id="legacy.analytics",
            authorized_source_ids=("sales-source",),
            decision="allowed",
            output_classification="confidential",
            policy_snapshot_version="policy-v1",
        ),
        provenance=(_provenance(),),
        freshness=Freshness(status="known", data_as_of=NOW),
        payload_descriptor=describe_inline_payload(payload, item_count=1),
        payload=payload,
        execution_metrics=ExecutionMetrics(
            started_at=NOW,
            completed_at=NOW + timedelta(milliseconds=8),
            duration_ms=8,
        ),
    )


def test_v1_adapter_preserves_legacy_payload_kind_and_reseals_v2_hashes() -> None:
    source = _v1_result()
    runtime = _refs()[3]
    projected = adapt_tool_result_v1_to_v2(source, runtime_lineage_ref=runtime)

    assert projected.schema_version == "tool-result.v2"
    assert projected.payload.payload_kind == "aggregate_metrics.v1"
    assert not isinstance(projected.payload, AnalyticsDataViewPayloadV1)
    assert projected.envelope_hash != source.envelope_hash
    assert projected.payload_hash == source.payload_hash


def test_v1_batch_adapter_is_pure_and_requires_matching_runtime_closure() -> None:
    result = _v1_result()
    request, plan, grant, _ = _refs()
    results = (result,)
    source = ExecutionResultBatch(
        batch_id="legacy-batch",
        idempotency_key="legacy-batch-key",
        request_ref=request,
        plan_ref=plan,
        scope_grant_ref=grant,
        runtime_ref=result.runtime_ref,
        execution_round=1,
        superstep=0,
        status=derive_batch_status(results),
        results=results,
        dependency_summary=DependencySummary(
            total_nodes=1,
            terminal_nodes=1,
            dependency_blocked_nodes=0,
            max_parallel_nodes=1,
        ),
        budget_usage=BudgetUsage(
            max_calls=1,
            used_calls=1,
            max_elapsed_ms=1_000,
            elapsed_ms=8,
        ),
        failure_summary=summarize_failures(results),
        content_summary=summarize_content(results),
        started_at=NOW,
        completed_at=NOW + timedelta(milliseconds=8),
    )
    projected = adapt_execution_result_batch_v1_to_v2(
        source,
        runtime_lineage_ref=_refs()[3],
    )

    assert projected.schema_version == "execution-result-batch.v2"
    assert projected.batch_hash != source.batch_hash
    assert projected.results[0].payload.payload_kind == "aggregate_metrics.v1"

    mismatch = RuntimeLineageRefV1.build(
        release_id="rel-1",
        runtime_data_profile_refs=_refs()[3].runtime_data_profile_refs,
        capability_registry_version="cap-v1",
        source_binding_versions=("another-binding",),
        policy_snapshot_version="policy-v1",
    )
    with pytest.raises(ValueError, match="source binding"):
        adapt_tool_result_v1_to_v2(result, runtime_lineage_ref=mismatch)
