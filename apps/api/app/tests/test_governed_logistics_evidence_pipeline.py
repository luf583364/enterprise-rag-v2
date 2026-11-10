from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from app.application.evidence import governed_logistics_evidence_pipeline as logistics
from app.domain.agent_run.analysis import AnalysisBudget
from app.tests.test_governed_sales_evidence_pipeline import LF_NOW, _standard_batch
from app.tests.test_standard_logistics_report_plan_compiler import (
    _logistics_report_compilation,
)


def test_logistics_evidence_wrapper_binds_only_the_two_approved_core_metrics(
    monkeypatch,
) -> None:
    captured = {}
    expected = SimpleNamespace(metric_results=())

    def _shared(**kwargs):
        captured.update(kwargs)
        return expected

    monkeypatch.setattr(logistics, "build_governed_standard_evidence_pipelines", _shared)
    result = logistics.build_governed_standard_logistics_evidence_pipelines(
        pipeline_id="pipeline:logistics",
        execution_batch=object(),
        execution_inputs=(),
        execution_plan=object(),
        analysis_budget=object(),
        coordinated_at=object(),
    )

    assert result is expected
    assert captured["core_metric_ids"] == (
        "shipment_count",
        "delivery_quantity_total",
    )


def _result(compilation):
    return logistics.build_governed_standard_logistics_evidence_pipelines(
        pipeline_id="pipeline:standard-logistics",
        execution_batch=_standard_batch(compilation),
        execution_inputs=compilation.inputs,
        execution_plan=compilation.plan,
        analysis_budget=AnalysisBudget(
            max_claims=64,
            max_comparison_cells=128,
            max_output_tokens=4_096,
            max_duration_ms=5_000,
        ),
        coordinated_at=LF_NOW + timedelta(seconds=11),
    )


@pytest.mark.parametrize(
    ("granularity", "exact_date"),
    (
        ("day", date(2025, 1, 2)),
        ("week", date(2025, 1, 6)),
        ("month", date(2025, 1, 1)),
    ),
)
def test_logistics_evidence_closes_two_core_metrics_for_day_week_month(
    monkeypatch,
    granularity,
    exact_date,
) -> None:
    compilation, _ = _logistics_report_compilation(monkeypatch, granularity, exact_date)
    result = _result(compilation)

    assert {
        item.analysis_input.directive.metric_refs[0].metric_id for item in result.metric_results
    } == {"shipment_count", "delivery_quantity_total"}
    assert all(
        evidence.candidate.content.observation.report_window.period_type == granularity
        for item in result.metric_results
        for evidence in item.evidence_bundle.items
    )


def test_logistics_evidence_fails_closed_for_missing_core_metric(monkeypatch) -> None:
    compilation, _ = _logistics_report_compilation(monkeypatch, "day", date(2025, 1, 2))

    with pytest.raises(ValueError, match="complete compiled DAG"):
        logistics.build_governed_standard_logistics_evidence_pipelines(
            pipeline_id="pipeline:standard-logistics-missing-core",
            execution_batch=_standard_batch(compilation),
            execution_inputs=compilation.inputs[:-1],
            execution_plan=compilation.plan,
            analysis_budget=AnalysisBudget(
                max_claims=64,
                max_comparison_cells=128,
                max_output_tokens=4_096,
                max_duration_ms=5_000,
            ),
            coordinated_at=LF_NOW + timedelta(seconds=11),
        )


def test_logistics_missing_optional_trend_and_yoy_is_typed_limited(monkeypatch) -> None:
    compilation, _ = _logistics_report_compilation(
        monkeypatch,
        "month",
        date(2024, 5, 1),
    )
    result = _result(compilation)

    assert tuple(item.section_id for item in result.omitted_sections) == (
        "trend",
        "year_over_year",
    )
    assert all(item.analysis_input.handoff_mode == "limited" for item in result.metric_results)
