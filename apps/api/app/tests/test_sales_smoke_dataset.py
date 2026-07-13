from __future__ import annotations

import json
import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest

from app.domain.analytics.sales_model import CanonicalSalesRecord
from scripts.seed_sales_smoke_db import seed_sales_smoke_db

FIXTURE_PATH = (
    Path(__file__).resolve().parents[2]
    / "tests"
    / "fixtures"
    / "sales_smoke"
    / "golden_questions.json"
)


def test_sales_smoke_seed_is_idempotent_and_audits_rejected_rows(tmp_path: Path):
    database_path = tmp_path / "sales_smoke.db"

    first = seed_sales_smoke_db(database_path)
    second = seed_sales_smoke_db(database_path)

    assert first == second
    assert first["row_count"] == 192
    assert first["rejected_rows"] == 5
    assert first["first_sale_date"] == "2024-01-01"
    assert first["last_sale_date"] == "2025-12-31"
    with sqlite3.connect(database_path) as connection:
        rejection_reasons = {
            row[0] for row in connection.execute("SELECT reason FROM sales_rejected_rows")
        }
    assert rejection_reasons == {
        "sale_date",
        "order_id",
        "sales_amount",
        "order_status",
        "company_id",
    }


def test_sales_smoke_dataset_covers_null_unit_and_date_boundary_semantics(tmp_path: Path):
    database_path = tmp_path / "sales_smoke.db"
    seed_sales_smoke_db(database_path)

    with sqlite3.connect(database_path) as connection:
        month_count = connection.execute(
            "SELECT COUNT(DISTINCT substr(sale_date, 1, 7)) FROM sales_orders"
        ).fetchone()[0]
        region_count = connection.execute(
            "SELECT COUNT(DISTINCT region) FROM sales_orders"
        ).fetchone()[0]
        product_count = connection.execute(
            "SELECT COUNT(DISTINCT product_id) FROM sales_orders"
        ).fetchone()[0]
        customer_count = connection.execute(
            "SELECT COUNT(DISTINCT customer_id) FROM sales_orders"
        ).fetchone()[0]
        cancelled_count = connection.execute(
            "SELECT COUNT(*) FROM sales_orders WHERE order_status = 'cancelled'"
        ).fetchone()[0]
        required_null_cases = connection.execute(
            "SELECT SUM(customer_name IS NULL), SUM(product_name IS NULL), "
            "SUM(region IS NULL), SUM(quantity IS NOT NULL AND quantity_unit IS NULL) "
            "FROM sales_orders"
        ).fetchone()
        quantity_units = {
            row[0]
            for row in connection.execute(
                "SELECT DISTINCT quantity_unit FROM sales_orders WHERE quantity_unit IS NOT NULL"
            )
        }
        boundary_dates = {
            row[0]
            for row in connection.execute(
                "SELECT sale_date FROM sales_orders WHERE sale_date IN "
                "('2024-02-29', '2024-12-31', '2025-01-01', '2025-12-31')"
            )
        }

    assert month_count >= 24
    assert region_count >= 3
    assert product_count >= 5
    assert customer_count >= 20
    assert cancelled_count > 0
    assert all(count > 0 for count in required_null_cases)
    assert quantity_units == {"ton", "piece"}
    assert boundary_dates == {"2024-02-29", "2024-12-31", "2025-01-01", "2025-12-31"}


def test_canonical_sales_record_uses_decimal_and_rejects_binary_float():
    record = CanonicalSalesRecord(
        sale_date="2025-12-31",
        order_id="S1",
        sales_amount="12.30",
        order_status="completed",
        company_id="COMPANY_A",
        quantity="2.500",
        unit_price="4.92",
    )

    assert record.sales_amount == Decimal("12.30")
    assert record.quantity == Decimal("2.500")
    with pytest.raises(ValueError, match="Decimal"):
        CanonicalSalesRecord(
            sale_date="2025-12-31",
            order_id="S2",
            sales_amount=12.3,
            order_status="completed",
            company_id="COMPANY_A",
        )


def test_golden_question_expected_facts_are_direct_sql_truth(tmp_path: Path):
    database_path = tmp_path / "sales_smoke.db"
    seed_sales_smoke_db(database_path)
    fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))

    with sqlite3.connect(database_path) as connection:
        for golden_question in fixture["golden_questions"]:
            actual = [list(row) for row in connection.execute(golden_question["query"])]
            assert actual == golden_question["expected"], golden_question["id"]
