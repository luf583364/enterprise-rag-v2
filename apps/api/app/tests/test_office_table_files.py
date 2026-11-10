"""Actual file roundtrips; intentionally no API, grant, model or Agent substitution."""

import io
from hashlib import sha256

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font
from openpyxl.worksheet.table import Table as ExcelTable

from app.infrastructure.office_table_files import (
    TableArea,
    read_csv_table,
    read_xlsx_table,
    write_table_candidate,
)
from app.infrastructure.office_table_operations import (
    SourceRow,
    Table,
    concat_tables,
    left_enrich,
    reconcile_tables,
)


def xlsx(rows, configure=lambda ws: None):
    book = Workbook()
    book.active.title = "台账"
    for row in rows:
        book.active.append(row)
    configure(book.active)
    stream = io.BytesIO()
    book.save(stream)
    book.close()
    return stream.getvalue()


def test_actual_xlsx_csv_merge_enrich_reconcile_and_new_file(tmp_path):
    base_bytes = xlsx([["编号", "数量"], ["001", 0], ["002", False], ["001", 7], ["缺失", 9]])
    base_hash = sha256(base_bytes).hexdigest()
    base = read_xlsx_table(
        base_bytes, source_ref="base.xlsx", sheet="台账", area=TableArea(1, 2, 5, 1, 2)
    )
    csv_bytes = "客户编码,姓名\r\n001,张三\r\n002,李四\r\n002,另一条记录\r\n".encode("utf-8-sig")
    source = read_csv_table(csv_bytes, source_ref="source.csv", area=TableArea(1, 2, 4, 1, 2))
    merged = concat_tables([base.table, source.table], mappings=[{}, {"客户编码": "编号"}])
    assert len(merged.table.rows) == 7
    result = left_enrich(
        base.table, source.table, keys={"编号": "客户编码"}, mapping={"姓名": "客户姓名"}
    )
    assert len(result.table.rows) == 4 and len(result.matches) == 2
    assert [r.values["客户姓名"] for r in result.table.rows] == ["张三", None, "张三", None]
    assert [r.values["数量"] for r in result.table.rows] == [0, False, 7, 9]
    assert result.table.rows[1].values["数量"] is False
    checked = reconcile_tables(
        base.table, source.table, keys={"编号": "客户编码"}, mapping={"数量": "姓名"}
    )
    assert {i.code for i in checked.issues} >= {"duplicate_key", "left_only"}
    data = write_table_candidate({"补列结果": result.table, "合并结果": merged.table})
    output = tmp_path / "result.xlsx"
    output.write_bytes(data)
    book = load_workbook(output, data_only=False)
    try:
        assert book["补列结果"].max_row == 5
        assert book["补列结果"]["A2"].value == "001"
        assert book["补列结果"]["B3"].value is False
        assert book["合并结果"].max_row == 8
        assert list(book["来源明细"].values)[1] == ("补列结果", 2, "base.xlsx", "台账", 2)
    finally:
        book.close()
    assert base.input_sha256 == base_hash == sha256(base_bytes).hexdigest()
    assert result.verification_state == "unverified"


def test_csv_preserves_quoted_newlines_spaces_and_physical_start_lines():
    raw = 'ID,姓名\r\n001,"张\r\n三"\r\n 002 ,false\r\n'.encode()
    parsed = read_csv_table(raw, source_ref="a", area=TableArea(1, 2, 3, 1, 2))
    assert parsed.table.rows[0].values == {"ID": "001", "姓名": "张\r\n三"}
    assert parsed.table.rows[1].values == {"ID": " 002 ", "姓名": "false"}
    assert [r.row_number for r in parsed.table.rows] == [2, 4]


@pytest.mark.parametrize(
    "raw,error",
    [
        (b"a,b\n1\n", "ragged"),
        (b"a,a\n1,2\n", "headers"),
        (b'a,b\n"unclosed,2', "structure"),
        (b"a,b\n1,\x00\n", "nul"),
        (b"a,b\n1,\xff\n", "decode"),
    ],
)
def test_csv_rejects_ambiguous_or_corrupt_records(raw, error):
    with pytest.raises(ValueError, match=error):
        read_csv_table(raw, source_ref="a", area=TableArea(1, 2, 2, 1, 2))


def test_selected_formulas_never_use_stale_cache_and_original_styles_remain():
    def style(ws):
        ws["A2"].number_format = "0000"
        ws["A2"].font = Font(bold=True)

    data = xlsx([["编号", "数量", "汇总"], [12, 0, "=SUM(B2:B2)"]], style)
    selected = read_xlsx_table(data, source_ref="a", sheet="台账", area=TableArea(1, 2, 2, 1, 2))
    assert selected.table.rows[0].values["编号"] == 12
    assert selected.number_formats[0][0] == "0000"
    candidate = write_table_candidate(
        {"结果": selected.table}, number_formats={("结果", 2, "编号"): "0000"}
    )
    book = load_workbook(io.BytesIO(candidate))
    assert book["结果"]["A2"].number_format == "0000"
    book.close()
    with pytest.raises(ValueError, match="formula_or_error"):
        read_xlsx_table(data, source_ref="a", sheet="台账", area=TableArea(1, 2, 2, 1, 3))
    original = load_workbook(io.BytesIO(data))
    assert original["台账"]["A2"].font.bold and original["台账"]["C2"].value == "=SUM(B2:B2)"
    original.close()  # This proves immutable input, not mode-B copy/edit preservation.


@pytest.mark.parametrize(
    "configure,error",
    [
        (lambda ws: setattr(ws.row_dimensions[2], "hidden", True), "hidden"),
        (lambda ws: ws.column_dimensions.group("A", "B", hidden=True), "hidden"),
        (lambda ws: ws.merge_cells("A2:B2"), "merged"),
        (
            lambda ws: ws.add_table(
                ExcelTable(displayName="Ledger", ref="A1:B2", totalsRowCount=1)
            ),
            "totals",
        ),
    ],
)
def test_hidden_merged_totals_are_not_silently_included(configure, error):
    data = xlsx([["id", "v"], ["001", 7]], configure)
    with pytest.raises(ValueError, match=error):
        read_xlsx_table(data, source_ref="a", sheet="台账", area=TableArea(1, 2, 2, 1, 2))


def test_text_formula_injection_stays_text_in_actual_output():
    row = SourceRow({"=header": '=HYPERLINK("https://invalid")'}, "src", "CSV", 2)
    data = write_table_candidate({"结果": Table(("=header",), (row,))})
    book = load_workbook(io.BytesIO(data), data_only=False)
    assert book["结果"]["A1"].data_type == "s"
    assert book["结果"]["A2"].data_type == "s"
    assert book["结果"]["A2"].value == row.values["=header"]
    book.close()


def test_limits_reject_instead_of_truncating():
    with pytest.raises(ValueError, match="area_invalid"):
        TableArea(1, 2, 10001, 1, 2)
    with pytest.raises(ValueError, match="value_unsupported"):
        write_table_candidate(
            {"结果": Table(("v",), (SourceRow({"v": "a" * 32768}, "src", "CSV", 2),))}
        )
    with pytest.raises(ValueError, match="budget_or_identity"):
        read_csv_table(b"a" * (8 * 1024 * 1024 + 1), source_ref="a", area=TableArea(1, 2, 2, 1, 1))


def test_large_numeric_identifier_is_not_silently_rounded_on_write():
    with pytest.raises(ValueError, match="roundtrip_changed_value"):
        write_table_candidate(
            {"结果": Table(("id",), (SourceRow({"id": 1234567890123456789}, "src", "CSV", 2),))}
        )


def test_float_to_integer_drift_is_rejected_without_an_approved_normalization():
    with pytest.raises(ValueError, match="roundtrip_changed_value"):
        write_table_candidate({"结果": Table(("v",), (SourceRow({"v": 1.0}, "src", "CSV", 2),))})


def test_output_resource_budget_is_checked_before_workbook_allocation(monkeypatch):
    def must_not_allocate():
        pytest.fail("Allocated before checking output budget")

    monkeypatch.setattr("app.infrastructure.office_table_files.Workbook", must_not_allocate)
    row = SourceRow({"v": "x" * 32767}, "src", "CSV", 2)
    with pytest.raises(ValueError, match="text_budget"):
        write_table_candidate({"结果": Table(("v",), (row,) * 300)})
    columns = tuple(f"c{i}" for i in range(128))
    with pytest.raises(ValueError, match="cell_budget"):
        write_table_candidate({"结果": Table(columns, (SourceRow({}, "src", "CSV", 2),) * 1000)})
