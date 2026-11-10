import asyncio
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.application.analysis.governed_sales_analysis import with_monthly_summary
from app.domain.analytics.monthly_summary import monthly_statistics
from app.domain.agent_run.claims_v3 import VerifiedAnalysisSnapshotV3
from app.domain.agent_run.analysis_output_v2 import AnalysisOutputEnvelopeV2
from app.application.delivery.governed_sales_delivery import GovernedSalesDeliveryCoordinator
from app.tests.test_governed_period_sum_downstream import _case


@pytest.mark.parametrize(
    "baseline,current,rate", [("0", "2", None), ("-1", "2", None), ("2", "1", "-50.0000")]
)
def test_calendar_halves_preserve_zero_negative_and_signed_rates(baseline, current, rate):
    from app.domain.analytics.monthly_summary import calendar_half_statistics

    points = tuple(
        (date(2024, month, 1), Decimal(baseline if month <= 6 else current))
        for month in range(1, 13)
    )
    values = {
        item.formula_id: item.value for item in calendar_half_statistics(points, unit="count")
    }
    assert values["calendar_half.baseline"] == Decimal(baseline) * 6
    assert values["calendar_half.current"] == Decimal(current) * 6
    assert values.get("calendar_half.rate") == (Decimal(rate) if rate else None)
    with pytest.raises(ValueError, match="twelve complete"):
        calendar_half_statistics(points[:6], unit="count")


VALUES = (
    "1418332346",
    "914421936",
    "994068490",
    "967212548.25",
    "1239708177",
    "1133068677.5",
    "1585355492.25",
    "1330971801.5",
    "1431684817",
    "921304711",
    "1110489140",
    "1158161307.25",
)


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("structured", [False, True])
@pytest.mark.parametrize(
    "metric",
    [
        "sales_order_count",
        "sales_amount_total",
        "sales_actual_payable_total",
        "shipment_count",
        "delivery_quantity_total",
    ],
)
def test_shared_analysis_node_only_requests_sales_summary(monkeypatch, enabled, structured, metric):
    from app.application.orchestration import governed_analytics_five_layer_nodes_v4 as nodes

    analysis_input = SimpleNamespace(
        handoff_at=1, directive=SimpleNamespace(metric_refs=[SimpleNamespace(metric_id=metric)])
    )
    monkeypatch.setattr(nodes, "_resolve", lambda *_: analysis_input)
    calls = []

    class ReachedAnalysis(Exception):
        pass

    class Coordinator:
        def analyze(self, value, **kwargs):
            assert value is analysis_input
            calls.append(kwargs)
            raise ReachedAnalysis

    state = SimpleNamespace(
        lifecycle="analyzing",
        updated_at=1,
        analysis_input_ref=None,
        query_envelope_ref=SimpleNamespace(
            artifact_schema_version="structured-data-query-envelope.v1"
            if structured
            else "query-envelope.v1"
        ),
    )
    node = nodes.GovernedAnalyticsAnalysisNodeV4(
        coordinator=Coordinator(), monthly_summary_enabled=enabled
    )
    with pytest.raises(ReachedAnalysis):
        asyncio.run(node.run(state, None, cancellation=None))
    assert calls == [
        {
            "produced_at": 1,
            **({"monthly_summary": True} if enabled and metric.startswith("sales_") else {}),
        }
    ]


def test_approved_twelve_month_example_uses_exact_decimals_and_comparable_windows():
    points = tuple((date(2025, index + 1, 1), Decimal(value)) for index, value in enumerate(VALUES))
    stats = {
        item.formula_id.removeprefix("monthly_summary."): item
        for item in monthly_statistics(points, unit=None)
    }
    assert stats["mean"].value == Decimal("1183731620.3125")
    assert stats["peak"].value == Decimal(VALUES[6]) and stats["peak"].period == "2025-07"
    assert stats["low"].value == Decimal(VALUES[1])
    assert stats["half_change"].value == Decimal("13.0670")
    assert stats["quarter.2025-Q4"].value == Decimal("3189955158.25")
    assert stats["quarter_change.2025-Q4"].value == Decimal("-26.6342")
    assert stats["largest_decline.2025-10"].period == "2025-10 较 2025-09"
    assert all(item.unit in {None, "percent"} for item in stats.values())


def test_single_month_zero_baseline_ties_and_incomplete_quarters_are_explicit():
    one = monthly_statistics(((date(2025, 2, 1), Decimal("9007199254740993.0100")),), unit=None)
    assert one[1].value == Decimal("9007199254740993.0100")
    assert not any("change" in item.formula_id or "quarter." in item.formula_id for item in one)
    zero = monthly_statistics(
        ((date(2025, 1, 1), Decimal(0)), (date(2025, 2, 1), Decimal(0))), unit="count"
    )
    assert not any(item.unit == "percent" for item in zero)
    assert next(item for item in zero if item.formula_id.endswith("peak")).period == "2025-01"
    odd = monthly_statistics(
        tuple((date(2025, month, 1), Decimal(month)) for month in (2, 3, 4)), unit=None
    )
    assert next(item for item in odd if item.formula_id.endswith("half_change")).period.endswith(
        "（所选月份数为奇数）"
    )
    assert not any("quarter." in item.formula_id for item in odd)


@pytest.mark.parametrize(
    "points",
    [
        (),
        ((date(2025, 1, 1), Decimal(1)), (date(2025, 3, 1), Decimal(2))),
        ((date(2025, 1, 1), 1.1),),
    ],
)
def test_missing_months_and_non_decimal_sources_cannot_generate_summary(points):
    with pytest.raises(ValueError):
        monthly_statistics(points, unit=None)


def test_summary_round_trips_through_snapshot_delivery_and_answer_contracts():
    source, output, catalog, request = _case()
    snapshot = with_monthly_summary(source)
    assert with_monthly_summary(source).content_hash == snapshot.content_hash
    assert VerifiedAnalysisSnapshotV3.model_validate(snapshot.model_dump(mode="json")) == snapshot
    output = AnalysisOutputEnvelopeV2.create_from_verified_snapshot(
        verified_snapshot=snapshot,
        analysis_output_id="bi-summary-output",
        outcome=output.outcome,
        limitations=output.limitations,
        reason_codes=output.reason_codes,
        produced_at=output.produced_at,
    )
    result, answer, report = GovernedSalesDeliveryCoordinator().deliver(
        output,
        delivery_request=request,
        citation_catalog=catalog,
        analysis_directive=snapshot.analysis_input.directive,
        frozen_at=output.produced_at,
    )
    assert report.answer_view == answer
    narrative = next(block for block in answer.blocks if block.kind == "summary")
    assert "合计为" in narrative.body
    assert "读图时" not in narrative.body
    assert narrative.binding.calculation_ids == tuple(
        item.calculation_id for item in snapshot.calculations
    )
    from app.domain.agent_run.answer_view_model_v2 import AnswerViewModelV2

    for changed in (
        narrative.model_copy(update={"body": narrative.body + "市场需求强劲导致增长。"}),
        narrative.model_copy(update={"citation_ids": ()}),
    ):
        with pytest.raises(ValueError):
            AnswerViewModelV2.create_from_plan(
                view_model_id="tampered-summary",
                delivery_plan=result.plan,
                content_inventory=result.plan.content_inventory,
                analysis_output=output,
                verified_snapshot=snapshot,
                citation_catalog=catalog,
                status=answer.status,
                blocks=(changed, *answer.blocks[1:]),
                reason_codes=answer.reason_codes,
                created_at=answer.created_at,
            )
    items = next(block for block in answer.blocks if block.kind == "metric_grid").items
    assert (
        next(item for item in items if item.metric_id == "monthly_summary.mean").formatted_value
        == "2.0000 count"
    )


def test_adaptive_metric_cards_bind_verified_data_views_without_recalculating():
    from app.application.analysis.governed_sales_analysis import _build_calculation_metric_views
    from app.domain.agent_run.answer_view_model_v2 import AnswerViewModelV2

    source, original, catalog, request = _case()
    snapshot = with_monthly_summary(source)
    views = _build_calculation_metric_views(snapshot)
    output = AnalysisOutputEnvelopeV2.create_from_verified_snapshot(
        verified_snapshot=snapshot,
        analysis_output_id="adaptive-metrics",
        outcome=original.outcome,
        limitations=original.limitations,
        reason_codes=original.reason_codes,
        produced_at=original.produced_at,
        verified_data_views=views,
    )
    assert len(views) == len(snapshot.calculations)
    assert [view.rows[0].cells[0].value for view in views] == [
        item.result_decimal for item in snapshot.calculations
    ]
    result, answer, _ = GovernedSalesDeliveryCoordinator(compose_chat=True).deliver(
        output,
        delivery_request=request.model_copy(update={"surface": "chat"}),
        citation_catalog=catalog,
        analysis_directive=snapshot.analysis_input.directive,
        frozen_at=output.produced_at,
    )
    grids = [block for block in answer.blocks if block.kind == "metric_grid"]
    assert len(grids[0].items) == 1  # The fixture requests a direct answer.
    assert grids[0].label == "delivery.metrics.primary"
    assert all(block.visibility == "details" for block in grids[1:])
    assert not any(block.kind in {"chart", "data_table"} for block in answer.blocks)
    assert all(block.binding.data_view_ids for block in grids)
    broken = grids[0].model_copy(
        update={
            "binding": grids[0].binding.model_copy(
                update={"data_view_ids": (views[-1].data_view_id,)}
            )
        }
    )
    metric_index = next(
        index for index, item in enumerate(answer.blocks) if item.kind == "metric_grid"
    )
    altered_sections = tuple(
        item.model_copy(update={"binding": broken.binding}) if index == metric_index else item
        for index, item in enumerate(result.plan.sections)
    )
    with pytest.raises(ValueError, match="DataView"):
        AnswerViewModelV2.create_from_plan(
            view_model_id="tampered-metric-view",
            delivery_plan=result.plan.model_copy(update={"sections": altered_sections}),
            content_inventory=result.plan.content_inventory,
            analysis_output=output,
            verified_snapshot=snapshot,
            citation_catalog=catalog,
            status=answer.status,
            blocks=tuple(
                broken if index == metric_index else item
                for index, item in enumerate(answer.blocks)
            ),
            reason_codes=answer.reason_codes,
            created_at=answer.created_at,
        )


def test_twelve_month_evidence_runs_through_actual_analysis_and_delivery_with_rollback(monkeypatch):
    from app.tests.test_governed_evidence_pipeline_input_v2 import _compiled, _batch, _run
    from app.tests.test_governed_sales_analysis import _coordinator
    from app.domain.agent_run.delivery_v1 import DeliveryRequestV1

    typed, plan = _compiled(monkeypatch)
    evidence = _run(typed, plan, _batch(typed, plan, month_count=12))
    coordinator, _ = _coordinator()
    original = coordinator.analyze(
        evidence.analysis_input, produced_at=evidence.analysis_input.handoff_at
    )
    output = coordinator.analyze(
        evidence.analysis_input,
        produced_at=evidence.analysis_input.handoff_at,
        monthly_summary=True,
    )
    assert len(original.verified_snapshot.calculations) == 1
    assert len(original.verified_data_views[0].rows) == 12
    assert output.verified_data_views[0].rows == original.verified_data_views[0].rows
    assert output.verified_data_views[0].columns == original.verified_data_views[0].columns
    values = {
        item.formula_id: item.result_decimal for item in output.verified_snapshot.calculations
    }
    assert values["sales_order_count"] == Decimal(78)
    assert values["monthly_summary.mean"] == Decimal("6.5000")
    assert values["monthly_summary.half_change"] == Decimal("171.4286")
    request = DeliveryRequestV1(
        delivery_request_id="bi-real-chain",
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
        analysis_directive=evidence.analysis_input.directive,
        frozen_at=output.produced_at,
    )
    assert len(next(block for block in answer.blocks if block.kind == "chart").categories) == 12
    assert len(next(block for block in answer.blocks if block.kind == "data_table").rows) == 12


@pytest.mark.parametrize(
    "change",
    [
        {"result_decimal": Decimal("123")},
        {"unit": "USD"},
        {"formula_id": "monthly_summary.unknown"},
        {"input_evidence_ids": ("other-source",)},
    ],
)
def test_summary_fails_closed_on_tampered_result_unit_formula_or_evidence(change):
    source, *_ = _case()
    snapshot = with_monthly_summary(source)
    payload = snapshot.model_dump(mode="python", exclude={"schema_version", "content_hash"})
    payload["calculations"] = (
        *snapshot.calculations[:-1],
        snapshot.calculations[-1].model_copy(update=change),
    )
    with pytest.raises(ValueError):
        VerifiedAnalysisSnapshotV3.create(**payload)


@pytest.mark.parametrize(
    "enabled,schema,expected",
    [
        (False, "structured-data-query-envelope.v1", False),
        (True, "structured-data-query-envelope.v1", True),
        (True, "query-envelope.v1", True),
        (True, "query-envelope.v3", True),
        (True, "query-envelope.v2", False),
    ],
)
def test_runtime_flag_only_extends_structured_bi_queries(monkeypatch, enabled, schema, expected):
    from app.application.orchestration import governed_analytics_five_layer_nodes_v4 as nodes

    source, *_ = _case()
    observed = []

    class Reached(Exception):
        pass

    class Coordinator:
        def analyze(self, value, **kwargs):
            observed.append(kwargs)
            raise Reached

    monkeypatch.setattr(nodes, "_resolve", lambda *args: source.analysis_input)
    state = SimpleNamespace(
        lifecycle="analyzing",
        analysis_input_ref=None,
        updated_at=source.analysis_input.handoff_at,
        query_envelope_ref=SimpleNamespace(artifact_schema_version=schema),
    )
    with pytest.raises(Reached):
        asyncio.run(
            nodes.GovernedAnalyticsAnalysisNodeV4(
                coordinator=Coordinator(), monthly_summary_enabled=enabled
            ).run(state, None, cancellation=None)
        )
    assert observed[0].get("monthly_summary", False) is expected
