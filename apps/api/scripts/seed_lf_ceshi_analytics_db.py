"""Build a local SQLite analytics snapshot from the reconciled LF_CESHI test tables.

The script reads Oracle in read-only transactions, keeps only one-to-one
sales/logistics pairs, and writes the canonical ``sales_orders`` shape used by
Business Workspace analytics. Credentials are loaded from the repository .env
and are never printed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import oracledb
from dotenv import dotenv_values
from pydantic import ValidationError

from app.domain.analytics.sales_model import CanonicalSalesRecord

REPO_ROOT = Path(__file__).resolve().parents[3]
ENV_FILE = REPO_ROOT / ".env"
DEFAULT_DB_PATH = Path(__file__).resolve().parents[1] / "data" / "lf_ceshi_analytics.db"
APP_DB_PATH = REPO_ROOT / "data" / "app.db"

CANONICAL_COLUMNS = tuple(CanonicalSalesRecord.model_fields)
SCHEMA = """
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
CREATE TABLE lf_ceshi_snapshot_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE INDEX idx_sales_orders_date ON sales_orders(sale_date);
CREATE INDEX idx_sales_orders_customer ON sales_orders(customer_id);
CREATE INDEX idx_sales_orders_region ON sales_orders(region);
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()
    print(json.dumps(seed_lf_ceshi_analytics_db(args.db_path), ensure_ascii=False, sort_keys=True))


def seed_lf_ceshi_analytics_db(database_path: Path | str = DEFAULT_DB_PATH) -> dict[str, Any]:
    target = Path(database_path).resolve()
    _validate_target(target)
    env = dotenv_values(ENV_FILE)
    _initialize_oracle_client(env)
    oracledb.defaults.fetch_decimals = True

    sales_connection = _connect_read_only(
        user=_require_env(env, "SALES_DB_USER"),
        password=_require_env(env, "SALES_DB_PASSWORD"),
        dsn="172.16.1.107:1521/diss2",
    )
    logistics_connection = _connect_read_only(
        user=_require_env(env, "EXPRESS_DB_USER"),
        password=_require_env(env, "EXPRESS_DB_PASSWORD"),
        dsn="172.16.1.105:1521/dheexp",
    )
    try:
        sales_rows = _fetch_sales_rows(sales_connection)
        logistics_rows = _fetch_logistics_rows(logistics_connection)
    finally:
        sales_connection.rollback()
        logistics_connection.rollback()
        sales_connection.close()
        logistics_connection.close()

    rows, rejected_rows, meta = _build_canonical_rows(sales_rows, logistics_rows)
    target.parent.mkdir(parents=True, exist_ok=True)
    placeholders = ", ".join(f":{column}" for column in CANONICAL_COLUMNS)
    with sqlite3.connect(target) as connection:
        connection.executescript(
            "DROP TABLE IF EXISTS sales_orders;"
            "DROP TABLE IF EXISTS sales_rejected_rows;"
            "DROP TABLE IF EXISTS lf_ceshi_snapshot_meta;"
        )
        connection.executescript(SCHEMA)
        connection.executemany(
            f"INSERT INTO sales_orders ({', '.join(CANONICAL_COLUMNS)}) VALUES ({placeholders})",
            rows,
        )
        connection.executemany(
            "INSERT INTO sales_rejected_rows VALUES (:rejection_id, :reason, :raw_payload_json)",
            rejected_rows,
        )
        connection.executemany(
            "INSERT INTO lf_ceshi_snapshot_meta VALUES (:key, :value)",
            [{"key": key, "value": str(value)} for key, value in sorted(meta.items())],
        )

    return _summary(target, rows, rejected_rows, meta)


def _initialize_oracle_client(env: dict[str, str | None]) -> None:
    client_dir = (
        env.get("ORACLE_CLIENT_LIB_DIR") or env.get("ORACLE_INSTANT_CLIENT_PATH") or ""
    ).strip()
    if client_dir:
        oracledb.init_oracle_client(lib_dir=client_dir)


def _connect_read_only(*, user: str, password: str, dsn: str) -> oracledb.Connection:
    if user.casefold() in {"sys", "system"}:
        raise SystemExit("refusing privileged Oracle credentials")
    connection = oracledb.connect(user=user, password=password, dsn=dsn)
    connection.cursor().execute("SET TRANSACTION READ ONLY")
    return connection


def _fetch_sales_rows(connection: oracledb.Connection) -> list[tuple[Any, ...]]:
    cursor = connection.cursor()
    cursor.execute(
        """
        SELECT ORDERNUM, ORDERDATE, ORDERSTATE, REALTOTALPRICE,
               SELLERENTERPRISEID, SHOPID
        FROM DISSUSER.LF_CESHI
        WHERE ORDERDATE >= DATE '2018-01-01'
          AND ORDERDATE < DATE '2023-01-01'
        ORDER BY ORDERDATE, ORDERNUM
        """
    )
    return list(cursor.fetchall())


def _fetch_logistics_rows(connection: oracledb.Connection) -> list[tuple[Any, ...]]:
    cursor = connection.cursor()
    cursor.execute(
        """
        SELECT ORDERNUMS, TRANSPORTTONNE, STATE
        FROM EXPUSER.LF_CESHI
        """
    )
    return list(cursor.fetchall())


def _build_canonical_rows(
    sales_rows: list[tuple[Any, ...]],
    logistics_rows: list[tuple[Any, ...]],
) -> tuple[list[dict[str, Any]], list[dict[str, str]], dict[str, Any]]:
    sales_counts = Counter(_normalize_key(row[0]) for row in sales_rows)
    logistics_counts = Counter(_normalize_key(row[0]) for row in logistics_rows)
    logistics_by_key = {_normalize_key(row[0]): row for row in logistics_rows}
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, str]] = []
    skipped_no_pair = 0
    skipped_duplicate = 0

    for index, row in enumerate(sales_rows, start=1):
        key = _normalize_key(row[0])
        if key is None or key not in logistics_by_key:
            skipped_no_pair += 1
            continue
        if sales_counts[key] != 1 or logistics_counts[key] != 1:
            skipped_duplicate += 1
            continue
        payload = _canonical_payload(row, logistics_by_key[key])
        try:
            record = CanonicalSalesRecord.model_validate(payload)
        except ValidationError as exc:
            rejected.append(
                {
                    "rejection_id": f"LF-REJECT-{index:05d}",
                    "reason": ",".join(
                        ".".join(str(part) for part in error["loc"]) for error in exc.errors()
                    ),
                    "raw_payload_json": json.dumps(payload, default=str, sort_keys=True),
                }
            )
            continue
        accepted.append(_sqlite_row(record))

    meta = {
        "source": "DISSUSER.LF_CESHI + EXPUSER.LF_CESHI",
        "sales_host": "172.16.1.107",
        "logistics_host": "172.16.1.105",
        "join_contract": "trim(sales.ORDERNUM) = trim(logistics.ORDERNUMS)",
        "business_rule": "ORDERSTATE=5 maps to completed; owner confirmation still required",
        "skipped_no_pair": skipped_no_pair,
        "skipped_duplicate": skipped_duplicate,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }
    return accepted, rejected, meta


def _canonical_payload(
    sales_row: tuple[Any, ...], logistics_row: tuple[Any, ...]
) -> dict[str, Any]:
    order_number, order_date, order_state, sales_amount, seller_enterprise_id, shop_id = sales_row
    _order_numbers, transport_tonne, logistics_state = logistics_row
    quantity = Decimal(transport_tonne) if transport_tonne is not None else None
    amount = Decimal(sales_amount) if sales_amount is not None else None
    unit_price = None
    if amount is not None and quantity is not None and quantity != 0:
        unit_price = (amount / quantity).quantize(Decimal("0.01"))
    shop = str(shop_id).strip() if shop_id is not None else None
    return {
        "sale_date": _as_date(order_date),
        "order_id": str(order_number).strip(),
        "sales_amount": amount,
        "order_status": "completed" if int(order_state) == 5 else f"state_{order_state}",
        "currency": "CNY",
        "company_id": str(seller_enterprise_id).strip()
        if seller_enterprise_id is not None
        else None,
        "customer_id": shop,
        "customer_name": shop,
        "product_id": None,
        "product_name": None,
        "product_series": None,
        "quantity": quantity,
        "quantity_unit": "ton" if quantity is not None else None,
        "unit_price": unit_price,
        "region": None,
        "salesperson": None,
        "cost_amount": None,
        "gross_profit": None,
        "channel": f"logistics_state_{logistics_state}",
        "warehouse_id": None,
    }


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
    meta: dict[str, Any],
) -> dict[str, Any]:
    completed_rows = [row for row in rows if row["order_status"] == "completed"]
    digest = hashlib.sha256(
        json.dumps(
            {"accepted": rows, "rejected": rejected_rows, "meta": meta},
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    return {
        "path": str(path),
        "row_count": len(rows),
        "completed_row_count": len(completed_rows),
        "rejected_rows": len(rejected_rows),
        "first_sale_date": min(row["sale_date"] for row in rows) if rows else None,
        "last_sale_date": max(row["sale_date"] for row in rows) if rows else None,
        "content_sha256": digest,
        **meta,
    }


def _validate_target(path: Path) -> None:
    if path == APP_DB_PATH.resolve() or path.name == "app.db":
        raise ValueError("LF_CESHI analytics snapshot must never use data/app.db")
    if path.suffix != ".db":
        raise ValueError("LF_CESHI analytics snapshot target must be a .db file")


def _require_env(env: dict[str, str | None], key: str) -> str:
    value = (env.get(key) or "").strip()
    if not value:
        raise SystemExit(f"missing required environment variable: {key}")
    return value


def _normalize_key(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _as_date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return datetime.fromisoformat(str(value)).date()


if __name__ == "__main__":
    main()
