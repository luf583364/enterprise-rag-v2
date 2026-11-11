from app.application.execution.governed_analytics_execution_input_v2 import (
    GovernedAnalyticsExecutionInputV2,
)
from app.application.orchestration.governed_sales_artifact_codecs import (
    ANALYTICS_EXECUTION_INPUT_ARTIFACT_KIND,
    governed_analytics_artifact_codecs,
    governed_sales_artifact_codecs,
)
from app.domain.agent_run.artifact_schema_versions import (
    GOVERNED_ANALYTICS_EXECUTION_INPUT_V2_SCHEMA_VERSION,
)


def test_one_registry_contains_v1_compatibility_and_one_generic_v2_codec() -> None:
    assert governed_sales_artifact_codecs is governed_analytics_artifact_codecs
    codecs = governed_analytics_artifact_codecs()
    matches = [
        codec for codec in codecs if codec.artifact_kind == ANALYTICS_EXECUTION_INPUT_ARTIFACT_KIND
    ]
    assert len(matches) == 1
    assert (
        matches[0].artifact_schema_version == GOVERNED_ANALYTICS_EXECUTION_INPUT_V2_SCHEMA_VERSION
    )
    assert matches[0].model_type is GovernedAnalyticsExecutionInputV2
    assert len({codec.artifact_kind for codec in codecs}) == len(codecs)


def test_generic_input_contract_exposes_exact_routing_and_policy_refs_only() -> None:
    fields = GovernedAnalyticsExecutionInputV2.model_fields
    assert {"query_envelope_ref", "route_plan_ref", "row_policy_refs", "field_policy_refs"} <= set(
        fields
    )
    forbidden = {"sql", "table", "column", "connection", "connector", "path"}
    assert not any(any(token in name.lower() for token in forbidden) for name in fields)
