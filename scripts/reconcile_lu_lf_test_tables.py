"""Audit and reconcile the LF_CESHI Oracle test tables in two databases.

All audit actions are read-only. The guarded ``apply`` action requires the
dry-run fingerprint and an explicit confirmation token. Credentials come from
the repository .env and are never printed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import uuid
from collections import Counter, defaultdict
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import oracledb
from dotenv import dotenv_values

REPO_ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = REPO_ROOT / ".env"
IDENTIFIER_RE = re.compile(r"^[A-Z][A-Z0-9_$#]*$")


@dataclass(frozen=True)
class Source:
    name: str
    host: str
    port: int
    service: str
    table: str
    user_env: str
    password_env: str


SALES = Source(
    name="sales",
    host="172.16.1.107",
    port=1521,
    service="diss2",
    table="LF_CESHI",
    user_env="SALES_DB_USER",
    password_env="SALES_DB_PASSWORD",
)
LOGISTICS = Source(
    name="logistics",
    host="172.16.1.105",
    port=1521,
    service="dheexp",
    table="LF_CESHI",
    user_env="EXPRESS_DB_USER",
    password_env="EXPRESS_DB_PASSWORD",
)


def main() -> None:
    args = parse_args()
    env = dotenv_values(ENV_FILE)
    initialize_oracle_client(env)
    oracledb.defaults.fetch_decimals = True

    if args.action == "apply":
        validate_apply_arguments(args)
        with ExitStack() as stack:
            connections = {
                source.name: stack.enter_context(open_write(source, env))
                for source in (SALES, LOGISTICS)
            }
            payload = apply_reconciliation(
                connections,
                expected_sales_sha256=args.expected_sales_sha256,
                expected_logistics_sha256=args.expected_logistics_sha256,
                expected_eligible_sha256=args.expected_eligible_sha256,
            )
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=json_default))
        return

    with ExitStack() as stack:
        connections = {
            source.name: stack.enter_context(open_read_only(source, env))
            for source in (SALES, LOGISTICS)
        }
        if args.action == "probe":
            payload = {
                name: probe(connection) for name, connection in connections.items()
            }
        elif args.action == "schema":
            payload = {
                source.name: inspect_table(connections[source.name], source)
                for source in (SALES, LOGISTICS)
            }
            payload["common_columns"] = sorted(
                set(column["name"] for column in payload["sales"]["columns"])
                & set(column["name"] for column in payload["logistics"]["columns"])
            )
        elif args.action == "profile":
            payload = profile_relationships(connections)
        elif args.action == "plan":
            payload = build_reconciliation_plan(connections)
        else:
            payload = validate_descriptive_analytics(connections)
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=json_default))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=("probe", "schema", "profile", "plan", "analytics", "apply"),
    )
    parser.add_argument("--confirm")
    parser.add_argument("--expected-sales-sha256")
    parser.add_argument("--expected-logistics-sha256")
    parser.add_argument("--expected-eligible-sha256")
    return parser.parse_args()


def validate_apply_arguments(args: argparse.Namespace) -> None:
    if args.confirm != "DELETE_UNMATCHED_LF_CESHI":
        raise SystemExit("apply requires --confirm DELETE_UNMATCHED_LF_CESHI")
    required_fingerprints = {
        "--expected-sales-sha256": args.expected_sales_sha256,
        "--expected-logistics-sha256": args.expected_logistics_sha256,
        "--expected-eligible-sha256": args.expected_eligible_sha256,
    }
    for option, value in required_fingerprints.items():
        if not re.fullmatch(r"[0-9a-f]{64}", value or ""):
            raise SystemExit(f"apply requires a valid {option}")


def initialize_oracle_client(env: dict[str, str | None]) -> None:
    client_dir = (
        env.get("ORACLE_CLIENT_LIB_DIR") or env.get("ORACLE_INSTANT_CLIENT_PATH") or ""
    ).strip()
    if client_dir:
        oracledb.init_oracle_client(lib_dir=client_dir)


class ReadOnlyConnection:
    def __init__(
        self,
        source: Source,
        env: dict[str, str | None],
    ) -> None:
        self.source = source
        self.env = env
        self.connection: oracledb.Connection | None = None

    def __enter__(self) -> oracledb.Connection:
        user = require_env(self.env, self.source.user_env)
        password = require_env(self.env, self.source.password_env)
        if user.casefold() in {"sys", "system"}:
            raise SystemExit(f"refusing privileged {self.source.name} credentials")
        dsn = f"{self.source.host}:{self.source.port}/{self.source.service}"
        self.connection = oracledb.connect(user=user, password=password, dsn=dsn)
        self.connection.cursor().execute("SET TRANSACTION READ ONLY")
        return self.connection

    def __exit__(self, *_args: object) -> None:
        if self.connection is not None:
            self.connection.rollback()
            self.connection.close()


def open_read_only(
    source: Source,
    env: dict[str, str | None],
) -> ReadOnlyConnection:
    return ReadOnlyConnection(source, env)


class WriteConnection(ReadOnlyConnection):
    def __enter__(self) -> oracledb.Connection:
        user = require_env(self.env, self.source.user_env)
        password = require_env(self.env, self.source.password_env)
        if user.casefold() in {"sys", "system"}:
            raise SystemExit(f"refusing privileged {self.source.name} credentials")
        dsn = f"{self.source.host}:{self.source.port}/{self.source.service}"
        self.connection = oracledb.connect(user=user, password=password, dsn=dsn)
        return self.connection


def open_write(
    source: Source,
    env: dict[str, str | None],
) -> WriteConnection:
    return WriteConnection(source, env)


def require_env(env: dict[str, str | None], key: str) -> str:
    value = (env.get(key) or "").strip()
    if not value:
        raise SystemExit(f"missing required environment variable: {key}")
    return value


def probe(connection: oracledb.Connection) -> dict[str, Any]:
    cursor = connection.cursor()
    cursor.execute(
        """
        SELECT SYS_CONTEXT('USERENV', 'CURRENT_SCHEMA'),
               SYS_CONTEXT('USERENV', 'SERVICE_NAME'),
               SYS_CONTEXT('USERENV', 'DB_NAME')
        FROM DUAL
        """
    )
    schema, service, database = cursor.fetchone()
    return {
        "connected": True,
        "transaction": "read_only",
        "schema": schema,
        "service": service,
        "database": database,
        "driver_mode": "thin" if oracledb.is_thin_mode() else "thick",
    }


def inspect_table(
    connection: oracledb.Connection,
    source: Source,
) -> dict[str, Any]:
    cursor = connection.cursor()
    cursor.execute(
        """
        SELECT OWNER, TABLE_NAME, NUM_ROWS, LAST_ANALYZED
        FROM ALL_TABLES
        WHERE TABLE_NAME = :table_name
        ORDER BY CASE
                     WHEN OWNER = SYS_CONTEXT('USERENV', 'CURRENT_SCHEMA') THEN 0
                     ELSE 1
                 END,
                 OWNER
        """,
        table_name=source.table,
    )
    table_rows = cursor.fetchall()
    if not table_rows:
        return {
            "source": source.name,
            "expected_table": source.table,
            "found": False,
            "columns": [],
        }

    owner, table_name, estimated_rows, last_analyzed = table_rows[0]
    owner = checked_identifier(owner)
    table_name = checked_identifier(table_name)
    cursor.execute(
        """
        SELECT COLUMN_ID, COLUMN_NAME, DATA_TYPE, DATA_LENGTH,
               DATA_PRECISION, DATA_SCALE, NULLABLE
        FROM ALL_TAB_COLUMNS
        WHERE OWNER = :owner AND TABLE_NAME = :table_name
        ORDER BY COLUMN_ID
        """,
        owner=owner,
        table_name=table_name,
    )
    columns = [
        {
            "position": position,
            "name": name,
            "type": data_type,
            "length": length,
            "precision": precision,
            "scale": scale,
            "nullable": nullable == "Y",
        }
        for position, name, data_type, length, precision, scale, nullable in cursor
    ]
    cursor.execute(
        """
        SELECT c.CONSTRAINT_NAME, c.CONSTRAINT_TYPE, cc.COLUMN_NAME, cc.POSITION
        FROM ALL_CONSTRAINTS c
        LEFT JOIN ALL_CONS_COLUMNS cc
          ON cc.OWNER = c.OWNER
         AND cc.CONSTRAINT_NAME = c.CONSTRAINT_NAME
         AND cc.TABLE_NAME = c.TABLE_NAME
        WHERE c.OWNER = :owner AND c.TABLE_NAME = :table_name
        ORDER BY c.CONSTRAINT_NAME, cc.POSITION
        """,
        owner=owner,
        table_name=table_name,
    )
    constraints = [
        {
            "name": name,
            "type": constraint_type,
            "column": column,
            "position": position,
        }
        for name, constraint_type, column, position in cursor
    ]
    cursor.execute(f'SELECT COUNT(*) FROM "{owner}"."{table_name}"')
    row_count = cursor.fetchone()[0]
    return {
        "source": source.name,
        "found": True,
        "table": f"{owner}.{table_name}",
        "row_count": row_count,
        "estimated_rows": estimated_rows,
        "last_analyzed": last_analyzed,
        "columns": columns,
        "constraints": constraints,
        "other_visible_owners": [row[0] for row in table_rows[1:]],
    }


def profile_relationships(
    connections: dict[str, oracledb.Connection],
) -> dict[str, Any]:
    sales_cursor = connections["sales"].cursor()
    logistics_cursor = connections["logistics"].cursor()
    sales_owner, sales_table = resolve_table(sales_cursor, SALES)
    logistics_owner, logistics_table = resolve_table(logistics_cursor, LOGISTICS)

    sales_keys = fetch_columns(
        sales_cursor,
        sales_owner,
        sales_table,
        ("ORDERID", "ORDERNUM"),
    )
    logistics_keys = fetch_columns(
        logistics_cursor,
        logistics_owner,
        logistics_table,
        ("EXPRESSORDERID", "EXPRESSNUM", "ORDERAPPLYID", "ORDERNUMS"),
    )
    comparisons = [
        compare_values(
            sales_column,
            sales_values,
            logistics_column,
            logistics_values,
        )
        for sales_column, sales_values in sales_keys.items()
        for logistics_column, logistics_values in logistics_keys.items()
    ]
    comparisons.sort(
        key=lambda item: (
            -item["intersection_distinct"],
            item["sales_column"],
            item["logistics_column"],
        )
    )

    return {
        "transaction": "read_only",
        "tables": {
            "sales": f"{sales_owner}.{sales_table}",
            "logistics": f"{logistics_owner}.{logistics_table}",
        },
        "date_coverage": {
            "sales_orderdate": date_coverage(
                sales_cursor, sales_owner, sales_table, "ORDERDATE"
            ),
            "logistics_addtime": date_coverage(
                logistics_cursor, logistics_owner, logistics_table, "ADDTIME"
            ),
            "logistics_senddate": date_coverage(
                logistics_cursor, logistics_owner, logistics_table, "SENDDATE"
            ),
        },
        "all_null_columns": {
            "sales": find_all_null_columns(sales_cursor, sales_owner, sales_table),
            "logistics": find_all_null_columns(
                logistics_cursor,
                logistics_owner,
                logistics_table,
            ),
        },
        "exact_candidate_comparisons": comparisons,
        "ordernums_token_profile": profile_order_number_tokens(
            sales_keys["ORDERNUM"], logistics_keys["ORDERNUMS"]
        ),
    }


def validate_descriptive_analytics(
    connections: dict[str, oracledb.Connection],
) -> dict[str, Any]:
    sales_cursor = connections["sales"].cursor()
    logistics_cursor = connections["logistics"].cursor()
    sales_cursor.execute(
        """
        SELECT ORDERNUM, ORDERDATE, ORDERSTATE, REALTOTALPRICE, TOTALAMOUNT,
               SELLERENTERPRISEID, SHOPID
        FROM DISSUSER.LF_CESHI
        WHERE ORDERDATE >= DATE '2018-01-01'
          AND ORDERDATE < DATE '2023-01-01'
        ORDER BY ORDERDATE, ORDERNUM
        """
    )
    sales_rows = sales_cursor.fetchall()
    logistics_cursor.execute(
        """
        SELECT ORDERNUMS, ADDTIME, SENDDATE, FINISHTIME, TRANSPORTTONNE,
               FREIGHT, SELLERENTERPRISEID, SHOPID, STATE
        FROM EXPUSER.LF_CESHI
        """
    )
    logistics_by_order = {
        normalize_key(row[0]): row[1:] for row in logistics_cursor.fetchall()
    }
    if None in logistics_by_order:
        raise RuntimeError("logistics key unexpectedly null after reconciliation")

    yearly: dict[int, dict[str, Any]] = defaultdict(new_analytics_bucket)
    monthly_2020: dict[str, dict[str, Any]] = defaultdict(new_analytics_bucket)
    order_state_distribution: Counter[str] = Counter()
    logistics_state_distribution: Counter[str] = Counter()
    missing_logistics = 0
    seller_id_equal = 0
    seller_id_mismatch = 0
    seller_id_missing = 0
    shop_id_equal = 0
    shop_id_mismatch = 0
    shop_id_missing = 0
    logistics_before_order = 0
    implausible_send_dates = 0
    negative_sales_amount = 0
    negative_freight = 0
    negative_transport_tonne = 0

    for (
        order_number,
        order_date,
        order_state,
        sales_amount,
        declared_amount,
        sales_seller_id,
        sales_shop_id,
    ) in sales_rows:
        key = normalize_key(order_number)
        logistics = logistics_by_order.get(key)
        if logistics is None:
            missing_logistics += 1
            continue
        (
            add_time,
            send_date,
            _finish_time,
            transport_tonne,
            freight,
            logistics_seller_id,
            logistics_shop_id,
            logistics_state,
        ) = logistics
        order_state_distribution[str(order_state)] += 1
        logistics_state_distribution[str(logistics_state)] += 1
        if sales_amount < 0:
            negative_sales_amount += 1
        if freight < 0:
            negative_freight += 1
        if transport_tonne < 0:
            negative_transport_tonne += 1
        if add_time < order_date:
            logistics_before_order += 1
        if send_date.year < 2000:
            implausible_send_dates += 1
        seller_id_equal, seller_id_mismatch, seller_id_missing = compare_optional_ids(
            sales_seller_id,
            logistics_seller_id,
            seller_id_equal,
            seller_id_mismatch,
            seller_id_missing,
        )
        shop_id_equal, shop_id_mismatch, shop_id_missing = compare_optional_ids(
            sales_shop_id,
            logistics_shop_id,
            shop_id_equal,
            shop_id_mismatch,
            shop_id_missing,
        )
        if int(order_state) != 5:
            continue
        bucket = yearly[order_date.year]
        add_to_bucket(
            bucket,
            sales_amount=sales_amount,
            declared_amount=declared_amount,
            transport_tonne=transport_tonne,
            freight=freight,
        )
        if order_date.year == 2020:
            month_bucket = monthly_2020[order_date.strftime("%Y-%m")]
            add_to_bucket(
                month_bucket,
                sales_amount=sales_amount,
                declared_amount=declared_amount,
                transport_tonne=transport_tonne,
                freight=freight,
            )

    direct_sql = direct_completed_yearly_sales(sales_cursor)
    python_yearly = {
        str(year): finalize_bucket(bucket) for year, bucket in sorted(yearly.items())
    }
    direct_matches_python = all(
        python_yearly.get(year, {}).get("order_count") == values["order_count"]
        and python_yearly.get(year, {}).get("sales_amount") == values["sales_amount"]
        for year, values in direct_sql.items()
    ) and set(python_yearly) == set(direct_sql)
    return {
        "transaction": "read_only",
        "scope": "reconciled one-to-one pairs with 2018-01-01 <= ORDERDATE < 2023-01-01",
        "candidate_business_rule": "ORDERSTATE=5 treated as completed (owner confirmation still required)",
        "pair_count_in_scope": len(sales_rows),
        "missing_logistics_pairs": missing_logistics,
        "completed_yearly": python_yearly,
        "completed_monthly_2020": {
            month: finalize_bucket(bucket)
            for month, bucket in sorted(monthly_2020.items())
        },
        "direct_sql_completed_yearly": direct_sql,
        "direct_sql_matches_python": direct_matches_python,
        "state_distributions": {
            "sales_order_state": dict(sorted(order_state_distribution.items())),
            "logistics_state": dict(sorted(logistics_state_distribution.items())),
        },
        "cross_database_consistency": {
            "seller_enterprise_id_equal": seller_id_equal,
            "seller_enterprise_id_mismatch": seller_id_mismatch,
            "seller_enterprise_id_missing": seller_id_missing,
            "shop_id_equal": shop_id_equal,
            "shop_id_mismatch": shop_id_mismatch,
            "shop_id_missing": shop_id_missing,
        },
        "quality_flags": {
            "logistics_addtime_before_orderdate": logistics_before_order,
            "senddate_before_year_2000": implausible_send_dates,
            "negative_sales_amount": negative_sales_amount,
            "negative_freight": negative_freight,
            "negative_transport_tonne": negative_transport_tonne,
        },
        "privacy": "no order numbers, names, addresses, or phone values emitted",
    }


def new_analytics_bucket() -> dict[str, Any]:
    return {
        "order_count": 0,
        "sales_amount": Decimal("0"),
        "declared_amount": Decimal("0"),
        "transport_tonne": Decimal("0"),
        "freight": Decimal("0"),
    }


def add_to_bucket(
    bucket: dict[str, Any],
    *,
    sales_amount: Decimal,
    declared_amount: Decimal,
    transport_tonne: Decimal,
    freight: Decimal,
) -> None:
    bucket["order_count"] += 1
    bucket["sales_amount"] += sales_amount
    bucket["declared_amount"] += declared_amount
    bucket["transport_tonne"] += transport_tonne
    bucket["freight"] += freight


def finalize_bucket(bucket: dict[str, Any]) -> dict[str, Any]:
    count = bucket["order_count"]
    average = (
        (bucket["sales_amount"] / Decimal(count)).quantize(Decimal("0.01"))
        if count
        else Decimal("0")
    )
    return {
        "order_count": count,
        "sales_amount": bucket["sales_amount"],
        "avg_order_value": average,
        "declared_amount": bucket["declared_amount"],
        "transport_tonne": bucket["transport_tonne"],
        "freight": bucket["freight"],
    }


def compare_optional_ids(
    left: Any,
    right: Any,
    equal: int,
    mismatch: int,
    missing: int,
) -> tuple[int, int, int]:
    left_key = normalize_key(left)
    right_key = normalize_key(right)
    if left_key is None or right_key is None:
        missing += 1
    elif left_key == right_key:
        equal += 1
    else:
        mismatch += 1
    return equal, mismatch, missing


def direct_completed_yearly_sales(
    cursor: oracledb.Cursor,
) -> dict[str, dict[str, Any]]:
    cursor.execute(
        """
        SELECT TO_CHAR(ORDERDATE, 'YYYY'), COUNT(*), SUM(REALTOTALPRICE)
        FROM DISSUSER.LF_CESHI
        WHERE ORDERDATE >= DATE '2018-01-01'
          AND ORDERDATE < DATE '2023-01-01'
          AND ORDERSTATE = 5
        GROUP BY TO_CHAR(ORDERDATE, 'YYYY')
        ORDER BY TO_CHAR(ORDERDATE, 'YYYY')
        """
    )
    return {
        year: {"order_count": order_count, "sales_amount": sales_amount}
        for year, order_count, sales_amount in cursor
    }


def apply_reconciliation(
    connections: dict[str, oracledb.Connection],
    *,
    expected_sales_sha256: str,
    expected_logistics_sha256: str,
    expected_eligible_sha256: str,
) -> dict[str, Any]:
    sales_connection = connections["sales"]
    logistics_connection = connections["logistics"]
    global_transaction_id = uuid.uuid4().hex
    format_id = 0x45524732
    branches = {
        "sales": sales_connection.xid(format_id, global_transaction_id, "sales"),
        "logistics": logistics_connection.xid(
            format_id, global_transaction_id, "logistics"
        ),
    }
    ended: set[str] = set()
    prepared: set[str] = set()
    commit_decided = False
    try:
        sales_connection.tpc_begin(branches["sales"])
        logistics_connection.tpc_begin(branches["logistics"])
        sales_cursor = sales_connection.cursor()
        logistics_cursor = logistics_connection.cursor()
        sales_owner, sales_table = resolve_table(sales_cursor, SALES)
        logistics_owner, logistics_table = resolve_table(logistics_cursor, LOGISTICS)
        if (sales_owner, sales_table) != ("DISSUSER", "LF_CESHI"):
            raise RuntimeError("sales table whitelist mismatch")
        if (logistics_owner, logistics_table) != ("EXPUSER", "LF_CESHI"):
            raise RuntimeError("logistics table whitelist mismatch")

        sales_rows = fetch_row_keys(sales_cursor, sales_owner, sales_table, "ORDERNUM")
        logistics_rows = fetch_row_keys(
            logistics_cursor, logistics_owner, logistics_table, "ORDERNUMS"
        )
        sales_counter = Counter(key for _, key in sales_rows if key is not None)
        logistics_counter = Counter(key for _, key in logistics_rows if key is not None)
        if hash_keys_with_counts(sales_counter) != expected_sales_sha256:
            raise RuntimeError(
                "sales-key fingerprint changed since dry-run; refusing delete"
            )
        if hash_keys_with_counts(logistics_counter) != expected_logistics_sha256:
            raise RuntimeError(
                "logistics-key fingerprint changed since dry-run; refusing delete"
            )
        eligible_keys = {
            key
            for key in sales_counter.keys() & logistics_counter.keys()
            if sales_counter[key] == 1 and logistics_counter[key] == 1
        }
        actual_eligible_sha256 = hash_keys(eligible_keys)
        if actual_eligible_sha256 != expected_eligible_sha256:
            raise RuntimeError(
                "eligible-key fingerprint changed since dry-run; refusing delete"
            )
        sales_delete_rowids = [
            rowid for rowid, key in sales_rows if key not in eligible_keys
        ]
        logistics_delete_rowids = [
            rowid for rowid, key in logistics_rows if key not in eligible_keys
        ]
        deleted_sales = delete_by_rowid(
            sales_cursor,
            sales_owner,
            sales_table,
            sales_delete_rowids,
        )
        deleted_logistics = delete_by_rowid(
            logistics_cursor,
            logistics_owner,
            logistics_table,
            logistics_delete_rowids,
        )
        if deleted_sales != len(sales_delete_rowids):
            raise RuntimeError("sales delete count did not match the dry-run plan")
        if deleted_logistics != len(logistics_delete_rowids):
            raise RuntimeError("logistics delete count did not match the dry-run plan")

        post_sales = fetch_row_keys(sales_cursor, sales_owner, sales_table, "ORDERNUM")
        post_logistics = fetch_row_keys(
            logistics_cursor, logistics_owner, logistics_table, "ORDERNUMS"
        )
        verify_post_state(post_sales, post_logistics, eligible_keys)
        all_null_after = {
            "sales": find_all_null_columns(sales_cursor, sales_owner, sales_table),
            "logistics": find_all_null_columns(
                logistics_cursor, logistics_owner, logistics_table
            ),
        }

        sales_connection.tpc_end(branches["sales"])
        ended.add("sales")
        logistics_connection.tpc_end(branches["logistics"])
        ended.add("logistics")
        if not sales_connection.tpc_prepare(branches["sales"]):
            raise RuntimeError("sales branch unexpectedly had nothing to commit")
        prepared.add("sales")
        if not logistics_connection.tpc_prepare(branches["logistics"]):
            raise RuntimeError("logistics branch unexpectedly had nothing to commit")
        prepared.add("logistics")
        commit_decided = True
        commit_prepared(sales_connection, branches["sales"])
        prepared.remove("sales")
        commit_prepared(logistics_connection, branches["logistics"])
        prepared.remove("logistics")
    except Exception:
        if commit_decided:
            for name in tuple(prepared):
                commit_prepared(connections[name], branches[name])
                prepared.remove(name)
        else:
            for name, connection in connections.items():
                if name not in ended:
                    try:
                        connection.tpc_end(branches[name])
                    except oracledb.Error:
                        pass
            for name, connection in connections.items():
                try:
                    connection.tpc_rollback(branches[name])
                except oracledb.Error:
                    pass
            raise

    final_sales = fetch_row_keys(
        sales_connection.cursor(), "DISSUSER", "LF_CESHI", "ORDERNUM"
    )
    final_logistics = fetch_row_keys(
        logistics_connection.cursor(), "EXPUSER", "LF_CESHI", "ORDERNUMS"
    )
    verify_post_state(final_sales, final_logistics, eligible_keys)
    return {
        "applied": True,
        "transaction": "two_phase_commit",
        "join_contract": "sales.ORDERNUM = logistics.ORDERNUMS (trimmed exact match)",
        "deleted": {
            "sales_rows": deleted_sales,
            "logistics_rows": deleted_logistics,
        },
        "remaining": {
            "sales_rows": len(final_sales),
            "logistics_rows": len(final_logistics),
            "one_to_one_pairs": len(eligible_keys),
            "eligible_keys_sha256": expected_eligible_sha256,
        },
        "all_null_columns_after_reconciliation": all_null_after,
        "secrets_logged": False,
    }


def delete_by_rowid(
    cursor: oracledb.Cursor,
    owner: str,
    table: str,
    rowids: list[str],
) -> int:
    sql = f'DELETE FROM "{owner}"."{table}" WHERE ROWID = CHARTOROWID(:1)'
    deleted = 0
    for start in range(0, len(rowids), 5_000):
        batch = rowids[start : start + 5_000]
        cursor.executemany(sql, [(rowid,) for rowid in batch])
        deleted += cursor.rowcount
    return deleted


def verify_post_state(
    sales_rows: list[tuple[str, str | None]],
    logistics_rows: list[tuple[str, str | None]],
    eligible_keys: set[str],
) -> None:
    sales_keys = [key for _, key in sales_rows]
    logistics_keys = [key for _, key in logistics_rows]
    if any(key is None for key in sales_keys + logistics_keys):
        raise RuntimeError("post-delete key set contains null values")
    if len(sales_keys) != len(set(sales_keys)):
        raise RuntimeError("post-delete sales keys are not unique")
    if len(logistics_keys) != len(set(logistics_keys)):
        raise RuntimeError("post-delete logistics keys are not unique")
    if set(sales_keys) != eligible_keys or set(logistics_keys) != eligible_keys:
        raise RuntimeError("post-delete key sets do not match the dry-run plan")


def commit_prepared(
    connection: oracledb.Connection,
    branch: oracledb.Xid,
) -> None:
    last_error: oracledb.Error | None = None
    for _attempt in range(3):
        try:
            connection.tpc_commit(branch)
            return
        except oracledb.Error as exc:
            last_error = exc
    raise RuntimeError("unable to commit a prepared Oracle branch") from last_error


def build_reconciliation_plan(
    connections: dict[str, oracledb.Connection],
) -> dict[str, Any]:
    sales_cursor = connections["sales"].cursor()
    logistics_cursor = connections["logistics"].cursor()
    sales_owner, sales_table = resolve_table(sales_cursor, SALES)
    logistics_owner, logistics_table = resolve_table(logistics_cursor, LOGISTICS)
    sales_rows = fetch_row_keys(
        sales_cursor,
        sales_owner,
        sales_table,
        "ORDERNUM",
    )
    logistics_rows = fetch_row_keys(
        logistics_cursor,
        logistics_owner,
        logistics_table,
        "ORDERNUMS",
    )
    sales_counter = Counter(key for _, key in sales_rows if key is not None)
    logistics_counter = Counter(key for _, key in logistics_rows if key is not None)
    exact_overlap = sales_counter.keys() & logistics_counter.keys()
    eligible_keys = {
        key
        for key in exact_overlap
        if sales_counter[key] == 1 and logistics_counter[key] == 1
    }
    sales_delete_count = sum(key not in eligible_keys for _, key in sales_rows)
    logistics_delete_count = sum(key not in eligible_keys for _, key in logistics_rows)
    return {
        "transaction": "read_only",
        "join_contract": "sales.ORDERNUM = logistics.ORDERNUMS (trimmed exact match)",
        "eligibility_contract": (
            "keep a key only when it occurs exactly once in each table; "
            "discard null, unmatched, duplicated, and multi-order rows"
        ),
        "tables": {
            "sales": f"{sales_owner}.{sales_table}",
            "logistics": f"{logistics_owner}.{logistics_table}",
        },
        "before": {
            "sales_rows": len(sales_rows),
            "logistics_rows": len(logistics_rows),
            "exact_overlap_keys": len(exact_overlap),
            "overlap_keys_rejected_as_non_unique": len(exact_overlap - eligible_keys),
        },
        "planned_deletion": {
            "sales_rows": sales_delete_count,
            "logistics_rows": logistics_delete_count,
        },
        "expected_after": {
            "sales_rows": len(eligible_keys),
            "logistics_rows": len(eligible_keys),
            "one_to_one_pairs": len(eligible_keys),
            "all_keys_unique_non_null": True,
        },
        "preconditions": {
            "sales_key_multiset_sha256": hash_keys_with_counts(sales_counter),
            "logistics_key_multiset_sha256": hash_keys_with_counts(logistics_counter),
            "eligible_keys_sha256": hash_keys(eligible_keys),
        },
    }


def fetch_row_keys(
    cursor: oracledb.Cursor,
    owner: str,
    table: str,
    key_column: str,
) -> list[tuple[str, str | None]]:
    key_column = checked_identifier(key_column)
    cursor.execute(
        f'SELECT ROWIDTOCHAR(ROWID), "{key_column}" FROM "{owner}"."{table}"'
    )
    return [(rowid, normalize_key(key)) for rowid, key in cursor]


def resolve_table(cursor: oracledb.Cursor, source: Source) -> tuple[str, str]:
    cursor.execute(
        """
        SELECT OWNER, TABLE_NAME
        FROM ALL_TABLES
        WHERE TABLE_NAME = :table_name
        ORDER BY CASE
                     WHEN OWNER = SYS_CONTEXT('USERENV', 'CURRENT_SCHEMA') THEN 0
                     ELSE 1
                 END,
                 OWNER
        """,
        table_name=source.table,
    )
    row = cursor.fetchone()
    if row is None:
        raise RuntimeError(f"table not found for {source.name}: {source.table}")
    return checked_identifier(row[0]), checked_identifier(row[1])


def fetch_columns(
    cursor: oracledb.Cursor,
    owner: str,
    table: str,
    columns: tuple[str, ...],
) -> dict[str, list[str | None]]:
    safe_columns = [checked_identifier(column) for column in columns]
    projection = ", ".join(f'"{column}"' for column in safe_columns)
    cursor.execute(f'SELECT {projection} FROM "{owner}"."{table}"')
    rows = cursor.fetchall()
    return {
        column: [normalize_key(row[index]) for row in rows]
        for index, column in enumerate(safe_columns)
    }


def normalize_key(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def compare_values(
    sales_column: str,
    sales_values: list[str | None],
    logistics_column: str,
    logistics_values: list[str | None],
) -> dict[str, Any]:
    sales_counter = Counter(value for value in sales_values if value is not None)
    logistics_counter = Counter(
        value for value in logistics_values if value is not None
    )
    intersection = sales_counter.keys() & logistics_counter.keys()
    sales_matching_rows = sum(sales_counter[value] for value in intersection)
    logistics_matching_rows = sum(logistics_counter[value] for value in intersection)
    overlap_is_one_to_one = all(
        sales_counter[value] == 1 and logistics_counter[value] == 1
        for value in intersection
    )
    return {
        "sales_column": sales_column,
        "logistics_column": logistics_column,
        "sales_rows": len(sales_values),
        "sales_null_rows": sales_values.count(None),
        "sales_distinct": len(sales_counter),
        "sales_duplicate_rows": sum(count - 1 for count in sales_counter.values()),
        "logistics_rows": len(logistics_values),
        "logistics_null_rows": logistics_values.count(None),
        "logistics_distinct": len(logistics_counter),
        "logistics_duplicate_rows": sum(
            count - 1 for count in logistics_counter.values()
        ),
        "intersection_distinct": len(intersection),
        "sales_matching_rows": sales_matching_rows,
        "sales_unmatched_rows": len(sales_values) - sales_matching_rows,
        "logistics_matching_rows": logistics_matching_rows,
        "logistics_unmatched_rows": len(logistics_values) - logistics_matching_rows,
        "overlap_is_one_to_one": overlap_is_one_to_one,
        "intersection_sha256": hash_keys(intersection),
    }


def profile_order_number_tokens(
    sales_values: list[str | None],
    logistics_values: list[str | None],
) -> dict[str, Any]:
    sales_counter = Counter(value for value in sales_values if value is not None)
    matched_sales_keys: set[str] = set()
    logistics_rows_by_match_count: Counter[int] = Counter()
    total_matched_references = 0
    for raw_value in logistics_values:
        tokens = {
            token for token in re.split(r"[,;，、|\s]+", raw_value or "") if token
        }
        matches = tokens & sales_counter.keys()
        logistics_rows_by_match_count[len(matches)] += 1
        matched_sales_keys.update(matches)
        total_matched_references += len(matches)
    return {
        "sales_order_rows": len(sales_values),
        "sales_order_distinct": len(sales_counter),
        "matched_sales_order_distinct": len(matched_sales_keys),
        "unmatched_sales_order_distinct": len(
            sales_counter.keys() - matched_sales_keys
        ),
        "logistics_rows": len(logistics_values),
        "logistics_rows_with_zero_matching_tokens": logistics_rows_by_match_count[0],
        "logistics_rows_with_one_matching_token": logistics_rows_by_match_count[1],
        "logistics_rows_with_multiple_matching_tokens": sum(
            count
            for match_count, count in logistics_rows_by_match_count.items()
            if match_count > 1
        ),
        "total_matched_order_references": total_matched_references,
        "matched_sales_keys_sha256": hash_keys(matched_sales_keys),
    }


def hash_keys(values: Any) -> str:
    digest = hashlib.sha256()
    for value in sorted(values):
        digest.update(value.encode("utf-8"))
        digest.update(b"\0")
    return digest.hexdigest()


def hash_keys_with_counts(values: Counter[str]) -> str:
    digest = hashlib.sha256()
    for value, count in sorted(values.items()):
        digest.update(value.encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(count).encode("ascii"))
        digest.update(b"\0")
    return digest.hexdigest()


def date_coverage(
    cursor: oracledb.Cursor,
    owner: str,
    table: str,
    column: str,
) -> dict[str, Any]:
    column = checked_identifier(column)
    cursor.execute(
        f'SELECT MIN("{column}"), MAX("{column}"), '
        f'SUM(CASE WHEN "{column}" IS NULL THEN 1 ELSE 0 END) '
        f'FROM "{owner}"."{table}"'
    )
    minimum, maximum, null_rows = cursor.fetchone()
    return {"min": minimum, "max": maximum, "null_rows": null_rows}


def find_all_null_columns(
    cursor: oracledb.Cursor,
    owner: str,
    table: str,
) -> list[str]:
    cursor.execute(
        """
        SELECT COLUMN_NAME
        FROM ALL_TAB_COLUMNS
        WHERE OWNER = :owner AND TABLE_NAME = :table_name
        ORDER BY COLUMN_ID
        """,
        owner=owner,
        table_name=table,
    )
    columns = [checked_identifier(row[0]) for row in cursor]
    all_null: list[str] = []
    for start in range(0, len(columns), 20):
        chunk = columns[start : start + 20]
        projection = ", ".join(
            f'SUM(CASE WHEN "{column}" IS NOT NULL THEN 1 ELSE 0 END)'
            for column in chunk
        )
        cursor.execute(f'SELECT {projection} FROM "{owner}"."{table}"')
        counts = cursor.fetchone()
        all_null.extend(
            column for column, count in zip(chunk, counts, strict=True) if count == 0
        )
    return all_null


def checked_identifier(value: str) -> str:
    normalized = value.upper()
    if not IDENTIFIER_RE.fullmatch(normalized):
        raise RuntimeError(f"unsafe Oracle identifier: {value!r}")
    return normalized


def json_default(value: Any) -> str:
    if isinstance(value, (date, datetime, Decimal)):
        return str(value)
    raise TypeError(f"unsupported JSON value: {type(value).__name__}")


if __name__ == "__main__":
    main()
