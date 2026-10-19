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


@pytest.mark.parametrize("metric_id", ["sales_amount_total", "sales_actual_payable_total"])
def test_cny_survives_execution_evidence_analysis_and_delivery(monkeypatch, metric_id):
    from app.application.governed_analytics_execution_v2 import (
        compile_governed_lf_analytics_execution_v2,
    )
    from app.tests.test_governed_analytics_execution_v2 import _fixture, _ref
    from app.tests.test_governed_evidence_pipeline_input_v2 import _batch, _run
    from app.tests.test_governed_sales_analysis import _coordinator
    from app.application.governed_sales_delivery import GovernedSalesDeliveryCoordinator
    from app.domain.agent_run.delivery_v1 import DeliveryRequestV1
    from app.domain.agent_run.execution_result import RequirementBinding
    from app.domain.agent_run.execution_result_v2 import summarize_content_v2
    from app.domain.analytics.semantic_refs import MetricRefV2

    from app.application.lf_analytics_request import select_lf_metric_request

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
