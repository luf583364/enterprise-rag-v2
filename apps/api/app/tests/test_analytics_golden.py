from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timezone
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
