"""Unregistered format candidate; preserves supplied rows, not source completeness."""

from collections.abc import Sequence
from dataclasses import dataclass
import csv
import io
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.worksheet._writer import WorksheetWriter
from openpyxl.writer.excel import ExcelWriter

from app.infrastructure.reporting.xlsx_renderer import safe_excel_text


class LiteralTableExportError(ValueError):
    """Payload-free refusal: malformed input or a format capacity exceeded."""


@dataclass(frozen=True)
class LiteralTableExports:
    csv: bytes
    xlsx: bytes


class _MemoryExcelWriter(ExcelWriter):
    # Even normal Workbook.save uses temporary XML in the installed openpyxl.
    # This internal-method adapter is only for our plain table; library upgrades
    # must pass the no-temporary-file compatibility test.
    def write_worksheet(self, sheet):
        with io.BytesIO() as xml:
            writer = WorksheetWriter(sheet, out=xml)
            try:
                writer.write()
                sheet._rels = writer._rels
                self._archive.writestr(sheet.path[1:], xml.getvalue())
                self.manifest.append(sheet)
            finally:
                writer.close()


def render_literal_table_exports(
    columns: Sequence[str],
    rows: Sequence[Sequence[str]],
    *,
    max_rows: int = 100_000,
    max_columns: int = 256,
    max_cells: int = 1_000_000,
    max_cell_chars: int = 32_767,
    max_bytes: int = 25 * 1024 * 1024,
) -> LiteralTableExports:
    """Render both complete tables or refuse; no inference, deduplication, or IO.

    Cells must be literal strings. The cell limit counts UTF-16 units and the
    byte limit bounds both supplied UTF-8 text and each rendered file. CSV
    adds only formula display escaping; XLSX stores the original string.
    """
    if any(
        type(value) is not int or value <= 0
        for value in (
            max_rows,
            max_columns,
            max_cells,
            max_cell_chars,
            max_bytes,
        )
    ):
        raise LiteralTableExportError("TABLE_EXPORT_INVALID_LIMIT")
    if (
        not isinstance(columns, Sequence)
        or isinstance(columns, (str, bytes))
        or not isinstance(rows, Sequence)
        or isinstance(rows, (str, bytes))
    ):
        raise LiteralTableExportError("TABLE_EXPORT_INVALID_SHAPE")
    if not 1 <= len(columns) <= min(max_columns, 16_384):
        raise LiteralTableExportError("TABLE_EXPORT_COLUMN_LIMIT")
    if len(rows) > min(max_rows, 1_048_575):
        raise LiteralTableExportError("TABLE_EXPORT_ROW_LIMIT")
    if (len(rows) + 1) * len(columns) > max_cells:
        raise LiteralTableExportError("TABLE_EXPORT_CELL_LIMIT")

    frozen_rows = []
    text_bytes = 0
    for row in (columns, *rows):
        if (
            not isinstance(row, Sequence)
            or isinstance(row, (str, bytes))
            or len(row) != len(columns)
        ):
            raise LiteralTableExportError("TABLE_EXPORT_INVALID_SHAPE")
        frozen = tuple(row)
        for text in frozen:
            if not isinstance(text, str):
                raise LiteralTableExportError("TABLE_EXPORT_NON_STRING_CELL")
            if ILLEGAL_CHARACTERS_RE.search(text) or "\ufffe" in text or "\uffff" in text:
                raise LiteralTableExportError("TABLE_EXPORT_INVALID_CHARACTER")
            try:
                units = len(text.encode("utf-16-le")) // 2
                text_bytes += len(text.encode("utf-8"))
            except UnicodeError:
                raise LiteralTableExportError("TABLE_EXPORT_INVALID_CHARACTER") from None
            if units > min(max_cell_chars, 32_767):
                raise LiteralTableExportError("TABLE_EXPORT_CELL_TEXT_LIMIT")
            if text_bytes > max_bytes:
                raise LiteralTableExportError("TABLE_EXPORT_INPUT_BYTE_LIMIT")
        frozen_rows.append(frozen)

    csv_stream = io.StringIO(newline="")
    writer = csv.writer(csv_stream, lineterminator="\n")
    for row in frozen_rows:
        writer.writerow(_csv_text(text) for text in row)
    csv_content = csv_stream.getvalue().encode("utf-8-sig")
    if len(csv_content) > max_bytes:
        raise LiteralTableExportError("TABLE_EXPORT_FILE_BYTE_LIMIT")

    workbook = Workbook()
    try:
        sheet = workbook.active
        sheet.title = "表格"
        for row_index, row in enumerate(frozen_rows, start=1):
            for column_index, text in enumerate(row, start=1):
                cell = sheet.cell(row_index, column_index, value=text)
                cell.data_type = "s"
                cell.number_format = "@"
        with io.BytesIO() as output:
            with ZipFile(output, "w", ZIP_DEFLATED, allowZip64=True) as archive:
                _MemoryExcelWriter(workbook, archive).save()
            xlsx_content = output.getvalue()
        if len(xlsx_content) > max_bytes:
            raise LiteralTableExportError("TABLE_EXPORT_FILE_BYTE_LIMIT")
    finally:
        workbook.close()
    return LiteralTableExports(csv=csv_content, xlsx=xlsx_content)


def _csv_text(text: str) -> str:
    probe = text.lstrip()
    return "'" + text if safe_excel_text(probe) != probe else text
