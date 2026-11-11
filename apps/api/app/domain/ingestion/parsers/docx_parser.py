"""DOCX parser backed by python-docx (TM-2).

This parser restores document structure only. DOCX merged-cell reconstruction is
a conservative approximation: python-docx exposes layout-grid cells, including
repeated text for some spans, but not a simple complete merged-range API. Complex
merged or nested tables are therefore left as raw matrices with empty
``merged_ranges`` instead of being force-expanded here.
"""

from __future__ import annotations

from pathlib import Path
from typing import BinaryIO, Iterator

import docx
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.domain.ingestion.parsers.base import (
    DocumentContext,
    ParsedBlock,
    ParsedDocument,
    ParsedTable,
)

_DOCX_TYPES = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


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

        block_index = 0
        table_index = 0
        for item in _iter_inner_content(document):
            if isinstance(item, Paragraph):
                text = _clean_text(item.text)
                if not text:
                    continue
                kind = "heading" if _is_heading(item) else "paragraph"
                block_id = f"b{block_index}"
                blocks.append(
                    ParsedBlock(
                        block_id=block_id,
                        kind=kind,
                        text=text,
                        source_span=block_id,
                    )
                )
                block_index += 1
                last_title_candidate = text
                continue

            raw_matrix = _table_matrix(item)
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
                    merged_ranges=[],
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
        if text and _is_heading(paragraph):
            return text
    return Path(file_name).stem


def _table_matrix(table: Table) -> list[list[str]]:
    return [[_clean_text(cell.text) for cell in row.cells] for row in table.rows]


def _clean_text(value: str) -> str:
    return value.replace("\xa0", " ").strip()


def _is_heading(paragraph: Paragraph) -> bool:
    style_name = paragraph.style.name if paragraph.style is not None else ""
    return style_name.startswith("Heading") or style_name.startswith("标题")


def _is_empty_matrix(raw_matrix: list[list[str]]) -> bool:
    return not any(any(cell.strip() for cell in row) for row in raw_matrix)
