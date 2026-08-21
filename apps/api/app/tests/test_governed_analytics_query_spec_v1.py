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
