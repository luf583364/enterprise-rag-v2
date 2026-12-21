from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.domain.agent_run.versioned_refs import (
    VERSIONED_ARTIFACT_REF_V1_SCHEMA_VERSION,
)
from app.domain.analytics.semantic_refs import (
    DimensionRefV2,
    MetricRefV2,
    StatusPolicyRefV1,
    TimeRoleRefV2,
)
from app.domain.query_routing.analysis_directive import AnalysisDirective
from app.domain.query_routing import analysis_directive_v2
from app.domain.query_routing.analysis_directive_v2 import (
    ANALYSIS_DIRECTIVE_DECISION_V2_SCHEMA_VERSION,
    ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION,
    AnalysisDirectiveDecisionV2,
    AnalysisDirectiveRefV2,
    AnalysisDirectiveStateProjectionV2,
    AnalysisDirectiveV2,
)
from app.domain.query_routing.hashing import canonical_sha256


def _directive(**updates: object) -> AnalysisDirectiveV2:
    payload: dict[str, object] = {
        "directive_id": "analysis-directive-sales-monthly",
        "analysis_kind": "descriptive_analysis",
        "resolved_query": "按月分析有效销售订单",
        "goal_refs": ("business.descriptive_analysis",),
        "subject_refs": ("sales-order",),
        "metric_refs": (
            MetricRefV2(
                metric_id="sales_amount_total",
                definition_version="sales-metric.1",
            ),
        ),
        "dimension_refs": (
            DimensionRefV2(
                dimension_id="sales_order_month",
                definition_version="sales-dimension.1",
            ),
        ),
        "time_scope": "2022-01-01/2022-06-30",
        "time_role_ref": TimeRoleRefV2(
            time_role_id="sales_order_period",
            definition_version="sales-time-role.1",
        ),
        "filter_policy_refs": (
            StatusPolicyRefV1(
                status_policy_id="sales_order_metric_validity",
                definition_version="sales-filter-policy.1",
            ),
        ),
        "semantic_registry_version": "semantic-registry.1",
        "requested_output_shapes": ("answer", "table", "chart"),
    }
    payload.update(updates)
    return AnalysisDirectiveV2.model_validate(payload)


def _ready_decision(directive: AnalysisDirectiveV2) -> AnalysisDirectiveDecisionV2:
    return AnalysisDirectiveDecisionV2(
        decision_id="analysis-directive-decision-sales-monthly",
        route_plan_id="route-plan-sales-monthly",
        route_plan_revision=2,
        outcome="ready",
        directive_ref=directive.to_ref(),
        reason_codes=("ANALYSIS_DIRECTIVE_ROUTING_READY",),
    )


def test_v2_defaults_and_versioned_ref_hash_are_deterministic() -> None:
    directive = _directive()
    same = _directive()
    ref = directive.to_ref()

    assert directive.schema_version == ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION
    assert directive.revision == 1
    assert directive.completeness_policy == "allow_limited"
    assert directive.derivation == "routing_deterministic"
    assert directive.comparison_basis is None
    assert "period_comparison" not in directive.model_dump()
    assert directive.directive_hash == same.directive_hash == canonical_sha256(directive)
    assert isinstance(ref, AnalysisDirectiveRefV2)
    assert ref.schema_version == VERSIONED_ARTIFACT_REF_V1_SCHEMA_VERSION
    assert ref.artifact_schema_version == ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION
    assert ref.artifact_id == directive.directive_id
    assert ref.revision == directive.revision
    assert ref.artifact_hash == directive.directive_hash


def test_calendar_half_directive_is_optional_hash_compatible_and_window_bound():
    directive = _directive(period_comparison="calendar_halves", time_scope="2025-01-01/2025-12-31")
    assert AnalysisDirectiveV2.model_validate_json(directive.model_dump_json()) == directive
    assert directive.period_comparison == "calendar_halves"
    with pytest.raises(ValueError, match="complete calendar-year"):
        _directive(period_comparison="calendar_halves")


def test_decision_and_state_projection_close_over_exact_v2_refs() -> None:
    directive = _directive()
    decision = _ready_decision(directive)
    projection = AnalysisDirectiveStateProjectionV2.from_decision(decision, directive)

    assert decision.schema_version == ANALYSIS_DIRECTIVE_DECISION_V2_SCHEMA_VERSION
    assert decision.decision_hash == canonical_sha256(decision)
    assert decision.to_ref().artifact_hash == decision.decision_hash
    assert projection.decision_ref == decision.to_ref()
    assert projection.directive_ref == directive.to_ref()
    assert projection.metric_count == 1
    assert projection.dimension_count == 1
    assert projection.projection_hash == canonical_sha256(projection)
    assert directive.resolved_query not in projection.model_dump_json()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("metric_refs", ()),
        ("time_role_ref", None),
        ("semantic_registry_version", "   "),
    ],
)
def test_v2_rejects_missing_semantic_closure(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        _directive(**{field: value})


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        (
            "metric_refs",
            (
                MetricRefV2(metric_id="sales_amount_total", definition_version="metric.1"),
                MetricRefV2(metric_id="sales_amount_total", definition_version="metric.2"),
            ),
            "metric refs must be unique",
        ),
        (
            "dimension_refs",
            (
                DimensionRefV2(dimension_id="month", definition_version="dimension.1"),
                DimensionRefV2(dimension_id="month", definition_version="dimension.2"),
            ),
            "dimension refs must be unique",
        ),
        (
            "filter_policy_refs",
            (
                StatusPolicyRefV1(
                    status_policy_id="valid_sales",
                    definition_version="policy.1",
                ),
                StatusPolicyRefV1(
                    status_policy_id="valid_sales",
                    definition_version="policy.2",
                ),
            ),
            "filter policy refs must be unique",
        ),
    ],
)
def test_v2_rejects_duplicate_semantic_refs(
    field: str,
    value: object,
    message: str,
) -> None:
    with pytest.raises(ValidationError, match=message):
        _directive(**{field: value})


def test_comparison_requires_subjects_and_dimensions_but_basis_is_optional() -> None:
    with pytest.raises(ValidationError, match="at least two subjects"):
        _directive(analysis_kind="comparison", comparison_basis="period")
    with pytest.raises(ValidationError, match="dimension ref"):
        _directive(
            analysis_kind="comparison",
            subject_refs=("subject-a", "subject-b"),
            dimension_refs=(),
            comparison_basis="period",
        )
    comparison = _directive(
        analysis_kind="comparison",
        subject_refs=("subject-a", "subject-b"),
    )

    assert comparison.comparison_basis is None


def test_non_comparison_rejects_comparison_basis() -> None:
    with pytest.raises(ValidationError, match="only comparison Analysis"):
        _directive(comparison_basis="period")


@pytest.mark.parametrize(
    ("physical_field", "value"),
    [
        ("sql", "SELECT TOTALAMOUNT FROM OR_ORDER"),
        ("table_name", "OR_ORDER"),
        ("column_names", ("TOTALAMOUNT", "ORDERID")),
        ("provider", "oracle"),
    ],
)
def test_v2_forbids_physical_query_fields(physical_field: str, value: object) -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        _directive(**{physical_field: value})


def test_v1_contract_does_not_accept_a_v2_directive() -> None:
    directive = _directive()

    with pytest.raises(ValidationError):
        AnalysisDirective.model_validate(directive.model_dump())


def test_ready_decision_requires_directive_ref_and_ref_schema_is_closed() -> None:
    directive = _directive()
    with pytest.raises(ValidationError, match="only a ready Analysis decision"):
        AnalysisDirectiveDecisionV2(
            decision_id="decision-missing-ref",
            route_plan_id="route-plan-sales-monthly",
            route_plan_revision=1,
            outcome="ready",
            reason_codes=("ANALYSIS_DIRECTIVE_ROUTING_READY",),
        )

    payload = directive.to_ref().model_dump()
    payload["artifact_schema_version"] = "analysis-directive.v1"
    with pytest.raises(ValidationError):
        AnalysisDirectiveRefV2.model_validate(payload)


def test_clarification_decision_and_terminal_projection_are_payload_free() -> None:
    decision = AnalysisDirectiveDecisionV2(
        decision_id="decision-clarify-time",
        route_plan_id="route-plan-sales-monthly",
        route_plan_revision=1,
        outcome="clarify",
        missing_requirements=("time_scope",),
        reason_codes=("ANALYSIS_TIME_SCOPE_REQUIRED",),
    )
    projection = AnalysisDirectiveStateProjectionV2.from_decision(decision, None)

    assert projection.directive_ref is None
    assert projection.analysis_kind is None
    assert projection.metric_count == 0
    assert projection.reason_codes == decision.reason_codes


def test_state_projection_rejects_nonmatching_directive_artifact() -> None:
    directive = _directive()
    decision = _ready_decision(directive)
    other = _directive(directive_id="analysis-directive-other")

    with pytest.raises(ValueError, match="matching artifact"):
        AnalysisDirectiveStateProjectionV2.from_decision(decision, other)


def test_directive_reexports_the_shared_refs_without_parallel_contracts() -> None:
    directive = _directive()

    assert analysis_directive_v2.MetricRefV2 is MetricRefV2
    assert analysis_directive_v2.DimensionRefV2 is DimensionRefV2
    assert analysis_directive_v2.TimeRoleRefV2 is TimeRoleRefV2
    assert analysis_directive_v2.FilterPolicyRefV2 is StatusPolicyRefV1
    assert isinstance(directive.filter_policy_refs[0], StatusPolicyRefV1)

    changed = _directive(
        metric_refs=(
            MetricRefV2(
                metric_id="sales_amount_total",
                definition_version="sales-metric.2",
            ),
        )
    )
    assert changed.directive_hash != directive.directive_hash

    with pytest.raises(ValidationError):
        _directive(metric_refs=(directive.dimension_refs[0],))


@pytest.mark.parametrize("provide_selection", [False, True])
def test_h7_directive_reselects_from_effective_query_only_without_selection(
    monkeypatch, provide_selection
):
    from unittest.mock import Mock

    from app.application.data_services.lf_analytics_request import select_lf_metric_request
    from app.application.query_routing import analysis_directive_service as service
    from app.tests.test_analysis_directive_v1 import _monthly_sales_route_plan

    plan = _monthly_sales_route_plan()
    selector = Mock(wraps=service.select_lf_analytics_request)
    monkeypatch.setattr(service, "select_lf_analytics_request", selector)
    selection = select_lf_metric_request("sales_amount_total") if provide_selection else None
    result = service.AnalysisDirectiveService().build_v2(plan, selection=selection)
    assert result.decision.outcome == "ready"
    if provide_selection:
        selector.assert_not_called()
    else:
        selector.assert_called_once_with(plan.query_resolution.effective_query)
    (metric,) = result.directive.metric_refs
    assert metric.metric_id == ("sales_amount_total" if provide_selection else "sales_order_count")
