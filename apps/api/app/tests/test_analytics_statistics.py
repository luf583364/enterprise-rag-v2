from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from app.domain.analytics.planner import AnalyticsPlanner, AnalyticsQueryPlan
from app.domain.analytics.query_builder import build_analytics_query
from app.domain.analytics.statistical import analyze_rows
from app.domain.analytics.time_model import TimeRange

SHANGHAI_TZ = timezone(timedelta(hours=8), name="Asia/Shanghai")
SOURCE_CUTOFF = datetime(2020, 4, 2, 23, 59, 59, tzinfo=SHANGHAI_TZ)


def _execute(plan: AnalyticsQueryPlan, database_path: Path):
    query = build_analytics_query(plan)
    uri = f"file:{database_path.as_posix()}?mode=ro"
    with sqlite3.connect(uri, uri=True) as connection:
        rows = [list(row) for row in connection.execute(query.sql, query.params)]
    return analyze_rows(
        plan,
        columns=query.columns,
        rows=rows,
        source_query_id=query.query_id,
        generated_at=datetime(2026, 7, 15, tzinfo=SHANGHAI_TZ),
        data_as_of=SOURCE_CUTOFF,
    )


def _planned(question: str) -> AnalyticsQueryPlan:
    decision = AnalyticsPlanner(
        reference_date=date(2020, 4, 2), environment="validation_snapshot"
    ).decide(question, role="admin")
    assert decision.plan is not None
    return decision.plan


def test_lf_ceshi_total_metrics_match_direct_sql_truth(lf_ceshi_database_path: Path):
    result = _execute(
        _planned("分析2020年销售额、订单数和平均订单金额"),
        lf_ceshi_database_path,
    )
    actual = {item["metric_id"]: str(item["value"]) for item in result.kpis}

    assert actual == {
        "sales_amount_total": "182188180.00",
        "order_count": "847",
        "avg_order_value": "215098.21",
    }
    assert result.row_count == 847
    assert result.data_as_of == SOURCE_CUTOFF


def test_explicit_year_comparison_has_deterministic_delta_and_percent(
    lf_ceshi_database_path: Path,
):
    result = _execute(
        _planned("对比2018年和2019年销售额、订单数"),
        lf_ceshi_database_path,
    )
    actual = {item["metric_id"]: item for item in result.kpis}

    assert actual["sales_amount_total"] == {
        "metric_id": "sales_amount_total",
        "value": Decimal("2299145758.00"),
        "previous_value": Decimal("1424450102.00"),
        "delta": Decimal("874695656.00"),
        "delta_pct": Decimal("61.41"),
    }
    assert actual["order_count"] == {
        "metric_id": "order_count",
        "value": Decimal("8241"),
        "previous_value": Decimal("4647"),
        "delta": Decimal("3594"),
        "delta_pct": Decimal("77.34"),
    }


def test_yoy_and_mom_use_the_same_calendar_aligned_comparison_path(
    lf_ceshi_database_path: Path,
):
    yoy = _execute(_planned("2020年1月销售额同比"), lf_ceshi_database_path)
    mom = _execute(_planned("2020年2月销售额环比"), lf_ceshi_database_path)

    assert yoy.kpis[0]["previous_value"] == Decimal("158957900.00")
    assert yoy.kpis[0]["delta"] == Decimal("-52228190.00")
    assert yoy.kpis[0]["delta_pct"] == Decimal("-32.86")
    assert mom.kpis[0]["previous_value"] == Decimal("106729710.00")
    assert mom.kpis[0]["delta"] == Decimal("-51765050.00")
    assert mom.kpis[0]["delta_pct"] == Decimal("-48.50")


def test_trend_respects_requested_month_and_quarter_granularity(
    lf_ceshi_database_path: Path,
):
    monthly_plan = _planned("2019年每月销售额和订单数趋势")
    quarterly_plan = _planned("2019年各季度销售额和订单数走势")
    monthly = _execute(monthly_plan, lf_ceshi_database_path)
    quarterly = _execute(quarterly_plan, lf_ceshi_database_path)

    assert monthly.tables[0]["columns"] == ["period", "sales_amount_total", "order_count"]
    assert monthly.tables[0]["rows"][0] == [
        "2019-01",
        Decimal("158957900.00"),
        Decimal("563"),
    ]
    assert len(monthly.tables[0]["rows"]) == 12
    assert quarterly.tables[0]["rows"] == [
        ["2019-Q1", Decimal("506834570.00"), Decimal("1830")],
        ["2019-Q2", Decimal("737429360.00"), Decimal("2605")],
        ["2019-Q3", Decimal("524303148.00"), Decimal("1756")],
        ["2019-Q4", Decimal("530578680.00"), Decimal("2050")],
    ]


def test_empty_derived_metric_is_null_not_a_fake_zero(lf_ceshi_database_path: Path):
    plan = AnalyticsQueryPlan(
        plan_id="no-data",
        analysis_type="total",
        metric_ids=["sales_amount_total", "order_count", "avg_order_value"],
        time_range=TimeRange(period_type="year", start=date(2022, 1, 1), end=date(2022, 12, 31)),
        requested_by_role="admin",
    )
    result = _execute(plan, lf_ceshi_database_path)
    actual = {item["metric_id"]: item["value"] for item in result.kpis}

    assert actual == {
        "sales_amount_total": Decimal("0.00"),
        "order_count": Decimal("0"),
        "avg_order_value": None,
    }
    assert result.row_count == 0


def test_missing_time_bucket_is_null_while_real_zero_remains_zero():
    plan = AnalyticsQueryPlan(
        plan_id="missing-bucket",
        analysis_type="trend",
        metric_ids=["sales_amount_total"],
        dimension_ids=["time"],
        granularity="month",
        time_range=TimeRange(period_type="custom", start=date(2020, 1, 1), end=date(2020, 3, 31)),
        requested_by_role="admin",
    )
    result = analyze_rows(
        plan,
        columns=[
            "sale_date",
            "order_id",
            "sales_amount",
            "order_status",
            "currency",
            "company_id",
        ],
        rows=[
            ["2020-01-02", "A", "0.00", "completed", "CNY", "C1"],
            ["2020-03-02", "B", "10.00", "completed", "CNY", "C1"],
        ],
        source_query_id="synthetic-gap",
        generated_at=datetime(2020, 3, 31, tzinfo=SHANGHAI_TZ),
        data_as_of=datetime(2020, 3, 31, tzinfo=SHANGHAI_TZ),
    )

    assert result.tables[0]["rows"] == [
        ["2020-01", Decimal("0.00")],
        ["2020-02", None],
        ["2020-03", Decimal("10.00")],
    ]
    assert result.narrative_facts["missing_time_buckets"] == 1
    assert result.narrative_facts["result_state"] == "ok"
