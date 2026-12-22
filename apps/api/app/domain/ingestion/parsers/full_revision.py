"""Bounded complete text extraction through existing PDF/DOCX parsers."""

from dataclasses import dataclass
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from zipfile import ZipFile

import docx
import fitz
from docx.table import Table

from app.domain.ingestion.parsers.base import (
    DocumentParser,
    NeedsOcrError,
    ParsedBlock,
    MergedRange,
)
from app.domain.ingestion.parsers.docx_parser import DocxParserReal
from app.domain.ingestion.parsers.pdf_parser import PDF_LOW_QUALITY_BLOCK_KIND, PdfTextParser
from app.domain.ingestion.parsers.text_parser import read_document_text
from app.domain.ingestion.parsers.xlsx_parser import XlsxParser


def candidate_topic_full_text(
    raw: bytes, *, file_id: str, file_name: str, content_type: str, local_router
) -> str:
    """Serialize the complete locally parsed body; never substitute retrieval chunks for it."""
    suffix = Path(file_name).suffix.lower()
    identity = dict(file_id=file_id, file_name=file_name, content_type=content_type)
    if suffix == ".docx":
        result = FullRevisionDocumentParser(pdf_parser=PdfTextParser()).parse(raw, **identity)
        return "\n\n".join(unit.text for unit in result.units)
    with TemporaryDirectory(prefix="kb-topic-text-") as directory:
        path = Path(directory) / ("source" + suffix)
        path.write_bytes(raw)
        if suffix in {".txt", ".md"}:
            return read_document_text(str(path))
        # Preserve all embedded page text, including repeated margins. The PDF
        # parser rejects pages that still need OCR, including mixed body images.
        parser = (
            PdfTextParser() if suffix == ".pdf" else local_router.select(content_type, file_name)
        )
        if isinstance(parser, XlsxParser):
            parsed = parser.parse(str(path), **identity, preserve_formulas=True)
        else:
            parsed = parser.parse(str(path), **identity)
        if any(block.kind == PDF_LOW_QUALITY_BLOCK_KIND for block in parsed.blocks):
            raise FullRevisionParseError("KNOWLEDGE_FULLTEXT_NEEDS_OCR")
        if suffix == ".pdf":
            # Retrieval blocks can normalize or omit lines. Read the text layer
            # verbatim after the parser's per-page OCR completeness check.
            with fitz.open(path) as pdf:
                return "\n\n".join(page.get_text("text") for page in pdf)
        parts = [block.text for block in parsed.blocks]
        for table in parsed.tables:
            if table.context and table.context.sheet_name:
                parts.append(table.context.sheet_name)
            parts.extend("\t".join(row) for row in table.raw_matrix)
        return "\n\n".join(parts)


class FullRevisionParseError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class FullRevisionParse:
    units: tuple[ParsedBlock, ...]
    parser_name: str
    parser_version: str


class FullRevisionDocumentParser:
    def __init__(self, *, pdf_parser: DocumentParser):
        self._pdf = pdf_parser
        self._docx = DocxParserReal()

    def parse(self, raw: bytes, *, file_id: str, file_name: str, content_type: str):
        suffix = Path(file_name).suffix.lower()
        try:
            with TemporaryDirectory(prefix="rag-revision-") as directory:
                path = Path(directory) / ("source" + suffix)
                path.write_bytes(raw)
                if suffix == ".pdf":
                    return self._parse_pdf(path, file_id, file_name, content_type)
                story_units = self._check_docx(raw)
                parsed = self._docx.parse(
                    str(path), file_id=file_id, file_name=file_name, content_type=content_type
                )
                document = docx.Document(path)
                body = document.element.body
                units, blocks, tables = [], iter(parsed.blocks), iter(parsed.tables)
                for index, child in enumerate(body, start=1):
                    kind = child.tag.rsplit("}", 1)[-1]
                    if kind == "p" and _xml_text(child).strip():
                        block = next(blocks)
                        if block.text != _xml_text(child).replace("\xa0", " ").strip():
                            raise FullRevisionParseError(
                                "KNOWLEDGE_FULLTEXT_DOCUMENT_STRUCTURE_UNSUPPORTED"
                            )
                        units.append(
                            block.model_copy(update={"source_span": f"body:{index}:paragraph"})
                        )
                    elif kind == "tbl" and _xml_text(child).strip():
                        table = next(tables)
                        table = table.model_copy(
                            update={"merged_ranges": _merged_cells(Table(child, document))}
                        )
                        units.append(_table_block(table, f"body:{index}:table"))
                    elif kind not in {"p", "tbl", "sectPr"} and _xml_text(child).strip():
                        raise FullRevisionParseError(
                            "KNOWLEDGE_FULLTEXT_DOCUMENT_STRUCTURE_UNSUPPORTED"
                        )
                if next(blocks, None) is not None or next(tables, None) is not None:
                    raise FullRevisionParseError("KNOWLEDGE_FULLTEXT_DOCUMENT_INCOMPLETE")
                units.extend(story_units)
                return self._result(units, "python-docx-complete-text", docx.__version__)
        except FullRevisionParseError:
            raise
        except NeedsOcrError as exc:
            raise FullRevisionParseError("KNOWLEDGE_FULLTEXT_NEEDS_OCR") from exc
        except Exception as exc:
            raise FullRevisionParseError("KNOWLEDGE_FULLTEXT_PARSE_FAILED") from exc

    def _parse_pdf(self, path, file_id, file_name, content_type):
        with fitz.open(path) as pdf:
            if pdf.needs_pass or pdf.is_encrypted:
                raise FullRevisionParseError("KNOWLEDGE_FULLTEXT_ENCRYPTED")
            if pdf.is_repaired or pdf.embfile_count():
                raise FullRevisionParseError("KNOWLEDGE_FULLTEXT_DOCUMENT_STRUCTURE_UNSUPPORTED")
            if len(pdf) > 500:
                raise FullRevisionParseError("KNOWLEDGE_FULLTEXT_STRUCTURE_LIMIT")
            page_count = len(pdf)
            non_empty_pages = set()
            for index, page in enumerate(pdf, start=1):
                if page.get_text("text").strip():
                    non_empty_pages.add(index)
                if page.get_images(full=True):
                    raise FullRevisionParseError("KNOWLEDGE_FULLTEXT_NEEDS_OCR")
                if list(page.widgets() or ()) or any(
                    a.info.get("content") for a in (page.annots() or ())
                ):
                    raise FullRevisionParseError(
                        "KNOWLEDGE_FULLTEXT_DOCUMENT_STRUCTURE_UNSUPPORTED"
                    )
        parsed = self._pdf.parse(
            str(path), file_id=file_id, file_name=file_name, content_type=content_type
        )
        if any(block.kind == PDF_LOW_QUALITY_BLOCK_KIND for block in parsed.blocks):
            raise FullRevisionParseError("KNOWLEDGE_FULLTEXT_NEEDS_OCR")
        if {block.page for block in parsed.blocks} != non_empty_pages:
            raise FullRevisionParseError("KNOWLEDGE_FULLTEXT_DOCUMENT_INCOMPLETE")
        units = []
        for page in range(1, page_count + 1):
            units.extend(block for block in parsed.blocks if block.page == page)
            units.extend(
                _table_block(table, f"page:{page}:table:{index}")
                for index, table in enumerate(parsed.tables, start=1)
                if table.page == page
            )
        if any(block.page not in range(1, page_count + 1) for block in parsed.blocks) or any(
            table.page not in range(1, page_count + 1) for table in parsed.tables
        ):
            raise FullRevisionParseError("KNOWLEDGE_FULLTEXT_DOCUMENT_INCOMPLETE")
        return self._result(units, "pymupdf-complete-text", fitz.VersionBind)

    @staticmethod
    def _result(units, name, version):
        if not units:
            raise FullRevisionParseError("KNOWLEDGE_FULLTEXT_SOURCE_EMPTY")
        if len(units) > 1000:
            raise FullRevisionParseError("KNOWLEDGE_FULLTEXT_STRUCTURE_LIMIT")
        return FullRevisionParse(tuple(units), name, "full-revision.v1+" + version)

    @staticmethod
    def _check_docx(raw):
        with ZipFile(BytesIO(raw)) as archive:
            infos = archive.infolist()
            if (
                len(infos) > 2048
                or sum(i.file_size for i in infos) > 64 * 1024 * 1024
                or any(
                    i.file_size > 16 * 1024 * 1024 or i.file_size / max(1, i.compress_size) > 1000
                    for i in infos
                )
            ):
                raise FullRevisionParseError("KNOWLEDGE_FULLTEXT_STRUCTURE_LIMIT")
            if any(
                i.filename.startswith(
                    ("word/media/", "word/embeddings/", "word/charts/", "word/diagrams/")
                )
                for i in infos
            ):
                raise FullRevisionParseError("KNOWLEDGE_FULLTEXT_DOCUMENT_STRUCTURE_UNSUPPORTED")
            main = ElementTree.fromstring(archive.read("word/document.xml"))
            relationships = ElementTree.fromstring(archive.read("word/_rels/document.xml.rels"))
            targets = {item.attrib["Id"]: item.attrib.get("Target", "") for item in relationships}
            stories = set()
            for element in main.iter():
                if element.tag.rsplit("}", 1)[-1] not in {"headerReference", "footerReference"}:
                    continue
                rel_id = element.attrib.get(
                    "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
                )
                target = targets.get(rel_id, "")
                if not target or "/" in target or "\\" in target or not target.endswith(".xml"):
                    raise FullRevisionParseError(
                        "KNOWLEDGE_FULLTEXT_DOCUMENT_STRUCTURE_UNSUPPORTED"
                    )
                stories.add("word/" + target)
            story_units = []
            for info in infos:
                if not info.filename.startswith("word/") or not info.filename.endswith(".xml"):
                    continue
                root = ElementTree.fromstring(archive.read(info))
                names = {element.tag.rsplit("}", 1)[-1] for element in root.iter()}
                if names & {
                    "altChunk",
                    "drawing",
                    "pict",
                    "object",
                    "ins",
                    "del",
                    "instrText",
                    "fldSimple",
                    "txbxContent",
                    "sdt",
                    "customXml",
                }:
                    raise FullRevisionParseError(
                        "KNOWLEDGE_FULLTEXT_DOCUMENT_STRUCTURE_UNSUPPORTED"
                    )
                if info.filename in stories:
                    for index, child in enumerate(root, start=1):
                        if child.tag.rsplit("}", 1)[-1] != "p" and _xml_text(child).strip():
                            raise FullRevisionParseError(
                                "KNOWLEDGE_FULLTEXT_DOCUMENT_STRUCTURE_UNSUPPORTED"
                            )
                        text = _xml_text(child).replace("\xa0", " ").strip()
                        if text:
                            story_units.append(
                                ParsedBlock(
                                    block_id=f"{info.filename}:{index}",
                                    text=text,
                                    source_span=f"part:{info.filename}:paragraph:{index}",
                                )
                            )
                elif info.filename != "word/document.xml" and _xml_text(root).strip():
                    raise FullRevisionParseError(
                        "KNOWLEDGE_FULLTEXT_DOCUMENT_STRUCTURE_UNSUPPORTED"
                    )
                if info.filename == "word/document.xml":
                    for table in root.iter(
                        "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}tbl"
                    ):
                        if any(
                            e.tag.rsplit("}", 1)[-1] in {"tbl", "gridBefore", "gridAfter"}
                            for child in table
                            for e in child.iter()
                        ):
                            raise FullRevisionParseError(
                                "KNOWLEDGE_FULLTEXT_DOCUMENT_STRUCTURE_UNSUPPORTED"
                            )
            if not stories <= {info.filename for info in infos}:
                raise FullRevisionParseError("KNOWLEDGE_FULLTEXT_DOCUMENT_INCOMPLETE")
            return story_units


def _xml_text(element):
    return "".join(
        (node.text or "")
        if node.tag.endswith("}t")
        else "\t"
        if node.tag.endswith("}tab")
        else "\n"
        if node.tag.endswith("}br")
        else ""
        for node in element.iter()
    )


def _table_block(table, span):
    return ParsedBlock(
        block_id=table.table_id,
        kind="table",
        page=table.page,
        source_span=span,
        text=json.dumps(
            {
                "raw_cells": table.raw_matrix,
                "merged_ranges": [span.model_dump() for span in table.merged_ranges],
            },
            ensure_ascii=False,
        ),
    )


def _merged_cells(table):
    positions = {}
    widths = set()
    for row_index, row in enumerate(table.rows):
        widths.add(len(row.cells))
        for column_index, cell in enumerate(row.cells):
            positions.setdefault(cell._tc, set()).add((row_index, column_index))
    if len(widths) != 1:
        raise FullRevisionParseError("KNOWLEDGE_FULLTEXT_DOCUMENT_STRUCTURE_UNSUPPORTED")
    merged = []
    for cells in positions.values():
        if len(cells) == 1:
            continue
        r0, r1 = min(r for r, _ in cells), max(r for r, _ in cells)
        c0, c1 = min(c for _, c in cells), max(c for _, c in cells)
        if cells != {(r, c) for r in range(r0, r1 + 1) for c in range(c0, c1 + 1)}:
            raise FullRevisionParseError("KNOWLEDGE_FULLTEXT_DOCUMENT_STRUCTURE_UNSUPPORTED")
        merged.append(MergedRange(row_start=r0, row_end=r1, col_start=c0, col_end=c1))
    return merged
