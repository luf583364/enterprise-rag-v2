from datetime import date
from decimal import Decimal

import pytest

from app.domain.analytics.metric_registry import (
    governed_metric_by_id,
    lf_governed_metric_by_id,
    validate_governed_metric_registry_closure,
)


@pytest.mark.parametrize("metric_id", ["sales_amount_total", "sales_actual_payable_total"])
def test_lf_cny_is_versioned_and_does_not_relabel_legacy_sources(metric_id):
    current = lf_governed_metric_by_id(metric_id)
    assert (current.definition_version, current.unit_code, current.unit_semantics_status) == (
        "v2",
        "CNY",
        "CONFIRMED",
    )
    assert current.availability == "production_ready" and current.limitation_codes == ()
    assert current.owner_decision_ref == "LF-SALES-CNY-2026-10-19"
    assert governed_metric_by_id(metric_id).unit_code == "UNCONFIRMED"
    assert lf_governed_metric_by_id(metric_id, definition_version="v1") == governed_metric_by_id(
        metric_id
    )
    validate_governed_metric_registry_closure()
    with pytest.raises(KeyError):
        lf_governed_metric_by_id(metric_id, definition_version="v99")


@pytest.mark.parametrize(
    "query",
    ("生成2025年6月销售月报", "生成2025年第三季度销售报告"),
)
@pytest.mark.parametrize(
    ("metric_id", "version", "unit"),
    (
        ("sales_amount_total", "v2", "CNY"),
        ("sales_actual_payable_total", "v2", "CNY"),
        ("sales_order_count", "v1", "count"),
    ),
)
def test_new_standard_report_compiles_current_lf_metric_definition(
    monkeypatch, query, metric_id, version, unit
):
    from app.application.reporting.governed_standard_report_coordinator import (
        _metric_sources,
        _SALES_QUERY_IDS,
    )
    from app.application.execution.standard_sales_report_plan_compiler import (
        compile_standard_sales_report_plan,
    )
    from app.domain.reporting.request_plan_v2 import period_policy_v2
    from app.tests.test_governed_analytics_execution_v2 import _fixture
    from app.tests.test_sales_report_interaction_v1 import _compilation_v2

    _, report_plan = _compilation_v2(monkeypatch, query)
    closures = []
    for query_id in _SALES_QUERY_IDS:
        _, closure, grant, _, runtime, row_refs, field_refs, _ = _fixture(
            monkeypatch, query_id, report_authorized=True
        )
        closures.append(closure)
    sources, catalog = _metric_sources(
        request_plan=report_plan,
        closures=tuple(closures),
        grant=grant,
        query_ids=_SALES_QUERY_IDS,
    )
    compilation = compile_standard_sales_report_plan(
        report_request_plan=report_plan,
        period_policy=period_policy_v2(report_plan.request),
        catalog=catalog,
        metric_sources=sources,
        grant=grant,
        runtime_lineage=runtime,
        row_policy_refs=row_refs,
        field_policy_refs=field_refs,
    )
    inputs = [item for item in compilation.inputs if item.query_spec.metric_ids == (metric_id,)]
    assert {"primary", "previous_period"}.issubset(
        item.report_window.window_role for item in inputs
    )
    for item in inputs:
        definition = item.semantic_closure.metric_definitions[0]
        assert (definition.definition_version, definition.unit_code) == (version, unit)
        assert item.analysis_directive.metric_refs[0].definition_version == version
        assert item.query_spec.metric_refs[0].definition_version == version


@pytest.mark.parametrize("metric_id", ["sales_amount_total", "sales_actual_payable_total"])
def test_cny_survives_execution_evidence_analysis_and_delivery(monkeypatch, metric_id):
    from app.application.execution.governed_analytics_execution_v2 import (
        compile_governed_lf_analytics_execution_v2,
    )
    from app.tests.test_governed_analytics_execution_v2 import _fixture, _ref
    from app.tests.test_governed_evidence_pipeline_input_v2 import _batch, _run
    from app.tests.test_governed_sales_analysis import _coordinator
    from app.application.delivery.governed_sales_delivery import GovernedSalesDeliveryCoordinator
    from app.domain.agent_run.delivery_v1 import DeliveryRequestV1
    from app.domain.agent_run.execution_result import RequirementBinding
    from app.domain.agent_run.execution_result_v2 import summarize_content_v2
    from app.domain.analytics.semantic_refs import MetricRefV2

    from app.application.data_services.lf_analytics_request import select_lf_metric_request

    query_id = select_lf_metric_request(metric_id).query_id
    catalog, closure, grant, directive, runtime, row_refs, field_refs, policies = _fixture(
        monkeypatch, query_id
    )
    directive = directive.model_copy(
        update={"metric_refs": (MetricRefV2(metric_id=metric_id, definition_version="v2"),)}
    )
    typed, plan = compile_governed_lf_analytics_execution_v2(
        execution_input_id=f"cny:{metric_id}",
        catalog=catalog,
        query_id=query_id,
        closure=closure,
        grant=grant,
        query_envelope_ref=_ref(grant.request_id, "structured-data-query-envelope.v1", "c"),
        route_plan_ref=_ref("cny-route", "route-plan.v1", "d"),
        directive=directive,
        runtime_lineage=runtime,
        row_policy_refs=row_refs,
        field_policy_refs=field_refs,
        resolved_policies=policies,
        period_start=date(2024, 1, 1),
        period_end_exclusive=date(2024, 3, 1),
    )
    batch = _batch(typed, plan, month_count=2)
    envelope = batch.results[0].model_copy(
        update={
            "requirement_bindings": (
                RequirementBinding(
                    requirement_id=plan.nodes[0].requirement_ids[0],
                    evidence_kind="analytics_observation",
                    subject_refs=directive.subject_refs,
                ),
            )
        }
    )
    batch = batch.model_copy(
        update={"results": (envelope,), "content_summary": summarize_content_v2((envelope,))}
    )
    evidence = _run(typed, plan, batch)
    coordinator, _ = _coordinator()
    output = coordinator.analyze(
        evidence.analysis_input,
        produced_at=evidence.analysis_input.handoff_at,
        monthly_summary=True,
    )
    assert output.verified_snapshot.calculations[0].result_decimal == Decimal(3)
    assert output.verified_snapshot.calculations[0].unit == "CNY"
    assert not any(item.code == "SOURCE_CURRENCY_UNCONFIRMED" for item in output.limitations)
    request = DeliveryRequestV1(
        delivery_request_id="cny-delivery",
        request_ref=output.request_ref,
        surface="chat",
        format="view_model",
        detail_level="standard",
        locale="zh-CN",
        timezone="Asia/Shanghai",
        requested_at=output.produced_at,
    )
    _, answer, _ = GovernedSalesDeliveryCoordinator().deliver(
        output,
        delivery_request=request,
        citation_catalog=evidence.citation_catalog,
        analysis_directive=directive,
        frozen_at=output.produced_at,
    )
    grid = next(block for block in answer.blocks if block.kind == "metric_grid")
    assert grid.items[0].formatted_value == "3 CNY"
    assert all(item.unit in {"CNY", "percent"} for item in grid.items)
    chart = next(block for block in answer.blocks if block.kind == "chart")
    assert chart.unit == "CNY"
    from app.domain.agent_run.answer_view_model_v2 import _validate_chart_projection
    from app.domain.agent_run.delivery_v2 import DeliveryContentInventoryV2

    table = next(block for block in answer.blocks if block.kind == "data_table")
    inventory = DeliveryContentInventoryV2.from_sources(
        snapshot=output.verified_snapshot,
        analysis_output=output,
        citation_catalog=evidence.citation_catalog,
    )
    with pytest.raises(ValueError, match="chart unit"):
        _validate_chart_projection(
            chart.model_copy(update={"unit": "USD"}),
            table,
            {view.data_view_id: view for view in output.verified_data_views},
            inventory,
        )
