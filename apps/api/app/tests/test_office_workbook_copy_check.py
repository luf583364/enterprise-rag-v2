from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile
from xml.etree import ElementTree as ET

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

from app.infrastructure.office_workbook_copy_check import (
    CopyCellChange,
    CopyCacheClear,
    check_workbook_copy,
    apply_workbook_copy,
)


def saved(book):
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def saved_candidate(book, original):
    # openpyxl updates the workbook's modification timestamp on every save.
    output = BytesIO()
    with (
        ZipFile(BytesIO(original)) as source,
        ZipFile(BytesIO(saved(book))) as candidate,
        ZipFile(output, "w") as target,
    ):
        for info in candidate.infolist():
            data = (
                source.read(info.filename)
                if info.filename == "docProps/core.xml"
                else candidate.read(info)
            )
            target.writestr(info, data)
    return output.getvalue()


def sample():
    book = Workbook()
    sheet = book.active
    sheet.title = "台账"
    sheet.append(["编号", "金额", "计算"])
    sheet.append(["001", 0, "=SUM(B2:B2)"])
    sheet["B2"].font = Font(bold=True)
    hidden = book.create_sheet("内部")
    hidden.sheet_state = "hidden"
    hidden["A1"] = "不得作为模型输入"
    original = saved(book)
    return original, (CopyCellChange("台账", "B2", 0, 12),)


def test_copy_checks_actual_bytes_and_preserves_hidden_formula_and_style():
    original, changes = sample()
    book = load_workbook(BytesIO(original))
    book["台账"]["B2"] = 12
    candidate = saved_candidate(book, original)
    result = check_workbook_copy(
        original, candidate, original_sha256=sha256(original).hexdigest(), changes=changes
    )
    assert result["changed_cells"] == 1
    assert result["formula_count"] == 1
    assert result["cache_state"] == "invalidated"
    assert result["recalculated"] is False


@pytest.mark.parametrize(
    "mutation", ["hidden", "formula", "style", "wrong_value", "type", "version"]
)
def test_copy_rejects_drift_and_unapproved_changes(mutation):
    original, changes = sample()
    book = load_workbook(BytesIO(original))
    book["台账"]["B2"] = 12
    if mutation == "hidden":
        book["内部"]["A1"] = "丢失"
    elif mutation == "formula":
        book["台账"]["C2"] = "=SUM(B2:B3)"
    elif mutation == "style":
        book["台账"]["B2"].font = Font(italic=True)
    elif mutation == "wrong_value":
        book["台账"]["B2"] = 13
    elif mutation == "type":
        book["台账"]["B2"] = "12"
    with pytest.raises(ValueError, match="copy_"):
        check_workbook_copy(
            original,
            saved_candidate(book, original),
            changes=changes,
            original_sha256="0" * 64 if mutation == "version" else sha256(original).hexdigest(),
        )


def test_copy_rejects_changes_to_document_properties():
    original, changes = sample()
    book = load_workbook(BytesIO(original))
    book["台账"]["B2"] = 12
    book.properties.title = "Unapproved metadata change"
    with pytest.raises(ValueError, match="^copy_unmodified_package_part_changed$"):
        check_workbook_copy(
            original, saved(book), original_sha256=sha256(original).hexdigest(), changes=changes
        )


def test_old_cached_value_is_not_misreported_as_recalculated():
    original, changes = sample()
    book = load_workbook(BytesIO(original))
    book["台账"]["B2"] = 12
    candidate = saved_candidate(book, original)
    output = BytesIO()
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with ZipFile(BytesIO(candidate)) as source, ZipFile(output, "w") as target:
        for info in source.infolist():
            data = source.read(info.filename)
            if info.filename == "xl/worksheets/sheet1.xml":
                root = ET.fromstring(data)
                for cell in root.iter(ns + "c"):
                    if cell.find(ns + "f") is not None:
                        cell.find(ns + "v").text = "0"
                data = ET.tostring(root)
            target.writestr(info, data)
    with pytest.raises(ValueError, match="copy_unmodified_region_changed"):
        check_workbook_copy(
            original,
            output.getvalue(),
            changes=changes,
            original_sha256=sha256(original).hexdigest(),
        )


def test_no_changes_preserves_exact_bytes():
    original, _ = sample()
    result = check_workbook_copy(
        original, original, original_sha256=sha256(original).hexdigest(), changes=()
    )
    assert result["status"] == "no_changes"
    assert result["cache_state"] == "preserved_unaffected"
    assert result["cache_changes"] == []


def test_existing_but_unmaterialized_blank_cell_is_explicitly_unsupported():
    original, _ = sample()
    book = load_workbook(BytesIO(original))
    book["台账"]["D2"] = 1
    with pytest.raises(ValueError, match="copy_new_cell_unsupported"):
        check_workbook_copy(
            original,
            saved_candidate(book, original),
            original_sha256=sha256(original).hexdigest(),
            changes=(CopyCellChange("台账", "D2", None, 1),),
        )


def test_fixed_apply_writes_only_explicit_cells_and_preserves_package():
    original, changes = sample()
    candidate, check = apply_workbook_copy(
        original, original_sha256=sha256(original).hexdigest(), changes=changes
    )
    assert check["status"] == "checked"
    assert check["cache_changes"] == []
    book = load_workbook(BytesIO(candidate))
    assert book["台账"]["B2"].value == 12
    assert book["台账"]["C2"].value == "=SUM(B2:B2)"
    assert book["内部"]["A1"].value == "不得作为模型输入"


def test_fixed_apply_dispersed_writes_keep_literal_formula_text_as_text():
    original, changes = sample()
    writes = changes + (CopyCellChange("台账", "A2", "001", "=SUM(1,2)"),)
    candidate, check = apply_workbook_copy(
        original, original_sha256=sha256(original).hexdigest(), changes=writes
    )
    assert check["changed_cells"] == 2
    book = load_workbook(BytesIO(candidate))
    assert book["台账"]["A2"].data_type == "s"


@pytest.mark.parametrize("clear", [False, True])
def test_cache_invalidation_and_actual_clear_are_separate(clear):
    original, changes = sample()
    output = BytesIO()
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with ZipFile(BytesIO(original)) as source, ZipFile(output, "w") as target:
        for info in source.infolist():
            data = source.read(info.filename)
            if info.filename == "xl/worksheets/sheet1.xml":
                root = ET.fromstring(data)
                for cell in root.iter(ns + "c"):
                    if cell.find(ns + "f") is not None:
                        node = cell.find(ns + "v")
                        node.text = "0"
                        cached = ET.tostring(node, encoding="unicode")
                data = ET.tostring(root)
            target.writestr(info, data)
    original = output.getvalue()
    clears = (CopyCacheClear("台账", "C2", cached),) if clear else ()
    candidate, check = apply_workbook_copy(
        original, original_sha256=sha256(original).hexdigest(), changes=changes, cache_clears=clears
    )
    assert check["cache_state"] == "invalidated"
    assert len(check["cache_changes"]) == int(clear)
    assert check["regions"][0]["excluded_writes"] == [{"sheet": "台账", "row": 2, "column": 2}]
    assert check["regions"][0]["materialized_cell_count"] == 6
    book = load_workbook(BytesIO(candidate), data_only=True)
    assert book["台账"]["C2"].value == (None if clear else 0)
