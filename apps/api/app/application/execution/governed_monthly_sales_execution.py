"""Pure compiler and result mapper for the governed P0 monthly sales slice.

This module performs no I/O.  It resolves already-authorized artifacts into an
Execution-owned QuerySpec and maps already-returned logical aggregate rows into
the existing AnalyticsDataView payload contract.
"""

from __future__ import annotations

from calendar import monthrange
from collections.abc import Iterable, Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.execution_result_v2 import (
    AnalyticsDataViewPayloadV1,
    AnalyticsDimensionCoordinateV1,
    AnalyticsFieldPolicyProjectionV1,
    AnalyticsObservationV1,
    AnalyticsSemanticClosureV1,
    P0_MONTHLY_SALES_RESULT_SCHEMA_VERSION,
)
from app.domain.agent_run.artifact_schema_versions import (
    GOVERNED_MONTHLY_SALES_EXECUTION_INPUT_V1_SCHEMA_VERSION,
)
from app.domain.agent_run.governed_analytics_policy import (
    P0_SALES_DIMENSION_IDS,
    P0_SALES_METRIC_IDS,
    P0_SALES_SOURCE_IDS,
    FieldPolicyArtifactV1,
    ResolvedGovernedAnalyticsPoliciesV1,
    RowPolicyArtifactV1,
    resolve_governed_analytics_policies,
)
from app.domain.agent_run.governed_analytics_query_spec import (
    GovernedAnalyticsQuerySpecV1,
    QueryCancellationPolicyV1,
)
from app.domain.agent_run.governed_parameter_bindings import (
    GovernedDateParameterV1,
    GovernedParameterBindingsV1,
    GovernedParameterSchemaArtifactV1,
)
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.analytics.data_profile import SingleSourceDataProfileV1
from app.domain.analytics.data_quality import SalesLogisticsDataQualityGateV1
from app.domain.analytics.dimension_registry import governed_dimension_by_id
from app.domain.analytics.metric_registry import (
    SALES_ORDER_PERIOD_V1,
    governed_metric_by_id,
    governed_status_policy_by_id,
    validate_metric_dimensions_v2,
)
from app.domain.analytics.sales_model import LogicalFieldRefV1
from app.domain.analytics.semantic_refs import (
    DimensionRefV2,
    MetricRefV2,
    StatusPolicyRefV1,
    TimeRoleRefV2,
)
from app.domain.analytics.source_binding import SourceBindingV2
from app.domain.db.catalog import (
    P0_SALES_MONTHLY_QUERY_ID,
    P0_SALES_MONTHLY_QUERY_VERSION,
    QueryCatalog,
)
from app.domain.query_routing.analysis_directive_v2 import AnalysisDirectiveV2
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant

P0_MONTHLY_SALES_TIMEZONE = "Asia/Shanghai"
PARTIAL_PERIOD_DATA_AS_OF = "PARTIAL_PERIOD_DATA_AS_OF"


class GovernedMonthlySalesAggregateRowV1(ContractModel):
    """One aggregate row using only the catalog's approved logical result aliases."""

    period_month: date
    sales_order_count: Decimal | None
    sales_amount_total: Decimal | None
    sales_actual_payable_total: Decimal | None
    locked_sales_order_count: Decimal | None
    locked_sales_amount_total: Decimal | None
    locked_sales_actual_payable_total: Decimal | None

    @field_validator("period_month", mode="before")
    @classmethod
    def _month_is_a_calendar_date(cls, value: object) -> object:
        if isinstance(value, datetime) or not isinstance(value, date):
            raise ValueError("period_month must be a calendar date")
        return value

    @field_validator("period_month")
    @classmethod
    def _month_starts_on_first_day(cls, value: date) -> date:
        if value.day != 1:
            raise ValueError("period_month must be the first day of a month")
        return value

    @field_validator(
        "sales_order_count",
        "sales_amount_total",
        "sales_actual_payable_total",
        "locked_sales_order_count",
        "locked_sales_amount_total",
        "locked_sales_actual_payable_total",
        mode="before",
    )
    @classmethod
    def _values_are_decimal_only(cls, value: object) -> object:
        if value is not None and not isinstance(value, Decimal):
            raise ValueError("monthly sales values must be Decimal or NULL")
        return value

    @field_validator(
        "sales_order_count",
        "sales_amount_total",
        "sales_actual_payable_total",
        "locked_sales_order_count",
        "locked_sales_amount_total",
        "locked_sales_actual_payable_total",
    )
    @classmethod
    def _values_are_finite(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and not value.is_finite():
            raise ValueError("monthly sales values must be finite")
        return value

    @field_validator("sales_order_count", "locked_sales_order_count")
    @classmethod
    def _counts_are_non_negative_integers(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and (value < 0 or value != value.to_integral_value()):
            raise ValueError("monthly sales counts must be non-negative whole Decimals")
        return value


class _GovernedMonthlySalesExecutionInputPayloadV1(ContractModel):
    """Closed runtime-independent input for a future Execution capability."""

    execution_input_id: ContractId
    revision: int = Field(default=1, ge=1)
    scope_grant: AuthorizedScopeGrant
    analysis_directive: AnalysisDirectiveV2
    query_spec: GovernedAnalyticsQuerySpecV1
    parameter_schemas: tuple[GovernedParameterSchemaArtifactV1, ...] = Field(min_length=1)
    parameter_bindings: GovernedParameterBindingsV1
    data_profile: SingleSourceDataProfileV1
    source_binding: SourceBindingV2
    data_quality_gate: SalesLogisticsDataQualityGateV1
    row_policy: RowPolicyArtifactV1
    field_policy: FieldPolicyArtifactV1
    resolved_policies: ResolvedGovernedAnalyticsPoliciesV1
    field_policy_projection: AnalyticsFieldPolicyProjectionV1
    semantic_closure: AnalyticsSemanticClosureV1
    runtime_lineage: RuntimeLineageRefV1
    timezone: Literal[P0_MONTHLY_SALES_TIMEZONE] = P0_MONTHLY_SALES_TIMEZONE

    @model_validator(mode="after")
    def _artifact_closure_is_exact(self) -> "_GovernedMonthlySalesExecutionInputPayloadV1":
        spec = GovernedAnalyticsQuerySpecV1.model_validate(self.query_spec.model_dump())
        grant = AuthorizedScopeGrant.model_validate(self.scope_grant.model_dump())
        directive = AnalysisDirectiveV2.model_validate(self.analysis_directive.model_dump())
        spec.require_analysis_directive(directive)
        profile = SingleSourceDataProfileV1.model_validate(self.data_profile.model_dump())
        binding = SourceBindingV2.model_validate(self.source_binding.model_dump())
        gate = SalesLogisticsDataQualityGateV1.model_validate(self.data_quality_gate.model_dump())
        row_policy = RowPolicyArtifactV1.model_validate(self.row_policy.model_dump())
        field_policy = FieldPolicyArtifactV1.model_validate(self.field_policy.model_dump())

        if (
            spec.query_id != P0_SALES_MONTHLY_QUERY_ID
            or spec.query_version != P0_SALES_MONTHLY_QUERY_VERSION
            or tuple(item.metric_id for item in spec.metric_refs) != P0_SALES_METRIC_IDS
            or tuple(item.dimension_id for item in spec.dimension_refs) != P0_SALES_DIMENSION_IDS
        ):
            raise ValueError("Execution input is not the approved P0 monthly sales slice")
        if spec.data_profile_refs != (profile.to_ref(),):
            raise ValueError("Execution input DataProfile does not match QuerySpec")
        if spec.scope_grant_ref != grant.to_execution_ref():
            raise ValueError("Execution input ScopeGrant does not match QuerySpec")
        if (
            spec.source_binding_refs != (binding.to_ref(),)
            or binding.profile_ref != profile.to_ref()
        ):
            raise ValueError("Execution input SourceBinding lineage mismatch")
        if spec.data_quality_gate_ref != gate.to_ref():
            raise ValueError("Execution input data quality gate mismatch")
        if spec.row_policy_refs != (row_policy.to_ref(),):
            raise ValueError("Execution input row policy mismatch")
        if spec.field_policy_refs != (field_policy.to_ref(),):
            raise ValueError("Execution input field policy mismatch")
        if self.resolved_policies.row_policy_refs != spec.row_policy_refs or (
            self.resolved_policies.field_policy_refs != spec.field_policy_refs
        ):
            raise ValueError("resolved policy scope does not match QuerySpec")
        if (
            self.resolved_policies.request_id != grant.request_id
            or self.resolved_policies.trace_id != grant.trace_id
            or self.resolved_policies.source_ids != P0_SALES_SOURCE_IDS
            or self.resolved_policies.entity_ids
            or self.resolved_policies.metric_ids
            != tuple(item.metric_id for item in spec.metric_refs)
            or self.resolved_policies.dimension_ids
            != tuple(item.dimension_id for item in spec.dimension_refs)
        ):
            raise ValueError("resolved policy semantic scope does not match ScopeGrant")
        if self.field_policy_projection.query_spec_ref != spec.to_ref() or (
            self.field_policy_projection.field_policy_refs != spec.field_policy_refs
        ):
            raise ValueError("resolved field projection does not match QuerySpec")
        projected_fields = tuple(
            item.logical_field_id
            for item in self.field_policy_projection.allowed_logical_field_refs
        )
        if projected_fields != field_policy.allowlisted_logical_fields:
            raise ValueError("resolved field projection exceeds the field policy")
        if self.field_policy_projection.allowed_dimension_refs != spec.dimension_refs:
            raise ValueError("resolved dimension projection does not match QuerySpec")

        schema_refs = tuple(
            item.to_parameter_ref()
            for item in sorted(self.parameter_schemas, key=lambda value: value.parameter_name)
        )
        if schema_refs != self.parameter_bindings.parameter_schema_refs:
            raise ValueError("parameter schema artifacts do not match parameter bindings")
        if self.parameter_bindings.to_ref() != spec.parameter_bindings_ref:
            raise ValueError("parameter bindings do not match QuerySpec")
        parameter_values = {
            item.parameter_name: item.value for item in self.parameter_bindings.parameters
        }
        if set(parameter_values) != {"period_start", "period_end_exclusive"}:
            raise ValueError("monthly sales parameter names do not match the P0 schema")
        period_start = parameter_values["period_start"]
        period_end_exclusive = parameter_values["period_end_exclusive"]
        if (
            period_start >= period_end_exclusive
            or period_start.day != 1
            or period_end_exclusive.day != 1
        ):
            raise ValueError("monthly sales parameter bounds must be ordered month boundaries")
        if self.parameter_bindings.analysis_directive_ref != directive.to_ref() or (
            self.parameter_bindings.scope_grant_ref != spec.scope_grant_ref
        ):
            raise ValueError("parameter binding authority does not match QuerySpec")
        if self.parameter_bindings.runtime_lineage_ref != self.runtime_lineage:
            raise ValueError("parameter bindings runtime lineage mismatch")
        if self.runtime_lineage.runtime_data_profile_refs != (profile.to_ref(),) or (
            self.runtime_lineage.source_binding_versions != (binding.binding_version,)
        ):
            raise ValueError("runtime lineage does not match resolved data artifacts")
        if self.runtime_lineage.capability_registry_version != grant.capability_registry_version:
            raise ValueError("runtime lineage capability registry does not match ScopeGrant")
        if self.semantic_closure.query_spec != spec or (
            self.semantic_closure.field_policy_projection != self.field_policy_projection
        ):
            raise ValueError("semantic closure does not match Execution input")
        if spec.result_schema_ref != _result_schema_ref(spec.query_id, spec.query_version):
            raise ValueError("QuerySpec result schema is not the approved P0 logical schema")
        return self


class GovernedMonthlySalesExecutionInputV1(_GovernedMonthlySalesExecutionInputPayloadV1):
    """Self-verifying artifact consumed by the governed monthly sales tool."""

    schema_version: Literal[GOVERNED_MONTHLY_SALES_EXECUTION_INPUT_V1_SCHEMA_VERSION] = (
        GOVERNED_MONTHLY_SALES_EXECUTION_INPUT_V1_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create(cls, **values: object) -> "GovernedMonthlySalesExecutionInputV1":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _GovernedMonthlySalesExecutionInputPayloadV1.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "GovernedMonthlySalesExecutionInputV1":
        payload = _GovernedMonthlySalesExecutionInputPayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("governed monthly sales Execution input content hash mismatch")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.execution_input_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )


def compile_governed_monthly_sales_execution(
    *,
    execution_input_id: str,
    catalog: QueryCatalog,
    query_id: str,
    grant: AuthorizedScopeGrant,
    analysis_directive: AnalysisDirectiveV2,
    data_profile: SingleSourceDataProfileV1,
    source_binding: SourceBindingV2,
    data_quality_gate: SalesLogisticsDataQualityGateV1,
    row_policy: RowPolicyArtifactV1,
    field_policy: FieldPolicyArtifactV1,
    runtime_lineage: RuntimeLineageRefV1,
    period_start: date,
    period_end_exclusive: date,
) -> GovernedMonthlySalesExecutionInputV1:
    """Compile one exact governed input without executing the catalog SQL."""

    if (
        not isinstance(period_start, date)
        or isinstance(period_start, datetime)
        or (
            not isinstance(period_end_exclusive, date) or isinstance(period_end_exclusive, datetime)
        )
    ):
        raise ValueError("governed monthly date bounds must be calendar dates")
    if period_start >= period_end_exclusive:
        raise ValueError("period_start must precede period_end_exclusive")
    if period_start.day != 1 or period_end_exclusive.day != 1:
        raise ValueError("governed monthly date bounds must start on month boundaries")

    item = catalog.resolve_analytics(query_id)
    if item.metric_ids != P0_SALES_METRIC_IDS or item.dimension_ids != P0_SALES_DIMENSION_IDS:
        raise ValueError("catalog query does not match the approved P0 semantic slice")
    if item.result_fields != ("period_month", *P0_SALES_METRIC_IDS):
        raise ValueError("catalog result fields do not match the approved P0 logical schema")
    if item.included_statuses != (4, 5) or item.separately_reported_statuses != (7,):
        raise ValueError("catalog status buckets do not match the P0 row policy")
    metric_definitions = tuple(governed_metric_by_id(value) for value in item.metric_ids)
    dimension_definitions = tuple(governed_dimension_by_id(value) for value in item.dimension_ids)
    status_policy_ids = tuple(value.rsplit(".", 1)[0] for value in item.status_policy_refs)
    status_policy_definitions = tuple(
        governed_status_policy_by_id(value) for value in status_policy_ids
    )
    if item.time_role_id != SALES_ORDER_PERIOD_V1.time_role_id:
        raise ValueError("catalog time role is not the approved P0 sales role")
    if item.status_policy_refs != tuple(
        f"{value.status_policy_id}.{value.definition_version}"
        for value in status_policy_definitions
    ):
        raise ValueError("catalog status policy versions do not match the registry")
    expected_metric_refs = tuple(
        MetricRefV2(metric_id=value.metric_id, definition_version=value.definition_version)
        for value in metric_definitions
    )
    expected_dimension_refs = tuple(
        DimensionRefV2(
            dimension_id=value.dimension_id,
            definition_version=value.definition_version,
        )
        for value in dimension_definitions
    )
    expected_status_refs = tuple(
        StatusPolicyRefV1(
            status_policy_id=value.status_policy_id,
            definition_version=value.definition_version,
        )
        for value in status_policy_definitions
    )
    if analysis_directive.metric_refs != expected_metric_refs:
        raise ValueError("AnalysisDirective metrics do not match the catalog query")
    if analysis_directive.dimension_refs != expected_dimension_refs:
        raise ValueError("AnalysisDirective dimensions do not match the catalog query")
    if analysis_directive.time_role_ref != TimeRoleRefV2(
        time_role_id=SALES_ORDER_PERIOD_V1.time_role_id,
        definition_version=SALES_ORDER_PERIOD_V1.definition_version,
    ):
        raise ValueError("AnalysisDirective time role does not match the catalog query")
    if analysis_directive.filter_policy_refs != expected_status_refs:
        raise ValueError("AnalysisDirective status policies do not match the catalog query")
    for definition in metric_definitions:
        validate_metric_dimensions_v2(definition, analysis_directive.dimension_refs)
    if item.source_binding_ref != source_binding.to_ref() or (
        item.data_profile_ref != data_profile.to_ref()
    ):
        raise ValueError("catalog data artifacts do not match the resolved artifacts")
    if item.scope_grant_ref != grant.to_execution_ref():
        raise ValueError("catalog ScopeGrant does not match the resolved grant")
    if (
        runtime_lineage.runtime_data_profile_refs != (data_profile.to_ref(),)
        or (runtime_lineage.source_binding_versions != (source_binding.binding_version,))
        or runtime_lineage.capability_registry_version != grant.capability_registry_version
    ):
        raise ValueError("runtime lineage does not match the grant and data artifacts")

    parameter_schemas = tuple(
        GovernedParameterSchemaArtifactV1.create(
            query_id=item.id,
            query_version=item.query_version,
            parameter_name=parameter.name,
        )
        for parameter in item.parameters
    )
    parameters = (
        GovernedDateParameterV1(
            parameter_name="period_start",
            value=period_start,
        ),
        GovernedDateParameterV1(
            parameter_name="period_end_exclusive",
            value=period_end_exclusive,
        ),
    )
    catalog.require_analytics_parameter_names(
        item.id,
        tuple(item.parameter_name for item in parameters),
    )
    parameter_bindings = GovernedParameterBindingsV1.create(
        parameter_schemas=parameter_schemas,
        binding_id=f"parameter-bindings:{execution_input_id}",
        revision=1,
        query_id=item.id,
        query_version=item.query_version,
        parameters=parameters,
        analysis_directive_ref=analysis_directive.to_ref(),
        scope_grant_ref=grant.to_execution_ref(),
        runtime_lineage_ref=runtime_lineage,
    )
    resolved_policies = resolve_governed_analytics_policies(
        grant=grant,
        row_policies=(row_policy,),
        field_policies=(field_policy,),
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        source_ids=(item.authorized_source_id,),
        entity_ids=(),
        metric_ids=item.metric_ids,
        dimension_ids=item.dimension_ids,
    )
    spec = GovernedAnalyticsQuerySpecV1.create(
        analysis_directive=analysis_directive,
        metric_definitions=metric_definitions,
        dimension_definitions=dimension_definitions,
        time_role_definition=SALES_ORDER_PERIOD_V1,
        status_policy_definitions=status_policy_definitions,
        source_bindings=(source_binding,),
        data_quality_gate=data_quality_gate,
        spec_id=f"query-spec:{execution_input_id}",
        revision=1,
        query_id=item.id,
        query_version=item.query_version,
        capability_id=item.capability_id,
        metric_refs=analysis_directive.metric_refs,
        dimension_refs=analysis_directive.dimension_refs,
        time_role_ref=analysis_directive.time_role_ref,
        filter_policy_refs=analysis_directive.filter_policy_refs,
        data_profile_refs=(data_profile.to_ref(),),
        scope_grant_ref=grant.to_execution_ref(),
        row_policy_refs=resolved_policies.row_policy_refs,
        field_policy_refs=resolved_policies.field_policy_refs,
        expected_fact_grain=item.fact_grain,
        dedupe_key_refs=metric_definitions[0].dedupe_key_refs,
        result_schema_ref=_result_schema_ref(item.id, item.query_version),
        parameter_bindings_ref=parameter_bindings.to_ref(),
        budget=item.budget,
        cancellation_policy=QueryCancellationPolicyV1(),
    )
    projection = AnalyticsFieldPolicyProjectionV1(
        query_spec_ref=spec.to_ref(),
        field_policy_refs=spec.field_policy_refs,
        allowed_dimension_refs=spec.dimension_refs,
        allowed_logical_field_refs=tuple(
            LogicalFieldRefV1(
                source_entity="sales_order",
                logical_field_id=value,
                definition_version="v1",
            )
            for value in field_policy.allowlisted_logical_fields
        ),
    )
    closure = AnalyticsSemanticClosureV1(
        query_spec=spec,
        metric_definitions=metric_definitions,
        dimension_definitions=dimension_definitions,
        time_role_definition=SALES_ORDER_PERIOD_V1,
        status_policy_definitions=status_policy_definitions,
        field_policy_projection=projection,
        data_profile_refs=spec.data_profile_refs,
        source_bindings=(source_binding,),
        data_quality_gate=data_quality_gate,
        parameter_bindings_ref=parameter_bindings.to_ref(),
    )
    return GovernedMonthlySalesExecutionInputV1.create(
        execution_input_id=execution_input_id,
        scope_grant=grant,
        analysis_directive=analysis_directive,
        query_spec=spec,
        parameter_schemas=parameter_schemas,
        parameter_bindings=parameter_bindings,
        data_profile=data_profile,
        source_binding=source_binding,
        data_quality_gate=data_quality_gate,
        row_policy=row_policy,
        field_policy=field_policy,
        resolved_policies=resolved_policies,
        field_policy_projection=projection,
        semantic_closure=closure,
        runtime_lineage=runtime_lineage,
    )


def map_monthly_sales_rows_to_data_view(
    *,
    execution_input: GovernedMonthlySalesExecutionInputV1,
    rows: Iterable[GovernedMonthlySalesAggregateRowV1 | Mapping[str, object]],
    data_view_id: str,
    source_provenance_hash: str,
) -> AnalyticsDataViewPayloadV1:
    """Map logical aggregate rows without querying, recomputing, or filling NULLs."""

    if len(source_provenance_hash) != 64 or any(
        value not in "0123456789abcdef" for value in source_provenance_hash
    ):
        raise ValueError("source provenance hash must be lowercase SHA-256")
    resolved_input = GovernedMonthlySalesExecutionInputV1.model_validate(
        execution_input.model_dump()
    )
    materialized = tuple(
        GovernedMonthlySalesAggregateRowV1.model_validate(
            item.model_dump() if isinstance(item, GovernedMonthlySalesAggregateRowV1) else item
        )
        for item in rows
    )
    if not materialized:
        raise ValueError("monthly sales mapping requires at least one aggregate row")
    months = tuple(item.period_month for item in materialized)
    if len(months) != len(set(months)):
        raise ValueError("monthly sales aggregate rows must be unique by period_month")
    parameter_values = {
        item.parameter_name: item.value for item in resolved_input.parameter_bindings.parameters
    }
    period_start = parameter_values["period_start"]
    period_end_exclusive = parameter_values["period_end_exclusive"]
    if any(not period_start <= value < period_end_exclusive for value in months):
        raise ValueError("monthly sales row falls outside governed parameter bounds")

    metrics = {item.metric_id: item for item in resolved_input.semantic_closure.metric_definitions}
    data_as_of_date = resolved_input.data_profile.data_as_of.astimezone(
        ZoneInfo(resolved_input.timezone)
    ).date()
    observations: list[AnalyticsObservationV1] = []
    for row in sorted(materialized, key=lambda value: value.period_month):
        period_end = date(
            row.period_month.year,
            row.period_month.month,
            monthrange(row.period_month.year, row.period_month.month)[1],
        )
        for metric_ref in resolved_input.query_spec.metric_refs:
            metric = metrics[metric_ref.metric_id]
            value = getattr(row, metric_ref.metric_id)
            limitation_codes = metric.limitation_codes
            if period_end > data_as_of_date:
                limitation_codes = (*limitation_codes, PARTIAL_PERIOD_DATA_AS_OF)
            observations.append(
                AnalyticsObservationV1(
                    observation_id=(
                        f"{data_view_id}:{row.period_month:%Y-%m}:{metric_ref.metric_id}"
                    ),
                    observation_kind="source_fact",
                    metric_id=metric.metric_id,
                    metric_definition_version=metric.definition_version,
                    value_decimal=value,
                    null_state="present" if value is not None else "missing",
                    unit_code=metric.unit_code,
                    unit_semantics_status={
                        "CONFIRMED": "confirmed",
                        "UNCONFIRMED": "unconfirmed",
                        "NOT_APPLICABLE": "not_applicable",
                    }[metric.unit_semantics_status],
                    fact_grain=metric.fact_grain,
                    dedupe_key_refs=metric.dedupe_key_refs,
                    source_logical_field_ref=metric.logical_source_field,
                    dimension_coordinates=(
                        AnalyticsDimensionCoordinateV1(
                            dimension_id="sales_month",
                            dimension_definition_version="v1",
                            coordinate_value=f"{row.period_month:%Y-%m}",
                        ),
                    ),
                    time_role_id=metric.time_role_id,
                    time_role_definition_version=metric.time_role_version,
                    period_start=row.period_month,
                    period_end=period_end,
                    timezone=resolved_input.timezone,
                    filter_policy_refs=metric.status_policy_refs,
                    source_query_ref=resolved_input.query_spec.to_ref(),
                    source_provenance_refs=(source_provenance_hash,),
                    limitation_codes=limitation_codes,
                )
            )
    return AnalyticsDataViewPayloadV1.create(
        resolved_query_specs=(resolved_input.query_spec,),
        semantic_closures=(resolved_input.semantic_closure,),
        data_view_id=data_view_id,
        observations=tuple(observations),
        row_count=len(materialized),
    )


def _result_schema_ref(query_id: str, query_version: str) -> VersionedArtifactRefV1:
    payload = {
        "schema_version": P0_MONTHLY_SALES_RESULT_SCHEMA_VERSION,
        "query_id": query_id,
        "query_version": query_version,
        "dimension_ids": ("sales_month",),
        "metric_ids": P0_SALES_METRIC_IDS,
        "value_type": "decimal_or_null",
    }
    return VersionedArtifactRefV1(
        artifact_id="analytics-data-view:p0-monthly-sales",
        artifact_schema_version=P0_MONTHLY_SALES_RESULT_SCHEMA_VERSION,
        revision=1,
        artifact_hash=canonical_sha256(payload),
    )


__all__ = [
    "GOVERNED_MONTHLY_SALES_EXECUTION_INPUT_V1_SCHEMA_VERSION",
    "P0_MONTHLY_SALES_RESULT_SCHEMA_VERSION",
    "P0_MONTHLY_SALES_TIMEZONE",
    "PARTIAL_PERIOD_DATA_AS_OF",
    "GovernedMonthlySalesAggregateRowV1",
    "GovernedMonthlySalesExecutionInputV1",
    "compile_governed_monthly_sales_execution",
    "map_monthly_sales_rows_to_data_view",
]
