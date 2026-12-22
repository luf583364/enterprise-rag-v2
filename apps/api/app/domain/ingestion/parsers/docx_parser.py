"""DOCX parser backed by python-docx (TM-2).

This parser restores document structure. Repeated references to the same XML
cell in the layout grid establish a merged range when they form a rectangle.
"""

from __future__ import annotations

from pathlib import Path
import re
from typing import BinaryIO, Iterator

import docx
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.domain.ingestion.parsers.base import (
    DocumentContext,
    MergedRange,
    ParsedBlock,
    ParsedDocument,
    ParsedTable,
)

_DOCX_TYPES = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
_HEADING_STYLE = re.compile(r"^(?:heading|标题)\s*(\d+)$", re.IGNORECASE)
_ANSWER_START = re.compile(r"^(?:回答|答|answer|a)\s*[:：]", re.IGNORECASE)
_QUESTION_START = re.compile(r"^(?:问题|问|question|q)\s*[:：]", re.IGNORECASE)
_LIST_MARKER = re.compile(r"^[-•·▪●◆](?!\d)\s*\S")


class DocxParserReal:
    def supports(self, content_type: str, file_name: str) -> bool:
        return content_type.lower() in _DOCX_TYPES or file_name.lower().endswith(".docx")

    def parse(
        self, path: str | BinaryIO, *, file_id: str, file_name: str, content_type: str
    ) -> ParsedDocument:
        document = docx.Document(path)
        document_title = _document_title(document, file_name)
        blocks: list[ParsedBlock] = []
        tables: list[ParsedTable] = []
        last_title_candidate: str | None = document_title
        previous_marker = None
        headings: dict[int, str] = {}

        block_index = 0
        table_index = 0
        for item in _iter_inner_content(document):
            if isinstance(item, Paragraph):
                text = _clean_text(item.text)
                if not text:
                    continue
                level = _heading_level(item)
                if level is not None:
                    headings = {depth: title for depth, title in headings.items() if depth < level}
                    headings[level] = text
                block_id = f"b{block_index}"
                block = ParsedBlock(
                    block_id=block_id,
                    kind="heading" if level is not None else "paragraph",
                    text=text,
                    source_span=block_id,
                    heading_path=list(headings.values()),
                )
                if blocks and level is None and _ANSWER_START.match(text):
                    question = blocks[-1]
                    if (
                        question.kind == "paragraph"
                        and (
                            question.text.endswith(("?", "？"))
                            or _QUESTION_START.match(question.text)
                        )
                        and not _ANSWER_START.match(question.text)
                    ):
                        block.heading_path = [*question.heading_path, question.text]
                        question.heading_path = block.heading_path
                blocks.append(block)
                block_index += 1
                # Consecutive bullet items describe siblings. The final item alone
                # must not be repeated as the title of every following table row.
                marker = text[0] if level is None and _LIST_MARKER.match(text) else None
                last_title_candidate = None if marker and marker == previous_marker else text
                previous_marker = marker
                continue

            previous_marker = None
            raw_matrix, merged_ranges = _table_matrix(item)
            if _is_empty_matrix(raw_matrix):
                continue
            context = DocumentContext(
                file_id=file_id,
                file_name=file_name,
                source_type="docx",
                document_title=document_title,
            )
            title_candidates = [last_title_candidate] if last_title_candidate else []
            tables.append(
                ParsedTable(
                    table_id=f"{file_id}:t{table_index}",
                    preceding_block_count=len(blocks),
                    raw_matrix=raw_matrix,
                    merged_ranges=merged_ranges,
                    title_candidates=title_candidates,
                    context=context,
                    parser_name="python-docx",
                    parser_version=docx.__version__,
                )
            )
            table_index += 1

        return ParsedDocument(
            file_id=file_id,
            file_name=file_name,
            content_type=content_type,
            blocks=blocks,
            tables=tables,
        )


def _iter_inner_content(document) -> Iterator[Paragraph | Table]:
    for child in document.element.body.iterchildren():
        if isinstance(child, CT_P):
            yield Paragraph(child, document)
        elif isinstance(child, CT_Tbl):
            yield Table(child, document)


def _document_title(document, file_name: str) -> str:
    for paragraph in document.paragraphs:
        text = _clean_text(paragraph.text)
        if text and _heading_level(paragraph) is not None:
            return text
    return Path(file_name).stem


def _table_matrix(table: Table) -> tuple[list[list[str]], list[MergedRange]]:
    matrix: list[list[str]] = []
    coordinates: dict[object, list[tuple[int, int]]] = {}
    for row_index, row in enumerate(table.rows):
        first_col = getattr(row, "grid_cols_before", 0)
        values = [""] * first_col
        for col_index, cell in enumerate(row.cells, start=first_col):
            values.append(_clean_text(cell.text))
            coordinates.setdefault(cell._tc, []).append((row_index, col_index))
        matrix.append(values + [""] * getattr(row, "grid_cols_after", 0))

    merged = []
    for positions in coordinates.values():
        if len(positions) < 2:
            continue
        rows, columns = zip(*positions)
        top, bottom = min(rows), max(rows)
        left, right = min(columns), max(columns)
        if len(positions) == (bottom - top + 1) * (right - left + 1):
            merged.append(MergedRange(row_start=top, row_end=bottom, col_start=left, col_end=right))
    return matrix, merged


def _clean_text(value: str) -> str:
    return value.replace("\xa0", " ").strip()


def _heading_level(paragraph: Paragraph) -> int | None:
    properties = paragraph._p.pPr
    outline = properties.find(qn("w:outlineLvl")) if properties is not None else None
    if outline is not None:
        value = outline.get(qn("w:val"), "")
        if value in "012345678" and len(value) == 1:
            return int(value) + 1
    style = paragraph.style
    if style is not None:
        match = _HEADING_STYLE.fullmatch(style.style_id) or _HEADING_STYLE.fullmatch(style.name)
        if match:
            return int(match[1])
    return None


def _is_empty_matrix(raw_matrix: list[list[str]]) -> bool:
    return not any(any(cell.strip() for cell in row) for row in raw_matrix)
