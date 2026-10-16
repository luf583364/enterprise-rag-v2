"""Exact record predicates over canonical rows; document dates are never row dates."""

import re
from collections.abc import Iterable
from datetime import date, datetime
from typing import TypeVar

from app.domain.db.slots import extract_slots
from app.domain.generation.evidence_table import parse_evidence_table_row, project_evidence_table

_GRADE_HEADERS = {"牌号", "产品牌号", "商品牌号", "型号", "产品型号", "brandnumber"}
_ORDER_HEADERS = {"订单号", "订单编号", "ordernum", "ordernums", "ordernumber"}
_ORDER_DATE_HEADERS = {"订单日期", "销售日期", "orderdate", "salesdate"}
_HEADER_PUNCTUATION = re.compile(r"[\s_\-]+")
_RowItem = TypeVar("_RowItem")


class RecordQueryUnavailable(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def filter_record_rows(
    query: str,
    items: Iterable[_RowItem],
    *,
    start: date | None,
    end: date | None,
) -> tuple[_RowItem, ...]:
    """Return the original source items, retaining every line and citation identity."""
    slots = extract_slots(query)
    if slots.is_record_range:
        value, headers = slots.brand_number, _GRADE_HEADERS
        if start is None or end is None:
            raise RecordQueryUnavailable("RECORD_TIME_SCOPE_MISSING")
    elif slots.order_number:
        value, headers = slots.order_number, _ORDER_HEADERS
    else:
        raise RecordQueryUnavailable("RECORD_IDENTIFIER_MISSING")
    matched, tables = [], set()
    for index, item in enumerate(items):
        row = parse_evidence_table_row(item, fallback_row_id=f"row:{index}")
        if row is None:
            continue
        positions = [i for i, h in enumerate(row.headers) if _header(h) in headers]
        if len(positions) != 1:
            continue
        if row.cells[positions[0]].strip().casefold() != value.casefold():
            continue
        tables.add((row.file_id, row.table_id, row.headers))
        if start is not None or end is not None:
            if start is None or end is None or start > end:
                raise RecordQueryUnavailable("RECORD_TIME_SCOPE_INVALID")
            dates = [i for i, h in enumerate(row.headers) if _header(h) in _ORDER_DATE_HEADERS]
            if not dates:
                raise RecordQueryUnavailable("RECORD_ORDER_DATE_FIELD_MISSING")
            if len(dates) != 1:
                raise RecordQueryUnavailable("RECORD_ORDER_DATE_FIELD_AMBIGUOUS")
            parsed = _date(row.cells[dates[0]])
            if parsed is None:
                raise RecordQueryUnavailable("RECORD_ORDER_DATE_VALUE_INVALID")
            if not start <= parsed <= end:
                continue
        matched.append(item)
    if len(tables) > 1:
        raise RecordQueryUnavailable("RECORD_TABLE_BINDING_AMBIGUOUS")
    if (
        matched
        and project_evidence_table(
            query, matched, require_query_match=False, require_all_fields=True
        )
        is None
    ):
        raise RecordQueryUnavailable("RECORD_REQUESTED_FIELDS_UNAVAILABLE")
    return tuple(matched)


def _header(value: str) -> str:
    return _HEADER_PUNCTUATION.sub("", value.strip().casefold())


def _date(value: str) -> date | None:
    try:
        return datetime.fromisoformat(value.strip()).date()
    except ValueError:
        pass
    for pattern in ("%Y-%m-%d", "%Y/%m/%d", "%Y年%m月%d日", "%Y%m%d"):
        try:
            return datetime.strptime(value.strip(), pattern).date()
        except ValueError:
            continue
    return None
