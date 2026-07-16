from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.domain.analytics.planner import AnalysisType, AnalyticsQueryPlan
from app.domain.analytics.presentation import build_presentation
from app.domain.analytics.statistical import ChartPayload, StructuredAnalysisResult
from app.domain.analytics.time_model import ComparisonType, TimeGranularity, TimeRange


def _plan(
    analysis_type: AnalysisType,
    *,
    comparison: ComparisonType = ComparisonType.none,
) -> AnalyticsQueryPlan:
    return AnalyticsQueryPlan(
        plan_id=f"plan-{analysis_type.value}",
        analysis_type=analysis_type,
        metric_ids=["sales_amount_total"],
        dimension_ids=["time"] if analysis_type == AnalysisType.trend else [],
        time_range=TimeRange(
            period_type="year",
            start=date(2020, 1, 1),
            end=date(2020, 12, 31),
            timezone="Asia/Shanghai",
        ),
        comparison=comparison,
        comparison_time_range=(
            TimeRange(
                period_type="year",
                start=date(2019, 1, 1),
                end=date(2019, 12, 31),
                timezone="Asia/Shanghai",
            )
            if comparison == ComparisonType.explicit_period
            else None
        ),
        granularity=TimeGranularity.month if analysis_type == AnalysisType.trend else None,
        requested_by_role="admin",
    )


def _result(
    *,
    chart_type: str = "table",
    row_count: int = 4,
    table_rows: list[list[object]] | None = None,
) -> StructuredAnalysisResult:
    return StructuredAnalysisResult(
        plan_id="plan",
        generated_at=datetime(2020, 12, 31, tzinfo=timezone.utc),
        data_as_of=datetime(2020, 12, 31, tzinfo=timezone.utc),
        kpis=[{"metric_id": "sales_amount_total", "value": Decimal("10.00")}],
        charts=[ChartPayload(chart_type=chart_type, series=[])],
        tables=[
            {
                "columns": ["period", "sales_amount_total"],
                "rows": (
                    table_rows
                    if table_rows is not None
                    else [["2020", Decimal("10.00")], ["2021", Decimal("12.00")]]
                ),
            }
        ],
        row_count=row_count,
        source_query_ids=["query-1"],
        narrative_facts={},
    )


@pytest.mark.parametrize(
    ("analysis_type", "chart_type", "template", "primary_chart"),
    [
        (AnalysisType.total, "table", "summary", "none"),
        (AnalysisType.trend, "line", "trend", "line"),
        (AnalysisType.ranking, "bar", "ranking", "bar"),
        (AnalysisType.distribution, "pie", "distribution", "pie"),
        (AnalysisType.contribution, "pie", "distribution", "pie"),
        (AnalysisType.listing, "table", "listing", "none"),
    ],
)
def test_build_presentation_uses_result_shape(
    analysis_type: AnalysisType,
    chart_type: str,
    template: str,
    primary_chart: str,
) -> None:
    spec = build_presentation(_plan(analysis_type), _result(chart_type=chart_type))

    assert spec.template == template
    assert spec.primary_chart == primary_chart
    assert spec.primary_table_index == 0


def test_large_distribution_uses_bar_instead_of_dense_pie() -> None:
    rows = [[f"group-{index}", Decimal(index)] for index in range(10)]

    spec = build_presentation(
        _plan(AnalysisType.distribution),
        _result(chart_type="pie", table_rows=rows),
    )

    assert spec.primary_chart == "bar"


def test_explicit_comparison_has_two_range_labels() -> None:
    spec = build_presentation(
        _plan(AnalysisType.total, comparison=ComparisonType.explicit_period),
        _result(),
    )

    assert spec.template == "comparison"
    assert spec.primary_chart == "comparison_bar"
    assert spec.comparison_labels == [
        "2019-01-01 至 2019-12-31",
        "2020-01-01 至 2020-12-31",
    ]


def test_empty_result_is_distinct_from_zero_value() -> None:
    spec = build_presentation(_plan(AnalysisType.total), _result(row_count=0))

    assert spec.template == "empty"
    assert spec.primary_chart == "none"
    assert spec.show_kpis is False
