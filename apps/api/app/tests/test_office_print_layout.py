"""Layout-only isolated derivative: original and every business cell remain unchanged."""

import importlib.util
from hashlib import sha256
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

spec = importlib.util.spec_from_file_location(
    "fixed_office_layout",
    Path(__file__).resolve().parents[4] / "scripts/skills_v1_office_operations.py",
)
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)


def original(tmp_path):
    book = Workbook()
    sheet = book.active
    sheet.append(["ID", "数量", "影响"])
    sheet.append(["001", 0, "保留原记录；来源重复时不自动选择或展开"])
    sheet.append(["002", False, "保留基准记录，未填入该来源的补充数据"])
    sheet["B2"].number_format = "0.00"
    path = tmp_path / "input.xlsx"
    book.save(path)
    book.close()
    return path


def test_layout_copy_preserves_original_cells_formats_and_expands_wrapped_rows(tmp_path):
    source = original(tmp_path)
    before = sha256(source.read_bytes()).hexdigest()
    output = worker.prepare_xlsx_print_copy(source, tmp_path)
    assert output != source and sha256(source.read_bytes()).hexdigest() == before
    left, right = load_workbook(source), load_workbook(output)
    try:
        assert [
            (c.coordinate, c.value, c.data_type, c.number_format)
            for row in left.active
            for c in row
        ] == [
            (c.coordinate, c.value, c.data_type, c.number_format)
            for row in right.active
            for c in row
        ]
        assert right.active["C2"].alignment.wrap_text
        assert right.active.row_dimensions[2].height > 30
        assert right.active.page_setup.fitToHeight == 0
    finally:
        left.close()
        right.close()


@pytest.mark.parametrize("feature", ["formula", "hidden_sheet", "hidden_column", "merged"])
def test_print_derivative_never_expands_calculation_or_hidden_scope(tmp_path, feature):
    source = original(tmp_path)
    book = load_workbook(source)
    if feature == "formula":
        book.active["B2"] = "=1+2"
    elif feature == "hidden_sheet":
        book.create_sheet("Hidden").sheet_state = "hidden"
    elif feature == "hidden_column":
        book.active.column_dimensions["C"].hidden = True
    else:
        book.active.merge_cells("A4:C4")
    book.save(source)
    book.close()
    before = sha256(source.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="office_print_layout_unsupported"):
        worker.prepare_xlsx_print_copy(source, tmp_path)
    assert sha256(source.read_bytes()).hexdigest() == before


def test_post_save_cell_mutation_is_rejected(tmp_path, monkeypatch):
    source = original(tmp_path)
    save = Workbook.save

    def wrong_save(book, path):
        book.active["B2"] = 999
        save(book, path)

    monkeypatch.setattr(Workbook, "save", wrong_save)
    with pytest.raises(ValueError, match="office_print_content_changed"):
        worker.prepare_xlsx_print_copy(source, tmp_path)
