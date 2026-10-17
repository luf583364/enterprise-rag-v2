"""Record predicates apply to row fields, preserving original Evidence identities."""

from datetime import date

import pytest

from app.domain.retrieval.evidence import EvidenceItem
from app.domain.retrieval.record_query import filter_record_rows, RecordQueryUnavailable


def _row(grade="T03", when="2026-10-15", *, date_header="订单日期", row_id="r1"):
    return EvidenceItem(
        text=f"headers: 牌号 / {date_header} / 数量 / 销售单价 USD / 备注\n"
        f"row: 牌号={grade}; {date_header}={when}; 数量=56; 销售单价 USD=1275; 备注=T03",
        source_type="chunk",
        kb_id="kb",
        file_id="file",
        file_name="records.xlsx",
        table_id="table:1",
        row_id=row_id,
        score=0.9,
    )


def _filter(query, rows):
    return filter_record_rows(query, rows, start=date(2026, 10, 1), end=date(2026, 10, 31))


@pytest.mark.parametrize("grade", ["T03", "Y40", "ZT7H"])
def test_grade_and_date_are_both_exact_predicates(grade):
    first = _row(grade, "2026-10-01")
    last = _row(grade, "2026-10-31", row_id="r2")
    rows = [
        first,
        last,
        _row(grade, "2026-09-30", row_id="r3"),
        _row(grade + "0", row_id="r4"),
        _row("OTHER", row_id="r5"),
    ]
    result = _filter(f"查询牌号 {grade} 的订单记录，输出数量、销售单价。", rows)
    assert result == (first, last)
    assert result[0] is first


@pytest.mark.parametrize("header", ["交期", "装船日期", "文档日期"])
def test_other_date_columns_never_substitute_order_date(header):
    with pytest.raises(RecordQueryUnavailable, match="RECORD_ORDER_DATE_FIELD_MISSING"):
        _filter("查询牌号 T03 的订单记录，输出数量。", [_row(date_header=header)])


@pytest.mark.parametrize("value", ["", "-", "2026/99/01", "10月15日"])
def test_unparseable_or_incomplete_row_dates_are_not_silently_dropped(value):
    with pytest.raises(RecordQueryUnavailable, match="RECORD_ORDER_DATE_VALUE_INVALID"):
        _filter("查询牌号 T03 的订单记录，输出数量。", [_row(when=value)])


def test_missing_requested_field_does_not_return_a_smaller_field_set():
    with pytest.raises(RecordQueryUnavailable, match="RECORD_REQUESTED_FIELDS_UNAVAILABLE"):
        _filter("查询牌号 T03 的订单记录，输出数量、采购总额。", [_row()])


def test_time_supplement_does_not_become_an_output_column():
    query = "查询牌号 T03 的订单记录，输出数量、销售单价。\n本目标补充：时间范围：2026-10-01 至 2026-10-31"
    row = _row()
    assert _filter(query, [row]) == (row,)


def test_multiple_matching_tables_require_explicit_binding():
    rows = [_row(), _row(row_id="r2").model_copy(update={"file_id": "other-file"})]
    with pytest.raises(RecordQueryUnavailable, match="RECORD_TABLE_BINDING_AMBIGUOUS"):
        _filter("查询牌号 T03 的订单记录，输出数量。", rows)


def test_range_cannot_execute_without_both_time_bounds():
    with pytest.raises(RecordQueryUnavailable, match="RECORD_TIME_SCOPE_MISSING"):
        filter_record_rows("查询牌号 T03 的订单记录", [_row()], start=None, end=None)


@pytest.mark.parametrize("value", ["2026-10-15 09:30:00", "2026/10/15", "20261015", "46310"])
def test_canonical_business_dates_support_source_encodings(value):
    row = _row(when=value)
    assert _filter("查询牌号 T03 的订单记录，输出数量。", [row]) == (row,)


def test_sales_record_predicate_does_not_change_legacy_type_or_product_properties():
    from app.domain.db.slots import extract_slots

    slots = extract_slots("查询牌号 Y40 的销售明细")
    assert slots.query_type == "brand_info"
    assert slots.is_record_range
    assert not extract_slots("牌号 Y40 的销售渠道有哪些").is_record_range
    row = _row(grade="Y40")
    assert _filter("查询牌号 Y40 的销售明细，输出数量。", [row]) == (row,)
