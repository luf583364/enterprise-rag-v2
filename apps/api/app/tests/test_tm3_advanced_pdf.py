import pytest

from app.core.config import Settings
from app.domain.ingestion.parsers.advanced import (
    AdvancedPdfParser,
    OcrPage,
    OcrResult,
    RawTable,
)
from app.domain.ingestion.parsers.base import NeedsOcrError, ParsedBlock, ParsedDocument
from app.domain.ingestion.parsers.pdf_parser import PdfTextParser
from app.infrastructure.ocr.factory import build_advanced_pdf_parser, build_parser_router


class _FakeTextParser:
    def __init__(self, doc: ParsedDocument | None = None, *, needs_ocr: bool = False) -> None:
        self._doc = doc
        self._needs_ocr = needs_ocr

    def supports(self, content_type: str, file_name: str) -> bool:
        return True

    def parse(self, path, *, file_id, file_name, content_type):
        if self._needs_ocr:
            raise NeedsOcrError()
        return self._doc


class _FakeExtractor:
    name = "fake_tables"

    def extract(self, path: str) -> list[RawTable]:
        return [RawTable(page=1, raw_matrix=[["型号", "规格"], ["X1", "10mm"]])]


class _FakeOcr:
    name = "fake_ocr"

    def recognize(self, path: str, *, content_type: str, lang: str = "ch") -> OcrResult:
        return OcrResult(
            pages=[OcrPage(page=1, text="扫描文本", tables=[RawTable(raw_matrix=[["a", "b"]])])]
        )


def _pdf_doc() -> ParsedDocument:
    return ParsedDocument(
        file_id="f1",
        file_name="x.pdf",
        content_type="application/pdf",
        blocks=[ParsedBlock(block_id="b1", text="hello")],
    )


def test_advanced_appends_extractor_tables_to_text_pdf():
    parser = AdvancedPdfParser(
        table_extractor=_FakeExtractor(), text_parser=_FakeTextParser(_pdf_doc())
    )
    out = parser.parse("x.pdf", file_id="f1", file_name="x.pdf", content_type="application/pdf")
    assert [block.text for block in out.blocks] == ["hello"]
    assert len(out.tables) == 1
    assert out.tables[0].raw_matrix == [["型号", "规格"], ["X1", "10mm"]]
    assert out.tables[0].parser_name == "fake_tables"


def test_advanced_falls_back_to_ocr_when_no_embedded_text():
    parser = AdvancedPdfParser(ocr_engine=_FakeOcr(), text_parser=_FakeTextParser(needs_ocr=True))
    out = parser.parse(
        "scan.pdf", file_id="f1", file_name="scan.pdf", content_type="application/pdf"
    )
    assert out.blocks[0].kind == "ocr_text"
    assert out.blocks[0].text == "扫描文本"
    assert out.tables[0].raw_matrix == [["a", "b"]]
    assert out.tables[0].parser_name == "fake_ocr"


def test_advanced_without_ocr_keeps_needs_ocr_terminal():
    parser = AdvancedPdfParser(text_parser=_FakeTextParser(needs_ocr=True))
    with pytest.raises(NeedsOcrError):
        parser.parse("scan.pdf", file_id="f1", file_name="scan.pdf", content_type="application/pdf")


def test_router_default_is_text_first_and_advanced_is_none():
    settings = Settings(_env_file=None)
    assert build_advanced_pdf_parser(settings) is None
    assert isinstance(
        build_parser_router(settings).select("application/pdf", "x.pdf"), PdfTextParser
    )


def test_router_degrades_gracefully_when_provider_set_but_dep_missing():
    # pdf_table_provider set, but the pdfplumber engine module isn't built yet
    # (Codex TM-3) → builder returns None → text-first stays the default.
    settings = Settings(pdf_table_provider="pdfplumber", ocr_provider="rapidocr", _env_file=None)
    assert build_advanced_pdf_parser(settings) is None
    assert isinstance(
        build_parser_router(settings).select("application/pdf", "x.pdf"), PdfTextParser
    )
