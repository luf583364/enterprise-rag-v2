"""Bounded binary text candidates, not an Execution result or Evidence proof.

Only pure embedded-text PDF pages and DOCX body paragraphs/simple tables are
supported. Every unsupported content structure rejects the whole candidate.
No OCR, model, index, filesystem path or network is used here.
"""

from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import PurePosixPath
from typing import Literal
import unicodedata
from zipfile import BadZipFile, ZipFile

import docx
import fitz
from lxml import etree

MAX_BINARY_TEXT_BYTES = 10 * 1024 * 1024
MAX_BINARY_TEXT_CHARS = 200_000
MAX_BINARY_TEXT_UNITS = 10_000
_DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_RELS = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_DOCX_PARTS = frozenset(
    {
        "[Content_Types].xml",
        "_rels/.rels",
        "docProps/core.xml",
        "docProps/app.xml",
        "docProps/custom.xml",
        "docProps/thumbnail.jpeg",
        "word/document.xml",
        "word/_rels/document.xml.rels",
        "word/styles.xml",
        "word/stylesWithEffects.xml",
        "word/settings.xml",
        "word/webSettings.xml",
        "word/fontTable.xml",
        "word/numbering.xml",
        "word/theme/theme1.xml",
        "customXml/item1.xml",
        "customXml/itemProps1.xml",
        "customXml/_rels/item1.xml.rels",
    }
)


class BinaryRevisionTextUnavailable(ValueError):
    """Safe, deterministic reason; never contains source text or parser errors."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class BinaryRevisionTextUnit:
    ordinal: int
    kind: Literal["pdf_page", "docx_paragraph", "docx_table_cell"]
    source_ref: str
    char_start: int
    char_end: int
    text_hash: str


@dataclass(frozen=True)
class BinaryRevisionTextCandidate:
    """Local canonical text and checked units; does not claim visual fidelity."""

    source_byte_hash: str
    source_byte_size: int
    parser_name: Literal["strict-pdf-embedded-text", "strict-docx-body-text"]
    parser_version: Literal["v1"]
    library_version: str
    text: str
    text_hash: str
    units: tuple[BinaryRevisionTextUnit, ...]

    def __post_init__(self):
        if (
            not self.text.strip()
            or len(self.text) > MAX_BINARY_TEXT_CHARS
            or not 1 <= len(self.units) <= MAX_BINARY_TEXT_UNITS
            or self.text_hash != _hash(self.text)
            or self.units[0].char_start != 0
            or self.units[-1].char_end != len(self.text)
        ):
            raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_CANDIDATE_INVALID")
        previous_end = 0
        for ordinal, unit in enumerate(self.units, start=1):
            if (
                unit.ordinal != ordinal
                or unit.char_start != previous_end
                or unit.char_end <= unit.char_start
                or unit.text_hash != _hash(self.text[unit.char_start : unit.char_end])
            ):
                raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_UNIT_COVERAGE_INVALID")
            previous_end = unit.char_end


class _TextBuilder:
    def __init__(self):
        self.parts: list[str] = []
        self.units: list[BinaryRevisionTextUnit] = []
        self.length = 0

    def add(self, text: str, kind, source_ref: str):
        if (
            self.length + len(text) > MAX_BINARY_TEXT_CHARS
            or len(self.units) >= MAX_BINARY_TEXT_UNITS
        ):
            raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_TEXT_LIMIT")
        self.units.append(
            BinaryRevisionTextUnit(
                len(self.units) + 1,
                kind,
                source_ref,
                self.length,
                self.length + len(text),
                _hash(text),
            )
        )
        self.parts.append(text)
        self.length += len(text)

    def candidate(self, raw: bytes, parser_name, library_version: str):
        text = "".join(self.parts)
        return BinaryRevisionTextCandidate(
            sha256(raw).hexdigest(),
            len(raw),
            parser_name,
            "v1",
            library_version,
            text,
            _hash(text),
            tuple(self.units),
        )


def parse_knowledge_revision_binary_text(
    raw: bytes,
    *,
    media_type: str,
    file_name: str,
) -> BinaryRevisionTextCandidate:
    """Parse a conservative supported surface, failing instead of omitting it."""
    if not isinstance(raw, bytes) or not 1 <= len(raw) <= MAX_BINARY_TEXT_BYTES:
        raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_BYTE_LIMIT")
    suffix = PurePosixPath(file_name.replace("\\", "/")).suffix.lower()
    mime = media_type.lower().split(";", 1)[0].strip()
    try:
        if suffix == ".pdf" and mime == "application/pdf":
            return _pdf(raw)
        if suffix == ".docx" and mime == _DOCX_MIME:
            return _docx(raw)
    except BinaryRevisionTextUnavailable:
        raise
    except Exception as exc:
        raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_PARSE_INVALID") from exc
    raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_FORMAT_UNSUPPORTED")


def _pdf(raw: bytes) -> BinaryRevisionTextCandidate:
    builder = _TextBuilder()
    with fitz.open(stream=raw, filetype="pdf") as document:
        if (
            document.needs_pass
            or document.is_repaired
            or not document.page_count
            or document.page_count > MAX_BINARY_TEXT_UNITS
            or document.get_ocgs()
            or document.embfile_count()
        ):
            raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_PDF_DOCUMENT_UNSUPPORTED")
        for ordinal, page in enumerate(document, start=1):
            if (
                page.get_images(full=True)
                or page.get_image_info()
                or page.get_drawings()
                or page.first_annot is not None
                or page.first_widget is not None
                or page.get_links()
            ):
                raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_PDF_CONTENT_UNSUPPORTED")
            traces = page.get_texttrace()
            traced = []
            for span in traces:
                if (
                    span.get("type") != 0
                    or span.get("opacity") != 1.0
                    or span.get("layer")
                    or span.get("dir") != (1.0, 0.0)
                ):
                    raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_PDF_TEXT_UNSUPPORTED")
                for codepoint, glyph, origin, bbox in span.get("chars", ()):
                    character = chr(codepoint)
                    if (
                        glyph <= 0
                        or character == "\ufffd"
                        or unicodedata.category(character) in {"Co", "Cc", "Cs"}
                        or not page.rect.contains(fitz.Rect(bbox))
                    ):
                        raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_PDF_GLYPH_UNVERIFIED")
                    traced.append((character, tuple(origin)))
            data = page.get_text(
                "rawdict",
                sort=True,
                flags=(fitz.TEXT_PRESERVE_LIGATURES | fitz.TEXT_PRESERVE_WHITESPACE),
            )
            lines, extracted = [], []
            for block in data.get("blocks", ()):
                if block.get("type") != 0:
                    raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_PDF_CONTENT_UNSUPPORTED")
                for line in block.get("lines", ()):
                    characters = [
                        char for span in line.get("spans", ()) for char in span.get("chars", ())
                    ]
                    extracted.extend((char["c"], tuple(char["origin"])) for char in characters)
                    lines.append("".join(char["c"] for char in characters))
            text = "\n".join(lines)
            if not text.strip():
                raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_PDF_PAGE_TEXT_MISSING")
            if not traced or Counter(extracted) != Counter(traced):
                raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_PDF_GLYPH_COVERAGE_INVALID")
            builder.add(
                text + ("\n\f\n" if ordinal < document.page_count else "\n"),
                "pdf_page",
                f"page:{ordinal}",
            )
    return builder.candidate(raw, "strict-pdf-embedded-text", fitz.VersionBind)


def _xml(raw: bytes):
    if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_DOCX_XML_UNSUPPORTED")
    element = etree.fromstring(
        raw, etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
    )
    if element.getroottree().docinfo.doctype:
        raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_DOCX_XML_UNSUPPORTED")
    return element


def _docx(raw: bytes) -> BinaryRevisionTextCandidate:
    try:
        with ZipFile(BytesIO(raw)) as package:
            entries = package.infolist()
            if (
                len(entries) > 1_000
                or len({item.filename for item in entries}) != len(entries)
                or sum(item.file_size for item in entries) > 32 * 1024 * 1024
            ):
                raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_DOCX_PACKAGE_LIMIT")
            for item in entries:
                if (
                    item.flag_bits & 1
                    or item.filename not in _DOCX_PARTS
                    or item.file_size / max(1, item.compress_size) > 1_000
                ):
                    raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_DOCX_PART_UNSUPPORTED")
                if item.filename.endswith((".xml", ".rels")):
                    element = _xml(package.read(item))
                    if item.filename.endswith(".rels") and any(
                        child.tag != _RELS + "Relationship" or child.get("TargetMode") == "External"
                        for child in element
                    ):
                        raise BinaryRevisionTextUnavailable(
                            "BINARY_FULLTEXT_DOCX_RELATIONSHIP_UNSUPPORTED"
                        )
    except BadZipFile as exc:
        raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_DOCX_PACKAGE_INVALID") from exc
    document = docx.Document(BytesIO(raw))
    builder = _TextBuilder()
    styles = {style.style_id: style for style in document.styles}
    for style in styles.values():
        if style.element.get(_W + "default") in {"1", "true"} and style.element.get(
            _W + "type"
        ) in {"paragraph", "character", "table"}:
            _require_style_chain(style.style_id, styles)
    defaults = document.styles.element.find(_W + "docDefaults")
    if defaults is not None:
        _require_visible_style(defaults)
    for index, child in enumerate(document.element.body):
        if child.tag == _W + "p":
            builder.add(_paragraph(child, styles) + "\n", "docx_paragraph", f"body:{index}")
        elif child.tag == _W + "tbl":
            _table(child, builder, styles, index)
        elif child.tag != _W + "sectPr":
            raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_DOCX_BODY_UNSUPPORTED")
    return builder.candidate(raw, "strict-docx-body-text", docx.__version__)


def _paragraph(paragraph, styles) -> str:
    # Automatic numbering and hidden text can change what a reader sees.
    if any(
        node.tag in {_W + "numPr", _W + "vanish", _W + "webHidden"} for node in paragraph.iter()
    ):
        raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_DOCX_PARAGRAPH_UNSUPPORTED")
    for node in paragraph.iter(_W + "t"):
        if node.getparent().tag != _W + "r" or node.getparent().getparent() is not paragraph:
            raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_DOCX_RUN_UNSUPPORTED")
    references = list(paragraph.iter(_W + "pStyle", _W + "rStyle"))
    for style_ref in references:
        _require_style_chain(style_ref.get(_W + "val"), styles)
    output = []
    for child in paragraph:
        if child.tag in {_W + "pPr", _W + "bookmarkStart", _W + "bookmarkEnd", _W + "proofErr"}:
            continue
        if child.tag != _W + "r":
            raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_DOCX_PARAGRAPH_UNSUPPORTED")
        for node in child:
            if node.tag == _W + "t":
                output.append(node.text or "")
            elif node.tag == _W + "tab":
                output.append("\t")
            elif node.tag in {_W + "br", _W + "cr"}:
                output.append("\f" if node.get(_W + "type") == "page" else "\n")
            elif node.tag not in {_W + "rPr", _W + "lastRenderedPageBreak"}:
                raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_DOCX_RUN_UNSUPPORTED")
    return "".join(output)


def _require_visible_style(element):
    if any(node.tag in {_W + "numPr", _W + "vanish", _W + "webHidden"} for node in element.iter()):
        raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_DOCX_STYLE_UNSUPPORTED")


def _require_style_chain(style_id, styles):
    style = styles.get(style_id)
    if style is None:
        raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_DOCX_STYLE_UNSUPPORTED")
    seen = set()
    while style is not None:
        if style.style_id in seen or style.element.get(_W + "type") not in {
            "paragraph",
            "character",
            "table",
        }:
            raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_DOCX_STYLE_UNSUPPORTED")
        seen.add(style.style_id)
        _require_visible_style(style.element)
        style = style.base_style


def _table(table, builder, styles, index: int):
    style_ref = table.find(f"{_W}tblPr/{_W}tblStyle")
    if style_ref is not None:
        _require_style_chain(style_ref.get(_W + "val"), styles)
    if any(
        node.tag
        in {_W + "gridSpan", _W + "vMerge", _W + "hMerge", _W + "gridBefore", _W + "gridAfter"}
        for node in table.iter()
    ):
        raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_DOCX_TABLE_UNSUPPORTED")
    rows = [child for child in table if child.tag == _W + "tr"]
    if not rows or any(
        child.tag not in {_W + "tblPr", _W + "tblGrid", _W + "tr"} for child in table
    ):
        raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_DOCX_TABLE_UNSUPPORTED")
    column_count = None
    for row_index, row in enumerate(rows):
        cells = [child for child in row if child.tag == _W + "tc"]
        if (
            not cells
            or column_count is not None
            and len(cells) != column_count
            or any(child.tag not in {_W + "trPr", _W + "tc"} for child in row)
        ):
            raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_DOCX_TABLE_UNSUPPORTED")
        column_count = len(cells)
        for cell_index, cell in enumerate(cells):
            if any(child.tag not in {_W + "tcPr", _W + "p"} for child in cell):
                raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_DOCX_TABLE_UNSUPPORTED")
            paragraphs = [child for child in cell if child.tag == _W + "p"]
            if not paragraphs:
                raise BinaryRevisionTextUnavailable("BINARY_FULLTEXT_DOCX_TABLE_UNSUPPORTED")
            text = "\n".join(_paragraph(child, styles) for child in paragraphs)
            builder.add(
                text + ("\t" if cell_index < len(cells) - 1 else "\n"),
                "docx_table_cell",
                f"body:{index}:row:{row_index}:cell:{cell_index}",
            )


def _hash(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()
