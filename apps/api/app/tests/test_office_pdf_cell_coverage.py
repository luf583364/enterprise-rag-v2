from io import BytesIO

import fitz
import pytest
from openpyxl import Workbook

from app.application.delivery.office_skill_delivery import _xlsx_pdf_cells_match


def workbook(rows, formats=None):
    book = Workbook()
    for row in rows:
        book.active.append(row)
    for coordinate, value in (formats or {}).items():
        book.active[coordinate].number_format = value
    stream = BytesIO()
    book.save(stream)
    return stream.getvalue()


def pdf(pages, extra=None):
    document = fitz.open()
    for rows in pages:
        page = document.new_page(width=500, height=500)
        for y, row in enumerate(rows):
            for x, text in enumerate(row):
                rect = fitz.Rect(30 + x * 180, 30 + y * 70, 210 + x * 180, 100 + y * 70)
                page.draw_rect(rect)
                page.insert_text((rect.x0 + 5, rect.y0 + 18), text, fontsize=10)
    if extra:
        document[-1].insert_text((35, 450), extra)
    return document


def test_every_page_cell_order_and_wrapped_text_is_checked():
    data = workbook([["id", "description"], ["001", "long text"], ["002", "more text"]])
    with pdf([[["id", "description"], ["001", "long\ntext"]], [["002", "more text"]]]) as document:
        assert _xlsx_pdf_cells_match(data, document)


@pytest.mark.parametrize(
    "rows,extra",
    [
        ([["id", "description"], ["001", "long tex"]], None),
        ([["id", "description"], ["001", "long textX"]], None),
        ([["id", "description"], ["001", "long text"]], "extra narrative"),
        ([["001", "long text"], ["id", "description"]], None),
        ([["id", "description"], ["1", "long text"]], None),
        ([["id", "description"]], None),
        ([["id", "description"], ["001", "long text"], ["id", "description"]], None),
    ],
)
def test_missing_extra_reordered_truncated_and_repeated_content_rejected(rows, extra):
    with pdf([rows], extra) as document:
        assert not _xlsx_pdf_cells_match(
            workbook([["id", "description"], ["001", "long text"]]), document
        )


@pytest.mark.parametrize(
    "value,number_format,shown,accepted",
    [
        (12, "0.00", "12.00", True),
        (12.25, "0.00", "12.25", True),
        (12.251, "0.00", "12.25", False),
        (12, "0.00", "13.00", False),
        (12, "0.00", "12.00kg", False),
        (12, "0%", "1200%", False),
        (False, "General", "FALSE", True),
        ("False", "General", "FALSE", False),
    ],
)
def test_only_exact_supported_numeric_display_and_typed_booleans(
    value, number_format, shown, accepted
):
    data = workbook([["value", "unit"], [value, "kg"]], {"A2": number_format})
    with pdf([[["value", "unit"], [shown, "kg"]]]) as document:
        assert _xlsx_pdf_cells_match(data, document) is accepted


def test_glyph_outside_cell_or_on_missing_second_page_is_not_ignored():
    data = workbook([["id", "description"], ["001", "long text"]])
    with pdf([[["id", "description"], ["001", "long text"]]]) as document:
        document[0].insert_text((207, 48), "X")  # Crosses the cell border.
        assert not _xlsx_pdf_cells_match(data, document)
