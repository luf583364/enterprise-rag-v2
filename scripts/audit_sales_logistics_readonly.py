#!/usr/bin/env python3
"""Read-only Oracle audit for sales/logistics schema, grain, and join risk.

There is no mutation mode and no SQL/table/column input. Output contains only
dictionary metadata, aggregate statistics, and deterministic content fingerprints.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
API_ROOT = REPO_ROOT / "apps" / "api"
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from app.core.app_config import AppConfig, DatabaseSlotConfig, get_app_config  # noqa: E402

_IDENTIFIER_RE = re.compile(r"^[A-Z][A-Z0-9_$#]{0,127}$")
_DATE_FIELDS = (
    "PICK_DATE",
    "LEAVE_OUT_DATE",
    "DELIVERY_TIME",
    "ORDER_DATE",
    "ADD_TIME",
    "OUT_TIME",
)
_TIMESTAMP_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%Y-%m-%dT%H:%M:%S",
)


@dataclass(frozen=True)
class ColumnShape:
    name: str
    data_type: str
    nullable: bool
    position: int
    char_length: int | None = None
    precision: int | None = None
    scale: int | None = None


@dataclass(frozen=True)
class TableShape:
    owner: str
    name: str
    columns: tuple[ColumnShape, ...]

    @property
    def column_names(self) -> frozenset[str]:
        return frozenset(column.name for column in self.columns)


@dataclass(frozen=True)
class RoleSignature:
    required: frozenset[str]


ROLE_SIGNATURES: Mapping[str, RoleSignature] = {
    "sales": RoleSignature(
        required=frozenset(
            {
                "ORDER_NUM",
                "ORDER_DATE",
                "SALE_COUNT",
                "TOTAL_AMOUNT",
                "REAL_TOTAL_PRICE",
            }
        ),
    ),
    "logistics": RoleSignature(
        required=frozenset(
            {
                "EXPRESS_NUM",
                "ORDER_NUM",
                "TRANSPORT_TONNE",
                "PICK_DATE",
                "DELIVERY_TIME",
            }
        ),
    ),
}


def checked_identifier(value: str) -> str:
    normalized = value.strip().upper()
    if not _IDENTIFIER_RE.fullmatch(normalized):
        raise ValueError("unsafe Oracle dictionary identifier")
    return normalized


def quoted_identifier(value: str) -> str:
    return f'"{checked_identifier(value)}"'


def validate_audit_slot(slot_name: str, slot: DatabaseSlotConfig) -> None:
    if not slot.enabled:
        raise RuntimeError(f"database slot {slot_name!r} is disabled")
    if slot.driver != "oracle+oracledb":
        raise RuntimeError(f"database slot {slot_name!r} is not Oracle")
    if not slot.readonly:
        raise RuntimeError(f"database slot {slot_name!r} must declare readonly=true")
    if not slot.is_complete or not slot.password:
        raise RuntimeError(f"database slot {slot_name!r} is incomplete")
    if slot.user.strip().upper() in {"SYS", "SYSTEM"}:
        raise RuntimeError(
            f"database slot {slot_name!r} uses a privileged Oracle account"
        )


def resolve_slot(config: AppConfig, slot_name: str) -> DatabaseSlotConfig:
    slot = config.databases.get(slot_name)
    if slot is None:
        raise RuntimeError(f"database slot {slot_name!r} is not configured")
    validate_audit_slot(slot_name, slot)
    return slot


def resolve_dsn(slot: DatabaseSlotConfig) -> str:
    if slot.dsn:
        return slot.dsn
    service = slot.service_name or slot.database
    if service:
        return f"{slot.host}:{slot.port}/{service}"
    return f"{slot.host}:{slot.port}:{slot.sid}"


def discard_connection(connection: Any) -> None:
    try:
        connection.rollback()
    finally:
        connection.close()


class ReadOnlyOracleSession:
    """Set read-only mode and guarantee rollback/close on every exit path."""

    def __init__(self, connection: Any) -> None:
        self.connection = connection

    def __enter__(self) -> Any:
        try:
            cursor = self.connection.cursor()
        except Exception:
            discard_connection(self.connection)
            raise
        try:
            cursor.execute("SET TRANSACTION READ ONLY")
        except Exception:
            discard_connection(self.connection)
            raise
        finally:
            cursor.close()
        return self.connection

    def __exit__(self, _exc_type: Any, _exc: Any, _traceback: Any) -> None:
        discard_connection(self.connection)


def connect_readonly(oracledb: Any, slot: DatabaseSlotConfig) -> ReadOnlyOracleSession:
    connection = oracledb.connect(
        user=slot.user,
        password=slot.password,
        dsn=resolve_dsn(slot),
    )
    try:
        connection.call_timeout = max(1, slot.query_timeout) * 1000
    except Exception:
        discard_connection(connection)
        raise
    return ReadOnlyOracleSession(connection)


def fetch_table_shapes(connection: Any) -> tuple[TableShape, ...]:
    cursor = connection.cursor()
    try:
        cursor.execute(
            """
            SELECT c.owner, c.table_name, c.column_name, c.data_type,
                   c.nullable, c.column_id, c.char_length,
                   c.data_precision, c.data_scale
              FROM all_tab_columns c
              JOIN all_tables t
                ON t.owner = c.owner AND t.table_name = c.table_name
             WHERE c.owner = SYS_CONTEXT('USERENV', 'CURRENT_SCHEMA')
             ORDER BY c.owner, c.table_name, c.column_id
            """
        )
        return table_shapes_from_rows(cursor)
    finally:
        cursor.close()


def table_shapes_from_rows(rows: Iterable[Sequence[Any]]) -> tuple[TableShape, ...]:
    """Build safe shapes, excluding an entire table when any identifier is unsafe."""

    grouped: dict[tuple[str, str], list[ColumnShape]] = defaultdict(list)
    invalid_tables: set[tuple[str, str]] = set()
    for row in rows:
        owner, table, column, data_type, nullable, position, *type_details = row
        try:
            key = (checked_identifier(str(owner)), checked_identifier(str(table)))
        except ValueError:
            continue
        try:
            column_name = checked_identifier(str(column))
        except ValueError:
            invalid_tables.add(key)
            continue
        grouped[key].append(
            ColumnShape(
                column_name,
                str(data_type),
                str(nullable).upper() == "Y",
                int(position),
                int(type_details[0])
                if type_details and type_details[0] is not None
                else None,
                int(type_details[1])
                if len(type_details) > 1 and type_details[1] is not None
                else None,
                int(type_details[2])
                if len(type_details) > 2 and type_details[2] is not None
                else None,
            )
        )
    return tuple(
        TableShape(owner, table, tuple(columns))
        for (owner, table), columns in sorted(grouped.items())
        if (owner, table) not in invalid_tables
    )


def select_table(shapes: Sequence[TableShape], role: str) -> TableShape:
    signature = ROLE_SIGNATURES[role]
    candidates = [
        shape for shape in shapes if signature.required.issubset(shape.column_names)
    ]
    if not candidates:
        raise RuntimeError(f"no Oracle table satisfies the {role} field signature")
    if len(candidates) != 1:
        identities = ", ".join(f"{shape.owner}.{shape.name}" for shape in candidates)
        raise RuntimeError(f"ambiguous {role} table candidates: {identities}")
    return candidates[0]


def fetch_table_controls(connection: Any, shape: TableShape) -> dict[str, int]:
    cursor = connection.cursor()
    try:
        cursor.execute(
            """
            SELECT
              (SELECT COUNT(*) FROM all_constraints
                WHERE owner = :owner AND table_name = :table_name),
              (SELECT COUNT(*) FROM all_indexes
                WHERE owner = :owner AND table_name = :table_name),
              (SELECT num_rows FROM all_tables
                WHERE owner = :owner AND table_name = :table_name),
              (SELECT TO_CHAR(last_analyzed, 'YYYY-MM-DD HH24:MI:SS') FROM all_tables
                WHERE owner = :owner AND table_name = :table_name)
            FROM dual
            """,
            owner=shape.owner,
            table_name=shape.name,
        )
        constraints, indexes, estimated_rows, last_analyzed = cursor.fetchone()
        return {
            "constraint_count": int(constraints),
            "index_count": int(indexes),
            "estimated_row_count": int(estimated_rows)
            if estimated_rows is not None
            else None,
            "statistics_last_analyzed": str(last_analyzed) if last_analyzed else None,
        }
    finally:
        cursor.close()


def stream_projection(
    connection: Any,
    shape: TableShape,
    columns: Sequence[str],
    *,
    batch_size: int = 2_000,
) -> Iterator[tuple[Any, ...]]:
    normalized = tuple(checked_identifier(column) for column in columns)
    if not set(normalized).issubset(shape.column_names):
        raise RuntimeError("audit projection is absent from discovered table")
    projection = ", ".join(quoted_identifier(column) for column in normalized)
    relation = f"{quoted_identifier(shape.owner)}.{quoted_identifier(shape.name)}"
    cursor = connection.cursor()
    cursor.arraysize = batch_size
    try:
        cursor.execute(f"SELECT {projection} FROM {relation}")
        while rows := cursor.fetchmany(batch_size):
            yield from (tuple(row) for row in rows)
    finally:
        cursor.close()


def normalize_key(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def parse_timestamp(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())
    normalized = normalize_key(value)
    if normalized is None:
        return None
    for pattern in _TIMESTAMP_FORMATS:
        try:
            return datetime.strptime(normalized, pattern)
        except ValueError:
            continue
    return None


def timestamp_profile(values: Iterable[Any]) -> dict[str, Any]:
    valid: list[datetime] = []
    null_count = invalid_count = 0
    for value in values:
        if normalize_key(value) is None:
            null_count += 1
        elif (parsed := parse_timestamp(value)) is None:
            invalid_count += 1
        else:
            valid.append(parsed)
    return {
        "valid_count": len(valid),
        "null_count": null_count,
        "invalid_count": invalid_count,
        "minimum": min(valid).isoformat(sep=" ") if valid else None,
        "maximum": max(valid).isoformat(sep=" ") if valid else None,
    }


def fingerprint_counter(counter: Counter[str]) -> str:
    digest = hashlib.sha256()
    for value, count in sorted(counter.items()):
        token_digest = hashlib.sha256(value.encode("utf-8")).hexdigest()
        digest.update(f"{token_digest}:{count}\n".encode("ascii"))
    return f"sha256:{digest.hexdigest()}"


def build_profile(
    sales_rows: Iterable[tuple[Any, Any]],
    logistics_rows: Iterable[tuple[Any, ...]],
) -> dict[str, Any]:
    sales_orders: Counter[str] = Counter()
    sales_dates: list[Any] = []
    for raw_order, order_date in sales_rows:
        if (order := normalize_key(raw_order)) is not None:
            sales_orders[order] += 1
        sales_dates.append(order_date)

    shipment_rows: Counter[str] = Counter()
    logistics_order_rows: Counter[str] = Counter()
    bridge_pairs: set[tuple[str, str]] = set()
    date_values: dict[str, list[Any]] = {field: [] for field in _DATE_FIELDS}
    logistics_row_count = 0
    for row in logistics_rows:
        if len(row) != 2 + len(_DATE_FIELDS):
            raise ValueError("unexpected logistics audit projection width")
        logistics_row_count += 1
        shipment = normalize_key(row[0])
        order = normalize_key(row[1])
        if shipment is not None:
            shipment_rows[shipment] += 1
        if order is not None:
            logistics_order_rows[order] += 1
        if shipment is not None and order is not None:
            bridge_pairs.add((order, shipment))
        for index, field in enumerate(_DATE_FIELDS, start=2):
            date_values[field].append(row[index])

    shipments_by_order: dict[str, set[str]] = defaultdict(set)
    orders_by_shipment: dict[str, set[str]] = defaultdict(set)
    for order, shipment in bridge_pairs:
        shipments_by_order[order].add(shipment)
        orders_by_shipment[shipment].add(order)
    shared = set(sales_orders) & set(logistics_order_rows)
    matched_sales = sum(sales_orders[order] for order in shared)
    matched_logistics = sum(logistics_order_rows[order] for order in shared)

    return {
        "sales": {
            "row_count": len(sales_dates),
            "non_null_order_count": sum(sales_orders.values()),
            "unique_order_count": len(sales_orders),
            "order_date": timestamp_profile(sales_dates),
            "order_key_fingerprint": fingerprint_counter(sales_orders),
        },
        "logistics": {
            "row_count": logistics_row_count,
            "non_null_shipment_count": sum(shipment_rows.values()),
            "unique_shipment_count": len(shipment_rows),
            "duplicate_shipment_group_count": sum(
                count > 1 for count in shipment_rows.values()
            ),
            "max_rows_per_shipment": max(shipment_rows.values(), default=0),
            "non_null_order_count": sum(logistics_order_rows.values()),
            "unique_order_count": len(logistics_order_rows),
            "shipment_key_fingerprint": fingerprint_counter(shipment_rows),
            "order_key_fingerprint": fingerprint_counter(logistics_order_rows),
            "dates": {
                field: timestamp_profile(date_values[field]) for field in _DATE_FIELDS
            },
        },
        "order_shipment_bridge": {
            "distinct_pair_count": len(bridge_pairs),
            "orders_with_multiple_shipments": sum(
                len(shipments) > 1 for shipments in shipments_by_order.values()
            ),
            "max_shipments_per_order": max(
                (len(shipments) for shipments in shipments_by_order.values()), default=0
            ),
            "shipments_with_multiple_orders": sum(
                len(orders) > 1 for orders in orders_by_shipment.values()
            ),
            "max_orders_per_shipment": max(
                (len(orders) for orders in orders_by_shipment.values()), default=0
            ),
            "order_cell_treated_as_atomic": True,
        },
        "join_risk": {
            "shared_order_key_count": len(shared),
            "matched_sales_row_count": matched_sales,
            "unmatched_sales_row_count": len(sales_dates) - matched_sales,
            "matched_logistics_row_count": matched_logistics,
            "unmatched_logistics_row_count": logistics_row_count - matched_logistics,
            "direct_join_row_count": sum(
                sales_orders[order] * logistics_order_rows[order] for order in shared
            ),
            "max_order_head_raw_row_amplification": max(
                (logistics_order_rows[order] for order in shared), default=0
            ),
            "max_order_head_distinct_shipment_amplification": max(
                (len(shipments_by_order[order]) for order in shared), default=0
            ),
        },
    }


def table_summary(connection: Any, shape: TableShape) -> dict[str, Any]:
    return {
        "owner": shape.owner,
        "table": shape.name,
        "columns": [
            {
                "name": column.name,
                "data_type": column.data_type,
                "nullable": column.nullable,
                "position": column.position,
                "char_length": column.char_length,
                "precision": column.precision,
                "scale": column.scale,
            }
            for column in shape.columns
        ],
        **fetch_table_controls(connection, shape),
    }


def probe_source(
    connection: Any, slot_name: str, slot: DatabaseSlotConfig
) -> dict[str, Any]:
    cursor = connection.cursor()
    try:
        cursor.execute(
            "SELECT SYS_CONTEXT('USERENV', 'CURRENT_SCHEMA'), "
            "SYS_CONTEXT('USERENV', 'SERVICE_NAME'), "
            "SYS_CONTEXT('USERENV', 'DB_UNIQUE_NAME'), "
            "TO_CHAR(SYSTIMESTAMP AT TIME ZONE 'UTC', "
            '\'YYYY-MM-DD"T"HH24:MI:SS.FF6"Z"\') FROM dual'
        )
        schema, service, database_name, observed_at = cursor.fetchone()
        return {
            "slot": slot_name,
            "driver": slot.driver,
            "current_schema": str(schema),
            "service_name": str(service),
            "database_unique_name": str(database_name),
            "database_observed_at_utc": str(observed_at),
            "client_observed_at_utc": datetime.now(UTC).isoformat(),
            "configured_readonly": slot.readonly,
        }
    finally:
        cursor.close()


def init_oracle_client(oracledb: Any, slots: Sequence[DatabaseSlotConfig]) -> None:
    lib_dirs = {
        slot.oracle_client_lib_dir.strip()
        for slot in slots
        if slot.oracle_client_lib_dir.strip()
    }
    if len(lib_dirs) > 1:
        raise RuntimeError(
            "Oracle audit slots use different client library directories"
        )
    if lib_dirs:
        oracledb.init_oracle_client(lib_dir=str(Path(next(iter(lib_dirs)))))


def run_audit(
    mode: str,
    *,
    sales_slot_name: str = "sales_db",
    logistics_slot_name: str = "express_db",
    config: AppConfig | None = None,
) -> dict[str, Any]:
    if mode not in {"probe", "schema", "profile"}:
        raise ValueError("unsupported audit mode")
    app_config = config or get_app_config()
    sales_slot = resolve_slot(app_config, sales_slot_name)
    logistics_slot = resolve_slot(app_config, logistics_slot_name)

    import oracledb

    init_oracle_client(oracledb, (sales_slot, logistics_slot))
    with connect_readonly(oracledb, sales_slot) as sales_connection:
        with connect_readonly(oracledb, logistics_slot) as logistics_connection:
            output: dict[str, Any] = {
                "audit_version": "sales_logistics_readonly_v1",
                "mode": mode,
                "readonly_guarantee": {
                    "configuration_required": True,
                    "transaction_read_only": True,
                    "rollback_on_exit": True,
                    "mutation_command_available": False,
                    "cross_source_atomic_snapshot": False,
                },
                "sources": {
                    "sales": probe_source(
                        sales_connection, sales_slot_name, sales_slot
                    ),
                    "logistics": probe_source(
                        logistics_connection, logistics_slot_name, logistics_slot
                    ),
                },
            }
            if mode == "probe":
                return output

            sales_shape = select_table(fetch_table_shapes(sales_connection), "sales")
            logistics_shape = select_table(
                fetch_table_shapes(logistics_connection), "logistics"
            )
            output["schema"] = {
                "sales": table_summary(sales_connection, sales_shape),
                "logistics": table_summary(logistics_connection, logistics_shape),
            }
            if mode == "schema":
                return output

            output["profile"] = build_profile(
                stream_projection(
                    sales_connection, sales_shape, ("ORDER_NUM", "ORDER_DATE")
                ),
                stream_projection(
                    logistics_connection,
                    logistics_shape,
                    ("EXPRESS_NUM", "ORDER_NUM", *_DATE_FIELDS),
                ),
            )
            return output


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read-only Oracle sales/logistics schema and grain audit"
    )
    parser.add_argument("mode", choices=("probe", "schema", "profile"))
    parser.add_argument("--sales-slot", default="sales_db")
    parser.add_argument("--logistics-slot", default="express_db")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    result = run_audit(
        args.mode,
        sales_slot_name=args.sales_slot,
        logistics_slot_name=args.logistics_slot,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
