from __future__ import annotations

from datetime import date, datetime

import pytest

from app.application.query_routing.analysis_directive_service import (
    AnalysisDirectiveBuildResultV2,
    _v2_decision_id,
    _v2_directive_id,
)
from app.application.execution.governed_monthly_sales_execution import (
    compile_governed_monthly_sales_execution,
)
from app.application.execution.governed_sales_execution_plan import (
    ANALYTICS_OBSERVATION_EVIDENCE_KIND,
    _business_date,
    compile_governed_sales_execution_plan,
    route_time_scope_to_execution_bounds,
)
from app.application.execution.standard_sales_report_plan_compiler import (
    compile_ad_hoc_report_no_execution,
)
from app.domain.agent_run.governed_analytics_policy import P0_SALES_METRIC_IDS
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.analytics.metric_registry import governed_metric_by_id
from app.domain.query_routing.analysis_directive_v2 import (
    AnalysisDirectiveDecisionV2,
    AnalysisDirectiveV2,
    DimensionRefV2,
    MetricRefV2,
    StatusPolicyRefV1,
    TimeRoleRefV2,
)
from app.domain.query_routing.query_envelope import QUERY_ENVELOPE_V2_SCHEMA_VERSION
from app.domain.query_routing.route_plan import ROUTE_PLAN_V2_SCHEMA_VERSION
from app.domain.reporting.request_plan_v1 import (
    AdHocReportRequestV1,
    ReportRequestPlanV1,
)
from app.domain.db.catalog import (
    P0_SALES_MONTHLY_QUERY_ID,
    build_p0_sales_analytics_catalog,
)
from app.tests.test_governed_monthly_sales_execution import _compiled
from app.tests.test_authorized_scope_grant_v2 import _grant as _v2_report_grant
from app.tests.test_route_plan_cutover import _planned_proceed


def _route_plan(execution_input, *, time_scope: str = "2022-06-01/2022-07-31"):
    base = _planned_proceed().plan
    grant = execution_input.scope_grant
    goal = base.goals[0].model_copy(
        update={
            "domain": "business",
            "goal_type": "business.descriptive_analysis",
            "entity_refs": ("sales_order",),
        }
    )
    request_ref = base.request_ref.model_copy(
        update={"request_id": grant.request_id, "trace_id": grant.trace_id}
    )
    scope_intent = base.scope.scope_intent.model_copy(update={"time_scope": time_scope})
    scope = base.scope.model_copy(
        update={
            "scope_intent": scope_intent,
            "authorized_scope_grant_ref": grant.to_ref(),
            "scope_outcome": grant.scope_outcome,
            "limitation_codes": grant.limitation_codes,
        }
    )
    return base.model_copy(
        update={
            "request_ref": request_ref,
            "query_resolution": base.query_resolution.model_copy(
                update={"effective_query": "2025年1月销售订单数"}
            ),
            "goals": (goal,),
            "scope": scope,
        }
    )


def _values():
    base = _compiled()
    route_plan = _route_plan(base)
    sidecar = _legacy_p0_sidecar(route_plan)
    assert sidecar.directive is not None
    catalog = build_p0_sales_analytics_catalog(
        profile=base.data_profile,
        grant=base.scope_grant,
    )
    execution_input = compile_governed_monthly_sales_execution(
        execution_input_id="execution-input:routing-p0-sales",
        catalog=catalog,
        query_id=P0_SALES_MONTHLY_QUERY_ID,
        grant=base.scope_grant,
        analysis_directive=sidecar.directive,
        data_profile=base.data_profile,
        source_binding=base.source_binding,
        data_quality_gate=base.data_quality_gate,
        row_policy=base.row_policy,
        field_policy=base.field_policy,
        runtime_lineage=base.runtime_lineage,
        period_start=date(2022, 6, 1),
        period_end_exclusive=date(2022, 8, 1),
    )
    return route_plan, sidecar, catalog, execution_input


def _legacy_p0_sidecar(route_plan) -> AnalysisDirectiveBuildResultV2:
    """Keep the superseded six-metric compiler tests off the current LF builder."""

    directive = AnalysisDirectiveV2(
        directive_id=_v2_directive_id(route_plan),
        analysis_kind="descriptive_analysis",
        resolved_query=route_plan.query_resolution.effective_query,
        goal_refs=(route_plan.goals[0].goal_id,),
        subject_refs=("sales_order",),
        metric_refs=tuple(
            MetricRefV2(
                metric_id=metric_id,
                definition_version=governed_metric_by_id(metric_id).definition_version,
            )
            for metric_id in P0_SALES_METRIC_IDS
        ),
        dimension_refs=(DimensionRefV2(dimension_id="sales_month", definition_version="v1"),),
        time_scope=route_plan.scope.scope_intent.time_scope,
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
        requested_output_shapes=("answer", "table"),
        reason_codes=("LEGACY_P0_TEST_FIXTURE",),
    )
    decision = AnalysisDirectiveDecisionV2(
        decision_id=_v2_decision_id(route_plan, directive),
        route_plan_id=route_plan.route_plan_id,
        route_plan_revision=route_plan.revision,
        outcome="ready",
        directive_ref=directive.to_ref(),
        reason_codes=("LEGACY_P0_TEST_FIXTURE",),
    )
    return AnalysisDirectiveBuildResultV2(decision=decision, directive=directive)


def test_ad_hoc_report_returns_exact_no_execution_handoff() -> None:
    grant = _v2_report_grant()
    analysis_ref = VersionedArtifactRefV1.model_validate(
        grant.authorized_analysis_output_ref.model_dump()
    )
    query_ref = VersionedArtifactRefV1(
        artifact_id=grant.request_id,
        artifact_schema_version=QUERY_ENVELOPE_V2_SCHEMA_VERSION,
        revision=1,
        artifact_hash="a" * 64,
    )
    route_ref = VersionedArtifactRefV1(
        artifact_id="route:ad-hoc-report",
        artifact_schema_version=ROUTE_PLAN_V2_SCHEMA_VERSION,
        revision=1,
        artifact_hash="b" * 64,
    )
    report_plan = ReportRequestPlanV1(
        report_request_plan_id="report-request-plan:ad-hoc",
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        query_envelope_ref=query_ref,
        route_plan_ref=route_ref,
        report_goal_id="goal:ad-hoc-report",
        request=AdHocReportRequestV1(authorized_analysis_output_ref=analysis_ref),
    )

    handoff = compile_ad_hoc_report_no_execution(
        report_request_plan=report_plan,
        grant=grant,
    )

    assert handoff.disposition == "no_execution"
    assert handoff.authorized_analysis_output_ref == analysis_ref
    assert not hasattr(handoff, "plan")


def test_compiler_emits_one_closed_node_six_metric_requirements_and_catalog_budget() -> None:
    route_plan, sidecar, catalog, execution_input = _values()
    plan = compile_governed_sales_execution_plan(
        route_plan=route_plan,
        directive_decision=sidecar.decision,
        directive=sidecar.directive,
        execution_input=execution_input,
        query_spec=execution_input.query_spec,
        catalog=catalog,
        anchor_date=execution_input.data_profile.data_as_of.date(),
    )

    item = catalog.resolve_analytics(P0_SALES_MONTHLY_QUERY_ID)
    requirements = [f"metric:{value}" for value in P0_SALES_METRIC_IDS]
    assert plan.shape == "single"
    assert len(plan.nodes) == 1
    assert plan.nodes[0].tool_name == "descriptive_analytics"
    assert plan.nodes[0].capability_id == item.capability_id
    assert plan.nodes[0].source_ids == (item.authorized_source_id,)
    assert plan.nodes[0].entity_refs == tuple(
        sorted(execution_input.scope_grant.authorized_entity_ids)
    )
    assert plan.nodes[0].inputs == {}
    assert plan.nodes[0].requirement_ids == requirements
    assert plan.required_evidence_ids == requirements
    assert plan.requirement_types == {
        value: ANALYTICS_OBSERVATION_EVIDENCE_KIND for value in requirements
    }
    assert plan.max_calls == 1
    assert plan.max_elapsed_ms == item.budget.timeout_ms
    assert execution_input.query_spec.budget == item.budget
    assert plan.source_binding_id == execution_input.source_binding.binding_id


@pytest.mark.parametrize(
    ("time_scope", "anchor", "expected"),
    (
        ("2022-04-01/2022-06-06", date(2022, 6, 6), (date(2022, 4, 1), date(2022, 7, 1))),
        ("2022-06-01/2022-07-03", date(2022, 8, 21), (date(2022, 6, 1), date(2022, 8, 1))),
        ("2021-12-01/2021-12-31", date(2022, 1, 1), (date(2021, 12, 1), date(2022, 1, 1))),
    ),
)
def test_route_time_scope_has_one_deterministic_inclusive_to_half_open_rule(
    time_scope: str,
    anchor: date,
    expected: tuple[date, date],
) -> None:
    assert route_time_scope_to_execution_bounds(time_scope, anchor_date=anchor) == expected


@pytest.mark.parametrize(
    ("time_scope", "anchor", "message"),
    (
        ("2022-06-02/2022-07-31", date(2022, 8, 21), "month boundary"),
        ("2022-04-01/2022-06-07", date(2022, 6, 6), "exceeds"),
        ("2022-07-01/2022-07-01", date(2022, 6, 6), "exceeds"),
        ("2022-07-01/2022-06-30", date(2022, 8, 21), "ordered"),
        ("June 2022", date(2022, 8, 21), "inclusive ISO"),
    ),
)
def test_route_time_scope_rejects_unsupported_or_unobserved_ranges(
    time_scope: str,
    anchor: date,
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        route_time_scope_to_execution_bounds(time_scope, anchor_date=anchor)


def test_compiler_rejects_wrong_anchor_parameter_range_and_datetime_anchor() -> None:
    route_plan, sidecar, catalog, execution_input = _values()
    common = {
        "route_plan": route_plan,
        "directive_decision": sidecar.decision,
        "directive": sidecar.directive,
        "execution_input": execution_input,
        "query_spec": execution_input.query_spec,
        "catalog": catalog,
    }
    with pytest.raises(ValueError, match="anchor"):
        compile_governed_sales_execution_plan(
            **common,
            anchor_date=execution_input.data_profile.data_as_of.date().replace(day=20),
        )
    with pytest.raises(ValueError, match="anchor"):
        compile_governed_sales_execution_plan(
            **common,
            anchor_date=datetime(2022, 8, 21),
        )

    mismatched_route = _route_plan(execution_input, time_scope="2022-07-01/2022-07-31")
    mismatched_sidecar = _legacy_p0_sidecar(mismatched_route)
    mismatched_input = compile_governed_monthly_sales_execution(
        execution_input_id="execution-input:mismatched-time",
        catalog=catalog,
        query_id=P0_SALES_MONTHLY_QUERY_ID,
        grant=execution_input.scope_grant,
        analysis_directive=mismatched_sidecar.directive,
        data_profile=execution_input.data_profile,
        source_binding=execution_input.source_binding,
        data_quality_gate=execution_input.data_quality_gate,
        row_policy=execution_input.row_policy,
        field_policy=execution_input.field_policy,
        runtime_lineage=execution_input.runtime_lineage,
        period_start=date(2022, 6, 1),
        period_end_exclusive=date(2022, 8, 1),
    )
    with pytest.raises(ValueError, match="parameters"):
        compile_governed_sales_execution_plan(
            route_plan=mismatched_route,
            directive_decision=mismatched_sidecar.decision,
            directive=mismatched_sidecar.directive,
            execution_input=mismatched_input,
            query_spec=mismatched_input.query_spec,
            catalog=catalog,
            anchor_date=mismatched_input.data_profile.data_as_of.date(),
        )


def test_data_profile_anchor_uses_execution_timezone_business_date() -> None:
    instant = datetime.fromisoformat("2022-06-06T16:30:00+00:00")

    assert _business_date(instant, "Asia/Shanghai") == date(2022, 6, 7)
    assert _business_date(instant, "UTC") == date(2022, 6, 6)
