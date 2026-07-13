from __future__ import annotations

import sqlite3
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from app.domain.analytics.planner import (
    AnalyticsQueryPlan,
    comparison_time_range,
)
from app.domain.analytics.query_builder import build_analytics_query
from app.domain.analytics.statistical import analyze_rows
from app.domain.analytics.time_model import TimeRange
from scripts.seed_sales_smoke_db import seed_sales_smoke_db


def _plan(**updates) -> AnalyticsQueryPlan:
    payload = {
        "plan_id": "statistics-test",
        "analysis_type": "total",
        "metric_ids": ["sales_amount_total"],
        "dimension_ids": [],
        "time_range": TimeRange(
            period_type="month", start=date(2025, 12, 1), end=date(2025, 12, 31)
        ),
        "comparison": "none",
        "requested_by_role": "admin",
    }
    payload.update(updates)
    return AnalyticsQueryPlan.model_validate(payload)


def _run(tmp_path: Path, plan: AnalyticsQueryPlan):
    database_path = tmp_path / "sales_smoke.db"
    seed_sales_smoke_db(database_path)
    query = build_analytics_query(plan)
    with sqlite3.connect(database_path) as connection:
        rows = [list(row) for row in connection.execute(query.sql, query.params)]
    fixed_time = datetime(2025, 12, 31, 12, 0, tzinfo=timezone.utc)
    return analyze_rows(
        plan,
        columns=query.columns,
        rows=rows,
        source_query_id=query.query_id,
        generated_at=fixed_time,
        data_as_of=fixed_time,
    )


def test_yoy_mom_and_derived_average_order_value_are_decimal(tmp_path: Path):
    yoy = _run(tmp_path, _plan(comparison="yoy"))
    mom = _run(tmp_path, _plan(comparison="mom"))
    average = _run(tmp_path, _plan(metric_ids=["avg_order_value"]))

    assert yoy.kpis[0]["value"] == Decimal("33775.89")
    assert yoy.kpis[0]["delta_pct"] == Decimal("8.16")
    assert mom.kpis[0]["delta_pct"] == Decimal("25.82")
    assert average.kpis[0]["value"] == Decimal("4825.13")
    assert average.model_dump(mode="json")["kpis"][0]["value"] == "4825.13"


def test_comparison_ranges_handle_month_end_leap_year_and_year_boundary():
    march = _plan(
        time_range=TimeRange(period_type="month", start=date(2024, 3, 1), end=date(2024, 3, 31)),
        comparison="mom",
    )
    leap_day = _plan(
        time_range=TimeRange(period_type="day", start=date(2024, 2, 29), end=date(2024, 2, 29)),
        comparison="yoy",
    )
    january = _plan(
        time_range=TimeRange(period_type="month", start=date(2025, 1, 1), end=date(2025, 1, 31)),
        comparison="mom",
    )

    assert comparison_time_range(march).model_dump()["end"] == date(2024, 2, 29)
    assert comparison_time_range(leap_day).model_dump()["start"] == date(2023, 2, 28)
    assert comparison_time_range(january).model_dump()["start"] == date(2024, 12, 1)


def test_top_n_sorting_and_regional_share_are_stable(tmp_path: Path):
    top = _run(
        tmp_path,
        _plan(
            analysis_type="ranking",
            dimension_ids=["customer"],
            top_n=10,
            time_range=TimeRange(
                period_type="custom", start=date(2024, 1, 1), end=date(2025, 12, 31)
            ),
        ),
    )
    distribution = _run(
        tmp_path,
        _plan(analysis_type="distribution", dimension_ids=["region"]),
    )

    assert top.tables[0]["rows"][0] == ["C010", "Customer 10", Decimal("35087.18")]
    assert len(top.tables[0]["rows"]) == 10
    assert [row[0] for row in distribution.tables[0]["rows"]] == [
        "East",
        "North",
        "South",
        "West",
    ]
    assert sum((row[-1] for row in distribution.tables[0]["rows"]), Decimal("0")) == Decimal(
        "100.00"
    )


def test_unknown_bucket_and_quantity_unit_semantics(tmp_path: Path):
    full_range = TimeRange(period_type="custom", start=date(2024, 1, 1), end=date(2025, 12, 31))
    unknown = _run(
        tmp_path,
        _plan(
            analysis_type="distribution",
            dimension_ids=["region"],
            time_range=full_range,
        ),
    )
    quantity = _run(
        tmp_path,
        _plan(
            analysis_type="distribution",
            metric_ids=["sales_quantity_total"],
            time_range=full_range,
        ),
    )

    unknown_row = next(row for row in unknown.tables[0]["rows"] if row[0] == "未知区域")
    assert unknown_row == ["未知区域", Decimal("8603.64"), Decimal("1.33")]
    assert quantity.tables[0]["rows"] == [
        ["piece", Decimal("1426.000")],
        ["ton", Decimal("2528.000")],
    ]
    assert quantity.narrative_facts["quantity_missing_unit_rows"] == 6

    with pytest.raises(ValueError, match="cross-unit"):
        _run(
            tmp_path,
            _plan(metric_ids=["sales_quantity_total"], time_range=full_range),
        )


def test_product_month_over_month_decline_uses_union_of_both_periods(tmp_path: Path):
    result = _run(
        tmp_path,
        _plan(
            analysis_type="ranking",
            dimension_ids=["product"],
            comparison="mom",
            top_n=1,
        ),
    )

    assert result.tables[0]["rows"] == [
        [
            "P300",
            "Resin A",
            Decimal("11448.28"),
            Decimal("0.00"),
            Decimal("-11448.28"),
        ]
    ]
