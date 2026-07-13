"""Build the deterministic, isolated SQLite sales Smoke Dataset.

This script never reads application connection configuration, never constructs
a production executor, and refuses the application's `data/app.db` path.
"""

from __future__ import annotations

import argparse
import calendar
import hashlib
import json
import random
import sqlite3
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.domain.analytics.sales_model import CanonicalSalesRecord

SEED = 20260713
DEFAULT_DB_PATH = Path(__file__).resolve().parents[1] / "data" / "sales_smoke.db"
APP_DB_PATH = Path(__file__).resolve().parents[3] / "data" / "app.db"

_CANONICAL_COLUMNS = tuple(CanonicalSalesRecord.model_fields)
_SCHEMA = """
CREATE TABLE sales_orders (
    sale_date TEXT NOT NULL,
    order_id TEXT PRIMARY KEY,
    sales_amount TEXT NOT NULL,
    order_status TEXT NOT NULL,
    currency TEXT NOT NULL,
    company_id TEXT NOT NULL,
    customer_id TEXT,
    customer_name TEXT,
    product_id TEXT,
    product_name TEXT,
    product_series TEXT,
    quantity TEXT,
    quantity_unit TEXT,
    unit_price TEXT,
    region TEXT,
    salesperson TEXT,
    cost_amount TEXT,
    gross_profit TEXT,
    channel TEXT,
    warehouse_id TEXT
);
CREATE TABLE sales_rejected_rows (
    rejection_id TEXT PRIMARY KEY,
    reason TEXT NOT NULL,
    raw_payload_json TEXT NOT NULL
);
CREATE INDEX idx_sales_orders_date ON sales_orders(sale_date);
CREATE INDEX idx_sales_orders_customer ON sales_orders(customer_id);
CREATE INDEX idx_sales_orders_region ON sales_orders(region);
"""


def seed_sales_smoke_db(database_path: Path | str = DEFAULT_DB_PATH) -> dict[str, Any]:
    """Drop and deterministically rebuild an isolated Smoke SQLite database."""

    path = Path(database_path).resolve()
    _validate_target(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    rows, rejected_rows = _partition_candidates(_candidate_records())
    placeholders = ", ".join(f":{column}" for column in _CANONICAL_COLUMNS)
    with sqlite3.connect(path) as connection:
        connection.executescript(
            "DROP TABLE IF EXISTS sales_orders; DROP TABLE IF EXISTS sales_rejected_rows;"
        )
        connection.executescript(_SCHEMA)
        connection.executemany(
            f"INSERT INTO sales_orders ({', '.join(_CANONICAL_COLUMNS)}) VALUES ({placeholders})",
            rows,
        )
        connection.executemany(
            "INSERT INTO sales_rejected_rows VALUES (:rejection_id, :reason, :raw_payload_json)",
            rejected_rows,
        )
    return _summary(path, rows, rejected_rows)


def _validate_target(path: Path) -> None:
    if path == APP_DB_PATH.resolve() or path.name == "app.db":
        raise ValueError("sales Smoke Dataset must never use data/app.db")
    if path.suffix != ".db":
        raise ValueError("sales Smoke Dataset target must be a .db file")


def _candidate_records() -> list[dict[str, Any]]:
    rng = random.Random(SEED)
    customers = [(f"C{index:03d}", f"Customer {index:02d}") for index in range(1, 25)]
    products = [
        ("P100", "Catalyst A", "Catalyst", "ton"),
        ("P110", "Catalyst B", "Catalyst", "ton"),
        ("P200", "Solvent A", "Solvent", "ton"),
        ("P210", "Solvent B", "Solvent", "ton"),
        ("P300", "Resin A", "Resin", "piece"),
        ("P400", "Additive A", "Additive", "piece"),
    ]
    regions = ("East", "North", "South", "West")
    salespeople = ("Li", "Wang", "Zhang", "Chen")
    channels = ("direct", "distribution")
    candidates: list[dict[str, Any]] = []
    order_number = 1
    for month_index in range(24):
        year = 2024 + month_index // 12
        month = month_index % 12 + 1
        month_end = calendar.monthrange(year, month)[1]
        for sequence, day in enumerate((1, 5, 10, 15, 20, 25, month_end, month_end)):
            customer_id, customer_name = customers[
                (month_index * 5 + sequence * 3) % len(customers)
            ]
            product_id, product_name, product_series, quantity_unit = products[
                (month_index + sequence * 2) % len(products)
            ]
            quantity = Decimal(rng.randint(5, 40))
            unit_price = (Decimal(8000 + sequence * 1700 + rng.randint(0, 3500)) / 100).quantize(
                Decimal("0.01")
            )
            sales_amount = (quantity * unit_price).quantize(Decimal("0.01"))
            cost_amount = (
                None
                if order_number % 13 == 0
                else (sales_amount * Decimal("0.62")).quantize(Decimal("0.01"))
            )
            if order_number % 37 == 0:
                customer_id = customer_name = None
            if order_number % 41 == 0:
                product_id = product_name = product_series = None
            region = None if order_number % 43 == 0 else regions[(month_index + sequence) % 4]
            if order_number % 31 == 0:
                quantity_unit = None
            candidates.append(
                {
                    "sale_date": date(year, month, day),
                    "order_id": f"SM{year}{month:02d}{order_number:04d}",
                    "sales_amount": sales_amount,
                    "order_status": "cancelled" if order_number % 17 == 0 else "completed",
                    "currency": "CNY",
                    "company_id": "COMPANY_A" if sequence % 2 == 0 else "COMPANY_B",
                    "customer_id": customer_id,
                    "customer_name": customer_name,
                    "product_id": product_id,
                    "product_name": product_name,
                    "product_series": None if order_number % 19 == 0 else product_series,
                    "quantity": quantity,
                    "quantity_unit": quantity_unit,
                    "unit_price": unit_price,
                    "region": region,
                    "salesperson": None
                    if order_number % 23 == 0
                    else salespeople[sequence % len(salespeople)],
                    "cost_amount": cost_amount,
                    "gross_profit": None
                    if cost_amount is None
                    else (sales_amount - cost_amount).quantize(Decimal("0.01")),
                    "channel": channels[sequence % len(channels)],
                    "warehouse_id": None if order_number % 29 == 0 else f"WH-{sequence % 3 + 1}",
                }
            )
            order_number += 1
    candidates.extend(_required_field_rejection_samples(candidates[0]))
    return candidates


def _required_field_rejection_samples(template: dict[str, Any]) -> list[dict[str, Any]]:
    samples: list[dict[str, Any]] = []
    for field_name in ("sale_date", "order_id", "sales_amount", "order_status", "company_id"):
        sample = dict(template)
        sample[field_name] = None
        sample["_rejection_sample"] = f"missing_{field_name}"
        samples.append(sample)
    return samples


def _partition_candidates(
    candidates: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    rows: list[dict[str, Any]] = []
    rejected_rows: list[dict[str, str]] = []
    for index, candidate in enumerate(candidates, start=1):
        payload = {key: value for key, value in candidate.items() if not key.startswith("_")}
        try:
            record = CanonicalSalesRecord.model_validate(payload)
        except ValidationError as exc:
            rejected_rows.append(
                {
                    "rejection_id": f"REJECT-{index:04d}",
                    "reason": ",".join(
                        ".".join(str(part) for part in error["loc"]) for error in exc.errors()
                    ),
                    "raw_payload_json": json.dumps(payload, default=str, sort_keys=True),
                }
            )
            continue
        rows.append(_sqlite_row(record))
    return rows, rejected_rows


def _sqlite_row(record: CanonicalSalesRecord) -> dict[str, Any]:
    row = record.model_dump(mode="python")
    return {
        key: value.isoformat()
        if isinstance(value, date)
        else str(value)
        if isinstance(value, Decimal)
        else value
        for key, value in row.items()
    }


def _summary(
    path: Path,
    rows: list[dict[str, Any]],
    rejected_rows: list[dict[str, str]],
) -> dict[str, Any]:
    digest = hashlib.sha256(
        json.dumps(
            {"accepted": rows, "rejected": rejected_rows},
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    return {
        "path": str(path),
        "row_count": len(rows),
        "rejected_rows": len(rejected_rows),
        "first_sale_date": min(row["sale_date"] for row in rows),
        "last_sale_date": max(row["sale_date"] for row in rows),
        "content_sha256": digest,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()
    print(json.dumps(seed_sales_smoke_db(args.db_path), sort_keys=True))


if __name__ == "__main__":
    main()
