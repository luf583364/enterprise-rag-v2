"""Real in-memory PDF/DOCX parsing, including whole-file refusal boundaries."""

from dataclasses import replace
from hashlib import sha256
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import docx
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
import fitz
import pytest

from app.application.knowledge_base.knowledge_revision_binary_text import (
    BinaryRevisionTextUnavailable,
    parse_knowledge_revision_binary_text,
)

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _save(document):
    target = BytesIO()
    document.save(target)
    return target.getvalue()


def _parse(raw, extension):
    return parse_knowledge_revision_binary_text(
        raw,
        media_type="application/pdf" if extension == "pdf" else DOCX_MIME,
        file_name=f"policy.{extension}",
    )


def test_pdf_covers_every_page_and_exact_extracted_character_units():
    with fitz.open() as document:
        document.new_page().insert_text((72, 72), "First policy 10 units")
        document.new_page().insert_text((72, 72), "Second policy 20 units")
        raw = document.tobytes()
    candidate = _parse(raw, "pdf")
    assert candidate.text == "First policy 10 units\n\f\nSecond policy 20 units\n"
    assert candidate.source_byte_hash == sha256(raw).hexdigest()
    assert [unit.source_ref for unit in candidate.units] == ["page:1", "page:2"]
    assert candidate.units[0].char_end == candidate.units[1].char_start
    for unit in candidate.units:
        assert (
            unit.text_hash
            == sha256(candidate.text[unit.char_start : unit.char_end].encode()).hexdigest()
        )
    with pytest.raises(BinaryRevisionTextUnavailable, match="UNIT_COVERAGE_INVALID"):
        replace(candidate, units=(candidate.units[0], replace(candidate.units[1], char_start=0)))


def test_pdf_same_character_at_distinct_origins_cannot_mask_a_missing_glyph(monkeypatch):
    with fitz.open() as document:
        page = document.new_page()
        page.insert_text((72, 72), "A")
        page.insert_text((140, 140), "A")
        raw = document.tobytes()
    original = fitz.Page.get_text

    def duplicate_origin(page, option, *args, **kwargs):
        data = original(page, option, *args, **kwargs)
        if option == "rawdict":
            characters = [
                char
                for block in data["blocks"]
                for line in block["lines"]
                for span in line["spans"]
                for char in span["chars"]
            ]
            characters[1]["origin"] = characters[0]["origin"]
        return data

    monkeypatch.setattr(fitz.Page, "get_text", duplicate_origin)
    with pytest.raises(BinaryRevisionTextUnavailable, match="GLYPH_COVERAGE_INVALID"):
        _parse(raw, "pdf")


@pytest.mark.parametrize(
    "unsupported", ["empty_page", "drawing", "image", "hidden_text", "encrypted"]
)
def test_pdf_rejects_incomplete_or_nontext_file_instead_of_returning_first_page(unsupported):
    with fitz.open() as document:
        page = document.new_page()
        page.insert_text((72, 72), "A usable embedded policy")
        if unsupported == "empty_page":
            document.new_page()
        elif unsupported == "drawing":
            page.draw_line((72, 100), (120, 100))
        elif unsupported == "image":
            image = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 2, 2))
            page.insert_image(fitz.Rect(70, 110, 90, 130), pixmap=image)
        elif unsupported == "hidden_text":
            page.insert_text((72, 150), "Hidden policy", render_mode=3)
        raw = (
            document.tobytes(
                encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="synthetic", user_pw="synthetic"
            )
            if unsupported == "encrypted"
            else document.tobytes()
        )
    with pytest.raises(BinaryRevisionTextUnavailable, match="BINARY_FULLTEXT_PDF_"):
        _parse(raw, "pdf")


def test_docx_keeps_paragraph_table_paragraph_order_and_whitespace():
    document = docx.Document()
    document.add_heading("Policy", level=1)
    document.add_paragraph(" Before\tvalue\ncontinued ")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Product"
    table.cell(0, 1).text = "Units"
    table.cell(1, 0).text = "Synthetic"
    table.cell(1, 1).text = "10"
    document.add_paragraph("After")
    candidate = _parse(_save(document), "docx")
    assert (
        candidate.text
        == "Policy\n Before\tvalue\ncontinued \nProduct\tUnits\nSynthetic\t10\nAfter\n"
    )
    assert [unit.kind for unit in candidate.units] == [
        "docx_paragraph",
        "docx_paragraph",
        *(["docx_table_cell"] * 4),
        "docx_paragraph",
    ]
    assert candidate.units[2].source_ref == "body:2:row:0:cell:0"
    assert candidate.text_hash == sha256(candidate.text.encode()).hexdigest()


@pytest.mark.parametrize(
    "unsupported",
    [
        "header",
        "merged",
        "nested",
        "field",
        "list",
        "revision",
        "hidden_character_style",
        "hidden_default_style",
    ],
)
def test_docx_rejects_uncovered_structure_without_partial_body(unsupported):
    document = docx.Document()
    document.add_paragraph("Visible policy")
    if unsupported == "header":
        document.sections[0].header.paragraphs[0].text = "Material header"
    elif unsupported in {"merged", "nested"}:
        table = document.add_table(rows=1, cols=2)
        if unsupported == "merged":
            table.cell(0, 0).merge(table.cell(0, 1)).text = "Merged rule"
        else:
            table.cell(0, 0).add_table(rows=1, cols=1).cell(0, 0).text = "Nested rule"
    elif unsupported == "field":
        document.paragraphs[0].add_run()._r.append(OxmlElement("w:instrText"))
    elif unsupported == "list":
        document.add_paragraph("Numbered rule", style="List Number")
    elif unsupported == "hidden_character_style":
        hidden = document.styles.add_style("HiddenRule", WD_STYLE_TYPE.CHARACTER)
        hidden.font.hidden = True
        document.paragraphs[0].runs[0].style = hidden
    elif unsupported == "hidden_default_style":
        document.styles["Normal"].font.hidden = True
    else:
        document.element.body.insert(0, OxmlElement("w:ins"))
    with pytest.raises(BinaryRevisionTextUnavailable, match="BINARY_FULLTEXT_DOCX_"):
        _parse(_save(document), "docx")


def test_docx_package_rejects_external_relationship_and_compressed_bomb():
    raw = _save(docx.Document())
    with ZipFile(BytesIO(raw)) as source:
        files = {name: source.read(name) for name in source.namelist()}
    relationship = files["word/_rels/document.xml.rels"]
    files["word/_rels/document.xml.rels"] = relationship.replace(
        b"</Relationships>",
        b'<Relationship Id="external" Type="synthetic" '
        b'Target="https://invalid.example/" TargetMode="External"/></Relationships>',
    )
    for bomb in (False, True):
        target = BytesIO()
        with ZipFile(target, "w", compression=ZIP_DEFLATED) as package:
            for name, content in files.items():
                package.writestr(
                    name, b" " * 2_000_000 if bomb and name == "word/document.xml" else content
                )
        with pytest.raises(BinaryRevisionTextUnavailable, match="BINARY_FULLTEXT_DOCX_"):
            _parse(target.getvalue(), "docx")


def test_invalid_binary_and_wrong_mime_do_not_produce_candidates():
    with pytest.raises(BinaryRevisionTextUnavailable, match="PARSE_INVALID"):
        _parse(b"not a PDF", "pdf")
    with pytest.raises(BinaryRevisionTextUnavailable, match="FORMAT_UNSUPPORTED"):
        parse_knowledge_revision_binary_text(
            b"content", file_name="policy.pdf", media_type=DOCX_MIME
        )


def test_docx_utf16_doctype_cannot_bypass_safe_package_preflight():
    document = docx.Document()
    document.add_paragraph("Visible policy")
    with ZipFile(BytesIO(_save(document))) as source:
        files = {name: source.read(name) for name in source.namelist()}
    original = files["word/document.xml"].decode("utf-8").split("?>", 1)[1]
    files["word/document.xml"] = (
        '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE document [<!ENTITY hidden "rule">]>'
        + original
    ).encode("utf-16")
    target = BytesIO()
    with ZipFile(target, "w") as package:
        for name, content in files.items():
            package.writestr(name, content)
    with pytest.raises(BinaryRevisionTextUnavailable, match="XML_UNSUPPORTED"):
        _parse(target.getvalue(), "docx")
