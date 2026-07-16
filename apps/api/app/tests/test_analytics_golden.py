from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from app.domain.analytics.planner import AnalyticsQueryPlan
from app.domain.analytics.query_builder import build_analytics_query
from app.domain.analytics.statistical import analyze_rows
from app.domain.analytics.time_model import TimeRange
from scripts.seed_sales_smoke_db import seed_sales_smoke_db

FIXTURE_PATH = (
    Path(__file__).resolve().parents[2]
    / "tests"
    / "fixtures"
    / "sales_smoke"
    / "golden_questions.json"
)
QUESTION_CASE_FIXTURE_PATH = (
    Path(__file__).resolve().parent / "fixtures" / "analytics_question_cases.json"
)
LF_CESHI_DATABASE_PATH = Path(__file__).resolve().parents[2] / "data" / "lf_ceshi_analytics.db"


def _plan(plan_id: str, **updates) -> AnalyticsQueryPlan:
    payload = {
        "plan_id": plan_id,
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


def _run(connection: sqlite3.Connection, plan: AnalyticsQueryPlan):
    query = build_analytics_query(plan)
    rows = [list(row) for row in connection.execute(query.sql, query.params)]
    timestamp = datetime(2025, 12, 31, 12, 0, tzinfo=timezone.utc)
    return analyze_rows(
        plan,
        columns=query.columns,
        rows=rows,
        source_query_id=query.query_id,
        generated_at=timestamp,
        data_as_of=timestamp,
    ).model_dump(mode="json")


def test_all_structured_analytics_results_match_batch2_sql_expected_facts(tmp_path: Path):
    database_path = tmp_path / "sales_smoke.db"
    seed_sales_smoke_db(database_path)
    fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    expected = {question["id"]: question["expected"] for question in fixture["golden_questions"]}
    full_range = TimeRange(period_type="custom", start=date(2024, 1, 1), end=date(2025, 12, 31))

    with sqlite3.connect(database_path) as connection:
        current_amount = _run(connection, _plan("current_amount"))
        current_count = _run(connection, _plan("current_count", metric_ids=["order_count"]))
        trend = _run(
            connection,
            _plan(
                "trend",
                analysis_type="trend",
                dimension_ids=["time"],
                time_range=TimeRange(
                    period_type="year",
                    start=date(2025, 1, 1),
                    end=date(2025, 12, 31),
                ),
            ),
        )
        yoy = _run(connection, _plan("yoy", comparison="yoy"))
        mom = _run(connection, _plan("mom", comparison="mom"))
        top_customers = _run(
            connection,
            _plan(
                "top_customers",
                analysis_type="ranking",
                dimension_ids=["customer"],
                time_range=full_range,
                top_n=10,
            ),
        )
        regional = _run(
            connection,
            _plan("regional", analysis_type="distribution", dimension_ids=["region"]),
        )
        product_decline = _run(
            connection,
            _plan(
                "product_decline",
                analysis_type="ranking",
                dimension_ids=["product"],
                comparison="mom",
                top_n=1,
            ),
        )
        unknown = _run(
            connection,
            _plan(
                "unknown",
                analysis_type="distribution",
                dimension_ids=["region"],
                time_range=full_range,
            ),
        )
        quantity = _run(
            connection,
            _plan(
                "quantity",
                analysis_type="distribution",
                metric_ids=["sales_quantity_total"],
                time_range=full_range,
            ),
        )

    actual = {
        "current_month_sales_amount": [[current_amount["kpis"][0]["value"]]],
        "current_month_order_count": [[current_count["kpis"][0]["value"]]],
        "last_12_month_sales_trend": trend["tables"][0]["rows"],
        "current_month_yoy_percent": [[yoy["kpis"][0]["delta_pct"]]],
        "current_month_mom_percent": [[mom["kpis"][0]["delta_pct"]]],
        "top_10_customers": top_customers["tables"][0]["rows"],
        "current_month_regional_sales_share": regional["tables"][0]["rows"],
        "largest_month_over_month_product_decline": product_decline["tables"][0]["rows"],
        "unknown_region_sales_share": [
            row for row in unknown["tables"][0]["rows"] if row[0] == "未知区域"
        ],
        "sales_quantity_grouped_by_unit": quantity["tables"][0]["rows"],
        "quantity_rows_excluded_for_missing_unit": [
            [str(quantity["narrative_facts"]["quantity_missing_unit_rows"])]
        ],
    }

    assert actual == expected


def test_stage1_question_fixture_has_frozen_coverage_and_unique_ids():
    fixture = json.loads(QUESTION_CASE_FIXTURE_PATH.read_text(encoding="utf-8"))
    cases = fixture["cases"]

    assert len(cases) >= 40
    assert len({case["id"] for case in cases}) == len(cases)
    assert sum(case["expect"] == "plan" for case in cases) >= 30
    assert sum(case["expect"] == "clarify" for case in cases) >= 6
    assert {case["reason"] for case in cases if case["expect"] == "boundary"} == {
        "causal_question_boundary",
        "forecast_question_boundary",
    }

    questions = "\n".join(case["question"] for case in cases)
    for required_expression in (
        "第一季度",
        "上半年",
        "每月",
        "各季度",
        "同比",
        "环比",
        "对比",
        "最近6个月",
        "明细",
        "为什么",
        "预测",
        "SELECT *",
    ):
        assert required_expression in questions


def test_stage1_lf_ceshi_expected_facts_match_direct_readonly_sql():
    fixture = json.loads(QUESTION_CASE_FIXTURE_PATH.read_text(encoding="utf-8"))
    source = fixture["source"]

    assert LF_CESHI_DATABASE_PATH.exists()
    assert source["profile"] == "validation_snapshot"
    assert source["validity_predicate"] == "order_status = 'completed'"

    uri = f"file:{LF_CESHI_DATABASE_PATH.as_posix()}?mode=ro"
    with sqlite3.connect(uri, uri=True) as connection:
        actual_range = connection.execute(
            "SELECT MIN(sale_date), MAX(sale_date) FROM sales_orders"
        ).fetchone()
        assert list(actual_range) == [source["data_start"], source["data_end"]]
        valid_data_end = connection.execute(
            "SELECT MAX(sale_date) FROM sales_orders WHERE order_status = 'completed'"
        ).fetchone()[0]
        assert valid_data_end == source["valid_data_end"] == source["reference_date"]

        for fact_id, expected in fixture["expected_facts"].items():
            if "rows" in expected:
                actual = _direct_trend_rows(
                    connection,
                    start=expected["time_range"][0],
                    end=expected["time_range"][1],
                    granularity=expected["granularity"],
                )
                assert actual == expected["rows"], fact_id
                continue

            actual = _direct_total_fact(
                connection,
                start=expected["time_range"][0],
                end=expected["time_range"][1],
            )
            for key in ("sales_amount_total", "order_count", "avg_order_value"):
                assert actual[key] == expected[key], f"{fact_id}:{key}"
            if "row_count" in expected:
                assert actual["row_count"] == expected["row_count"], fact_id


def _direct_total_fact(
    connection: sqlite3.Connection,
    *,
    start: str,
    end: str,
) -> dict[str, str | int | None]:
    row = connection.execute(
        """
        SELECT
            SUM(CAST(sales_amount AS NUMERIC)),
            COUNT(DISTINCT order_id),
            COUNT(*)
        FROM sales_orders
        WHERE order_status = 'completed'
          AND sale_date BETWEEN ? AND ?
        """,
        (start, end),
    ).fetchone()
    amount = Decimal(str(row[0] or 0)).quantize(Decimal("0.01"))
    order_count = int(row[1])
    average = (
        (amount / Decimal(order_count)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if order_count
        else None
    )
    return {
        "sales_amount_total": format(amount, ".2f"),
        "order_count": str(order_count),
        "avg_order_value": format(average, ".2f") if average is not None else None,
        "row_count": int(row[2]),
    }


def _direct_trend_rows(
    connection: sqlite3.Connection,
    *,
    start: str,
    end: str,
    granularity: str,
) -> list[list[str]]:
    expressions = {
        "month": "substr(sale_date, 1, 7)",
        "quarter": (
            "substr(sale_date, 1, 4) || '-Q' || "
            "CAST(((CAST(substr(sale_date, 6, 2) AS INTEGER) - 1) / 3 + 1) AS INTEGER)"
        ),
    }
    expression = expressions[granularity]
    rows = connection.execute(
        f"""
        SELECT
            {expression} AS period,
            SUM(CAST(sales_amount AS NUMERIC)) AS sales_amount_total,
            COUNT(DISTINCT order_id) AS order_count
        FROM sales_orders
        WHERE order_status = 'completed'
          AND sale_date BETWEEN ? AND ?
        GROUP BY {expression}
        ORDER BY period
        """,
        (start, end),
    ).fetchall()
    return [
        [
            str(period),
            format(Decimal(str(amount)).quantize(Decimal("0.01")), ".2f"),
            str(order_count),
        ]
        for period, amount, order_count in rows
    ]
