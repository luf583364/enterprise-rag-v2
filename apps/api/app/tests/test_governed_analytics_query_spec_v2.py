from __future__ import annotations

import pytest
import inspect
from dataclasses import dataclass
from datetime import date
from pydantic import ValidationError

from app.domain.agent_run.governed_analytics_query_spec import GovernedAnalyticsQuerySpecV2
from app.domain.agent_run.governed_analytics_query_spec import (
    GOVERNED_ANALYTICS_QUERY_CATALOG_ENTRY_SCHEMA_VERSION,
)
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.analytics.dimension_registry import governed_dimension_by_id
from app.domain.analytics.metric_registry import (
    SALES_ORDER_PERIOD_V1,
    governed_metric_by_id,
    governed_status_policy_by_id,
)
from app.domain.analytics.semantic_refs import (
    DimensionRefV2,
    MetricRefV2,
    StatusPolicyRefV1,
    TimeRoleRefV2,
)
from app.domain.analytics.source_binding import LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2
from app.domain.db.catalog import LF_SALES_SOURCE_ID, build_lf_acceptance_analytics_catalog
from app.domain.query_routing.analysis_directive_v2 import AnalysisDirectiveV2
from app.tests.test_lf_acceptance_query_catalog import _gate, _grant, _profile


def _ref(artifact_id: str, schema: str, seed: str) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=artifact_id,
        artifact_schema_version=schema,
        revision=1,
        artifact_hash=seed * 64,
    )


@dataclass(frozen=True)
class _Parameter:
    parameter_name: str
    value: date


@dataclass(frozen=True)
class _Bindings:
    query_id: str
    query_version: str
    parameters: tuple[_Parameter, ...]
    ref: VersionedArtifactRefV1

    def to_ref(self) -> VersionedArtifactRefV1:
        return self.ref


def _spec() -> GovernedAnalyticsQuerySpecV2:
    sales = _profile("sales")
    logistics = _profile("logistics")
    sales_gate = _gate(sales, "sales")
    sales_grant = _grant(sales, LF_SALES_SOURCE_ID)
    catalog = build_lf_acceptance_analytics_catalog(
        sales_profile=sales,
        logistics_profile=logistics,
        sales_data_quality_gate=sales_gate,
        logistics_data_quality_gate=_gate(logistics, "logistics"),
        sales_grant=sales_grant,
        logistics_grant=_grant(logistics, "logistics_lf_2024_2025"),
    )
    item = catalog.resolve_analytics("sales_order_count_by_month")
    metric = governed_metric_by_id(item.metric_ids[0])
    dimension = governed_dimension_by_id(item.dimension_ids[0])
    status = governed_status_policy_by_id(item.status_policy_refs[0].rsplit(".", 1)[0])
    directive = AnalysisDirectiveV2(
        directive_id="directive:lf-sales-count",
        analysis_kind="descriptive_analysis",
        resolved_query="LF sales count by month",
        metric_refs=(
            MetricRefV2(metric_id=metric.metric_id, definition_version=metric.definition_version),
        ),
        dimension_refs=(
            DimensionRefV2(
                dimension_id=dimension.dimension_id, definition_version=dimension.definition_version
            ),
        ),
        time_role_ref=TimeRoleRefV2(
            time_role_id=SALES_ORDER_PERIOD_V1.time_role_id,
            definition_version=SALES_ORDER_PERIOD_V1.definition_version,
        ),
        filter_policy_refs=(
            StatusPolicyRefV1(
                status_policy_id=status.status_policy_id,
                definition_version=status.definition_version,
            ),
        ),
        semantic_registry_version="analytics-registry.v1",
    )
    binding = LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2.publish(profile=sales, status="enabled")
    parameter_bindings = _Bindings(
        query_id=item.id,
        query_version=item.query_version,
        parameters=(
            _Parameter("period_start", date(2025, 1, 1)),
            _Parameter("period_end_exclusive", date(2025, 2, 1)),
        ),
        ref=_ref("parameters:lf-sales-count", "governed-parameter-bindings.v1", "d"),
    )
    return GovernedAnalyticsQuerySpecV2.create_from_catalog_item(
        catalog_item=item,
        analysis_directive=directive,
        metric_definitions=(metric,),
        dimension_definitions=(dimension,),
        time_role_definition=SALES_ORDER_PERIOD_V1,
        status_policy_definitions=(status,),
        source_bindings=(binding,),
        data_quality_gate=sales_gate,
        row_policy_refs=tuple(_ref(value, "row-policy.v1", "a") for value in item.row_policy_refs),
        field_policy_refs=tuple(
            _ref(value, "field-policy.v1", "b") for value in item.field_policy_refs
        ),
        parameter_bindings=parameter_bindings,
        spec_id="query-spec:lf-sales-count",
        revision=1,
        result_schema_ref=_ref(
            "result:lf-month-value", "analytics-data-view.lf-month-value.v1", "c"
        ),
    )


def test_v2_is_catalog_closed_and_contains_no_physical_or_sql_fields() -> None:
    spec = _spec()
    assert spec.query_id == "sales_order_count_by_month"
    assert len(spec.query_template_hash) == 64
    assert spec.period_start == date(2025, 1, 1)
    assert spec.period_end_exclusive == date(2025, 2, 1)
    assert spec.grouping == "month"
    assert spec.parameters_hash == "d" * 64
    assert spec.source_id == LF_SALES_SOURCE_ID
    assert spec.entity_id == "sales_order_head"
    assert (
        spec.query_catalog_ref.artifact_schema_version
        == GOVERNED_ANALYTICS_QUERY_CATALOG_ENTRY_SCHEMA_VERSION
    )
    assert spec.query_catalog_ref == _spec().query_catalog_ref
    assert spec.row_policy_refs[0].artifact_hash == "a" * 64
    forbidden = {"sql", "table", "column", "connection", "connector", "path"}
    assert not any(
        any(token in name.lower() for token in forbidden)
        for name in GovernedAnalyticsQuerySpecV2.model_fields
    )


def test_v2_rejects_caller_selected_query_identity_and_hash_tamper() -> None:
    assert (
        "query_id"
        not in inspect.signature(GovernedAnalyticsQuerySpecV2.create_from_catalog_item).parameters
    )
    payload = _spec().model_dump()
    payload["query_template_hash"] = "f" * 64
    with pytest.raises(ValidationError, match="content hash mismatch"):
        GovernedAnalyticsQuerySpecV2.model_validate(payload)
    payload = _spec().model_dump()
    payload["period_start"] = date(2025, 1, 2)
    with pytest.raises(ValidationError, match="calendar-month boundaries"):
        GovernedAnalyticsQuerySpecV2.model_validate(payload)
    payload = _spec().model_dump()
    payload["parameters_hash"] = "e" * 64
    with pytest.raises(ValidationError, match="binding artifact hash"):
        GovernedAnalyticsQuerySpecV2.model_validate(payload)
    payload = _spec().model_dump()
    payload["query_catalog_ref"]["artifact_hash"] = "9" * 64
    with pytest.raises(ValidationError, match="content hash mismatch"):
        GovernedAnalyticsQuerySpecV2.model_validate(payload)
