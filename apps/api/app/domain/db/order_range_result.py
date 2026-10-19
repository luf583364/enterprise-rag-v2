"""Validate the bounded raw observation before ordinary row de-duplication."""

from app.domain.db.order_range_catalog import RANGE_COLUMNS
from app.domain.db.order_range_query import HEADER_FIELDS, ORDER_RANGE_ROW_LIMIT


def validate_order_range_rows(rows):
    if not rows or any(len(row) != len(RANGE_COLUMNS) for row in rows):
        raise ValueError("ORDER_RANGE_QUALITY_PROOF_MISSING")
    values = [dict(zip(RANGE_COLUMNS, row, strict=True)) for row in rows]
    counts = {(row["invalid_count"], row["matched_count"]) for row in values}
    if len(counts) != 1:
        raise ValueError("ORDER_RANGE_QUALITY_PROOF_CONFLICT")
    invalid, count = next(iter(counts))
    if invalid != 0:
        raise ValueError("ORDER_RANGE_DATE_OR_JOIN_INVALID")
    if count is None or count < 0 or int(count) != count or count > ORDER_RANGE_ROW_LIMIT:
        raise ValueError("ORDER_RANGE_ROW_BUDGET_EXCEEDED")
    if count == 0:
        if len(rows) != 1 or any(values[0][key] is not None for key in RANGE_COLUMNS[:-2]):
            raise ValueError("ORDER_RANGE_EMPTY_PROOF_INVALID")
        return
    if len(rows) != count:
        raise ValueError("ORDER_RANGE_RESULT_INCOMPLETE")
    if len({row["item_id"] for row in values}) != count:
        raise ValueError("ORDER_RANGE_DUPLICATE_ITEM")
    orders = {}
    for row in values:
        if row["item_id"] is None or row["order_id"] is None or row["order_date"] is None:
            raise ValueError("ORDER_RANGE_DATE_OR_JOIN_INVALID")
        header = tuple(row[key] for key in HEADER_FIELDS)
        if row["order_id"] in orders and orders[row["order_id"]] != header:
            raise ValueError("ORDER_RANGE_HEADER_CONFLICT")
        orders[row["order_id"]] = header
