from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.domain.agent_run.governed_analytics_query_spec import (
    GOVERNED_ANALYTICS_QUERY_SPEC_SCHEMA_VERSION,
    GovernedAnalyticsQuerySpecV1,
    QueryExecutionBudgetV1,
)
from app.domain.analytics.sales_model import MetricDefinitionV2
from app.domain.analytics.semantic_refs import MetricRefV2
from app.domain.analytics.dimension_registry import SALES_MONTH_V1
from app.domain.analytics.metric_registry import (
    LOCKED_SALES_ACTUAL_PAYABLE_TOTAL_V1,
    LOCKED_SALES_AMOUNT_TOTAL_V1,
    LOCKED_SALES_ORDER_COUNT_V1,
    LOCKED_SALES_ORDER_ONLY_V1,
    SALES_ACTUAL_PAYABLE_TOTAL_V1,
    SALES_AMOUNT_TOTAL_V1,
    SALES_ORDER_COUNT_V1,
    SALES_ORDER_METRIC_VALIDITY_V1,
    SALES_ORDER_PERIOD_V1,
)
from app.domain.analytics.semantic_refs import DimensionRefV2, StatusPolicyRefV1
from app.domain.db.catalog import P0_SALES_METRIC_IDS, P0_SALES_MONTHLY_QUERY_ID
from app.domain.query_routing.analysis_directive_v2 import AnalysisDirectiveV2
from app.tests.test_execution_result_contract_v2 import (
    _data_quality_gate,
    _dimension_definition,
    _directive,
    _metric_definition,
    _query_spec,
    _source_binding,
    _status_policy_definition,
    _time_role_definition,
)


_DERIVED = {
    "schema_version",
    "content_hash",
    "analysis_directive_ref",
    "metric_definition_refs",
    "dimension_definition_refs",
    "time_role_definition_ref",
    "status_policy_definition_refs",
    "source_binding_refs",
    "data_quality_gate_ref",
}


def _rebuild(**changes: object) -> GovernedAnalyticsQuerySpecV1:
    values = _query_spec().model_dump(exclude=_DERIVED)
    values.update(changes)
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


def test_spec_is_deterministic_and_binds_content_addressed_artifacts() -> None:
    first = _query_spec()
    assert first == _query_spec()
    assert first.schema_version == GOVERNED_ANALYTICS_QUERY_SPEC_SCHEMA_VERSION
    assert first.to_ref().artifact_hash == first.content_hash
    assert first.metric_definition_refs == (_metric_definition().to_ref(),)
    assert first.source_binding_refs == (_source_binding().to_ref(),)
    assert first.data_quality_gate_ref == _data_quality_gate().to_ref()


def test_directive_and_query_spec_can_explicitly_bind_all_six_catalog_metrics() -> None:
    metric_definitions = (
        SALES_ORDER_COUNT_V1,
        SALES_AMOUNT_TOTAL_V1,
        SALES_ACTUAL_PAYABLE_TOTAL_V1,
        LOCKED_SALES_ORDER_COUNT_V1,
        LOCKED_SALES_AMOUNT_TOTAL_V1,
        LOCKED_SALES_ACTUAL_PAYABLE_TOTAL_V1,
    )
    status_policy_definitions = (
        SALES_ORDER_METRIC_VALIDITY_V1,
        LOCKED_SALES_ORDER_ONLY_V1,
    )
    directive = AnalysisDirectiveV2(
        directive_id="directive-p0-sales-six-metrics",
        analysis_kind="descriptive_analysis",
        resolved_query="monthly default sales metrics plus separate locked-order metrics",
        goal_refs=("business.descriptive_analysis",),
        subject_refs=("sales-order",),
        metric_refs=tuple(
            MetricRefV2(metric_id=item.metric_id, definition_version=item.definition_version)
            for item in metric_definitions
        ),
        dimension_refs=(DimensionRefV2(dimension_id="sales_month", definition_version="v1"),),
        time_scope="2026-01-01/2026-07-01",
        time_role_ref=_directive().time_role_ref,
        filter_policy_refs=tuple(
            StatusPolicyRefV1(
                status_policy_id=item.status_policy_id,
                definition_version=item.definition_version,
            )
            for item in status_policy_definitions
        ),
        semantic_registry_version="sales-logistics-semantics.v1",
    )
    values = _query_spec().model_dump(exclude=_DERIVED)
    values.update(
        {
            "spec_id": "query-spec-p0-sales-six-metrics",
            "query_id": P0_SALES_MONTHLY_QUERY_ID,
            "metric_refs": directive.metric_refs,
            "dimension_refs": directive.dimension_refs,
            "time_role_ref": directive.time_role_ref,
            "filter_policy_refs": directive.filter_policy_refs,
        }
    )

    spec = GovernedAnalyticsQuerySpecV1.create(
        analysis_directive=directive,
        metric_definitions=metric_definitions,
        dimension_definitions=(SALES_MONTH_V1,),
        time_role_definition=SALES_ORDER_PERIOD_V1,
        status_policy_definitions=status_policy_definitions,
        source_bindings=(_source_binding(),),
        data_quality_gate=_data_quality_gate(),
        **values,
    )

    assert tuple(ref.metric_id for ref in spec.metric_refs) == P0_SALES_METRIC_IDS
    assert spec.metric_definition_refs == tuple(item.to_ref() for item in metric_definitions)
    assert spec.status_policy_definition_refs == tuple(
        item.to_ref() for item in status_policy_definitions
    )


@pytest.mark.parametrize("field", ("sql", "table_name", "column_name", "provider", "connection"))
def test_physical_or_provider_fields_are_forbidden(field: str) -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        _rebuild(**{field: "forbidden"})


def test_semantic_refs_must_exactly_equal_directive() -> None:
    with pytest.raises(ValueError, match="metric definition artifact refs"):
        _rebuild(metric_refs=(MetricRefV2(metric_id="other", definition_version="v1"),))


def test_same_id_version_replacement_definition_fails_closed() -> None:
    from app.domain.agent_run.execution_result_v2 import AnalyticsSemanticClosureV1
    from app.tests.test_execution_result_contract_v2 import _semantic_closure

    replacement = MetricDefinitionV2.model_validate(
        {**_metric_definition().model_dump(), "owner_decision_ref": "UNAPPROVED-REPLACEMENT"}
    )
    assert replacement.to_ref() != _query_spec().metric_definition_refs[0]
    with pytest.raises(ValidationError, match="content hashes"):
        AnalyticsSemanticClosureV1.model_validate(
            {**_semantic_closure().model_dump(), "metric_definitions": (replacement,)}
        )


def test_rejected_data_quality_gate_cannot_compile_query_spec() -> None:
    values = _query_spec().model_dump(exclude=_DERIVED)
    with pytest.raises(ValueError, match="accepted data quality gate"):
        GovernedAnalyticsQuerySpecV1.create(
            analysis_directive=_directive(),
            metric_definitions=(_metric_definition(),),
            dimension_definitions=(_dimension_definition(),),
            time_role_definition=_time_role_definition(),
            status_policy_definitions=(_status_policy_definition(),),
            source_bindings=(_source_binding(),),
            data_quality_gate=_data_quality_gate(accepted=False),
            **values,
        )


def test_retry_may_narrow_budget() -> None:
    parent = _query_spec()
    child = _rebuild(
        revision=2,
        parent_spec_ref=parent.to_ref(),
        budget=QueryExecutionBudgetV1(timeout_ms=2500, row_limit=500, byte_budget=500000),
    )
    assert child.is_same_or_narrower_retry_of(parent)


def test_stored_hash_fails_closed() -> None:
    values = _query_spec().model_dump()
    values["content_hash"] = "f" * 64
    with pytest.raises(ValidationError, match="content hash mismatch"):
        GovernedAnalyticsQuerySpecV1.model_validate(values)
