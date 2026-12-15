"""Keep XLSX output checks used by governed query exports."""

import io

import pytest
from openpyxl import load_workbook

from app.infrastructure.office_table_files import write_table_candidate
from app.infrastructure.office_table_operations import SourceRow, Table


def test_text_formula_injection_stays_text_in_actual_output():
    row = SourceRow({"=header": '=HYPERLINK("https://invalid")'}, "src", "CSV", 2)
    data = write_table_candidate({"结果": Table(("=header",), (row,))})
    book = load_workbook(io.BytesIO(data), data_only=False)
    assert book["结果"]["A1"].data_type == "s"
    assert book["结果"]["A2"].data_type == "s"
    assert book["结果"]["A2"].value == row.values["=header"]
    book.close()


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
