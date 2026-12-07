from types import SimpleNamespace

import fitz
import pytest

from app.application.data_services.mapping_resolution_service import MappingResolutionService
from app.core.config import Settings
from app.domain.ingestion.parsers.advanced import (
    AdvancedPdfParser,
    OcrPage,
    OcrResult,
    RawTable,
)
from app.domain.ingestion.parsers.base import NeedsOcrError, ParsedBlock, ParsedDocument
from app.domain.ingestion.parsers.pdf_parser import PdfTextParser
from app.domain.table_facts.registry import InMemoryMappingRegistry
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.domain.table_facts.review_store import InMemoryReviewStore
from app.infrastructure.ocr.factory import (
    build_advanced_pdf_parser,
    build_ocr_engine,
    build_parser_router,
    build_pdf_table_extractor,
)


class _FakeTextParser(PdfTextParser):
    def __init__(self, doc: ParsedDocument | None = None, *, needs_ocr: bool = False) -> None:
        self._doc = doc
        self._needs_ocr = needs_ocr

    def supports(self, content_type: str, file_name: str) -> bool:
        return True

    def read_pages(self, path, *, file_id, file_name, content_type):
        if self._needs_ocr:
            return (
                ParsedDocument(file_id=file_id, file_name=file_name, content_type=content_type),
                {1},
                {},
            )
        return self._doc, {b.page for b in self._doc.blocks if b.kind == "pdf_text_low_quality"}, {}


class _FakeExtractor:
    name = "fake_tables"

    def extract(self, path: str) -> list[RawTable]:
        return [RawTable(page=1, raw_matrix=[["型号", "规格"], ["X1", "10mm"]])]


class _FakeOcr:
    name = "fake_ocr"

    def __init__(self) -> None:
        self.requested_pages: set[int] | None = None
        self.calls = 0

    def recognize(
        self,
        path: str,
        *,
        content_type: str,
        lang: str = "ch",
        pages: set[int] | None = None,
    ) -> OcrResult:
        self.calls += 1
        self.requested_pages = pages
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


def test_advanced_text_pdf_does_not_call_configured_ocr():
    ocr = _FakeOcr()
    parser = AdvancedPdfParser(ocr_engine=ocr, text_parser=_FakeTextParser(_pdf_doc()))

    out = parser.parse(
        "text.pdf", file_id="f1", file_name="text.pdf", content_type="application/pdf"
    )

    assert [block.text for block in out.blocks] == ["hello"]
    assert ocr.calls == 0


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


@pytest.mark.parametrize("extra", ["", "New diagram label: cooling pump"])
def test_mixed_page_html_caption_echo_is_not_new_ocr_content(extra):
    from app.domain.ingestion.parsers.pdf_parser import PdfMixedPageText
    from app.infrastructure.ocr.glm_ocr_engine import _normalize_response

    class CaptionOcr:
        name = "synthetic"

        def recognize(self, *args, **kwargs):
            return OcrResult(
                pages=_normalize_response(
                    {
                        "layout_details": [
                            [
                                {
                                    "label": "text",
                                    "content": '<div align="center">\n图8-2设备布置图\n</div>',
                                },
                                {"label": "text", "content": extra},
                            ]
                        ]
                    },
                    requested_start_page=6,
                )
            )

    parser = AdvancedPdfParser(ocr_engine=CaptionOcr())
    kwargs = {
        "pages": {6},
        "mixed_pages": {
            6: PdfMixedPageText(
                raw="图 8-2 设备布置图", before_image="", after_image="图 8-2 设备布置图"
            ),
        },
    }
    if not extra:
        with pytest.raises(NeedsOcrError, match="OCR 未返回可用文字或表格") as error:
            parser._ocr_parse("x.pdf", "test", "x.pdf", "application/pdf", **kwargs)
        assert error.value.pages == (6,)
    else:
        doc = parser._ocr_parse("x.pdf", "test", "x.pdf", "application/pdf", **kwargs)
        assert doc.blocks[0].text == extra + "\n图 8-2 设备布置图"


@pytest.mark.parametrize(
    "content_type,file_name", [("application/pdf", "x.pdf"), ("image/png", "x.png")]
)
def test_advanced_preserves_unresolved_table_reason_and_page(content_type, file_name):
    class InvalidTableOcr:
        name = "synthetic"

        def recognize(self, *args, **kwargs):
            from app.infrastructure.ocr.glm_ocr_engine import _normalize_response

            _normalize_response(
                {
                    "layout_details": [
                        [
                            {
                                "label": "table",
                                "content": "<table><tr><td>Name</td><td>Total</td></tr><tr><td>A</td><td></td><td>42</td></tr></table>",
                            }
                        ]
                    ]
                },
                requested_start_page=1,
            )

    parser = AdvancedPdfParser(
        ocr_engine=InvalidTableOcr(), text_parser=_FakeTextParser(needs_ocr=True)
    )
    with pytest.raises(NeedsOcrError, match="OCR_TABLE_GRID_INCONSISTENT") as error:
        parser.parse(file_name, file_id="test", file_name=file_name, content_type=content_type)
    assert error.value.pages == (1,)


def test_advanced_replaces_only_low_quality_pages_with_targeted_ocr():
    text_doc = ParsedDocument(
        file_id="f1",
        file_name="mixed.pdf",
        content_type="application/pdf",
        blocks=[
            ParsedBlock(
                block_id="p1",
                kind="pdf_text_low_quality",
                text="broken embedded text",
                page=1,
            ),
            ParsedBlock(block_id="p2", text="第二页原生文本", page=2),
        ],
    )
    ocr = _FakeOcr()
    parser = AdvancedPdfParser(ocr_engine=ocr, text_parser=_FakeTextParser(text_doc))

    out = parser.parse(
        "mixed.pdf", file_id="f1", file_name="mixed.pdf", content_type="application/pdf"
    )

    assert ocr.requested_pages == {1}
    assert [(block.page, block.kind, block.text) for block in out.blocks] == [
        (1, "ocr_text", "扫描文本"),
        (2, "paragraph", "第二页原生文本"),
    ]
    assert out.tables[0].page == 1
    assert out.tables[0].raw_matrix == [["a", "b"]]


def test_router_default_is_text_first_and_advanced_is_none():
    settings = Settings(_env_file=None)
    assert build_advanced_pdf_parser(settings) is None
    assert isinstance(
        build_parser_router(settings).select("application/pdf", "x.pdf"), PdfTextParser
    )


def test_router_degrades_gracefully_when_provider_set_but_dep_missing(monkeypatch):
    # providers set, but optional extras are not installed -> text-first stays the default.
    monkeypatch.setitem(__import__("sys").modules, "rapidocr_onnxruntime", None)
    monkeypatch.setitem(__import__("sys").modules, "pdfplumber", None)
    settings = Settings(pdf_table_provider="pdfplumber", ocr_provider="rapidocr", _env_file=None)
    assert build_advanced_pdf_parser(settings) is None
    assert isinstance(
        build_parser_router(settings).select("application/pdf", "x.pdf"), PdfTextParser
    )


def test_glm_ocr_provider_is_default_off_even_with_key(monkeypatch):
    monkeypatch.setenv("FF_V2_GLM_OCR_INGESTION", "false")
    settings = Settings(
        ocr_provider="glm_ocr",
        ocr_api_key="private-test-key",
        _env_file=None,
    )

    assert build_ocr_engine(settings) is None


def test_glm_ocr_provider_requires_private_key_when_enabled(monkeypatch):
    monkeypatch.setenv("FF_V2_GLM_OCR_INGESTION", "true")
    settings = Settings(ocr_provider="glm_ocr", ocr_api_key="", _env_file=None)

    assert build_ocr_engine(settings) is None


def test_glm_ocr_provider_builds_when_enabled_and_configured(monkeypatch):
    monkeypatch.setenv("FF_V2_GLM_OCR_INGESTION", "true")
    settings = Settings(
        ocr_provider="glm_ocr",
        ocr_api_key="private-test-key",
        _env_file=None,
    )

    engine = build_ocr_engine(settings)

    assert engine is not None
    assert engine.name == "glm_ocr"


def test_pdfplumber_extractor_normalizes_page_tables_with_fake_dependency(monkeypatch):
    class _FakePage:
        page_number = 3

        def extract_tables(self):
            return [[[None, " 型号 "], ["T700", 12]]]

    class _FakePdf:
        pages = [_FakePage()]

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    fake_pdfplumber = SimpleNamespace(open=lambda path: _FakePdf())
    monkeypatch.setitem(__import__("sys").modules, "pdfplumber", fake_pdfplumber)

    from app.infrastructure.ocr.pdfplumber_extractor import PdfplumberTableExtractor

    extractor = PdfplumberTableExtractor()
    tables = extractor.extract("table.pdf")

    assert extractor.name == "pdfplumber"
    assert len(tables) == 1
    assert tables[0].page == 3
    assert tables[0].raw_matrix == [["", "型号"], ["T700", "12"]]
    assert tables[0].merged_ranges == []


def test_pymupdf_extractor_uses_core_dependency_and_detects_text_table(tmp_path):
    from app.infrastructure.ocr.pymupdf_extractor import PymupdfTableExtractor

    pdf_path = tmp_path / "table.pdf"
    _write_text_table_pdf(pdf_path)

    extractor = PymupdfTableExtractor()
    tables = extractor.extract(str(pdf_path))

    assert extractor.name == "pymupdf"
    assert len(tables) == 1
    assert tables[0].page == 1
    assert tables[0].raw_matrix[0] == ["company", "model", "spec"]
    assert tables[0].raw_matrix[1] == ["XCTG", "T700", "12K"]


def test_pymupdf_merge_inference_preserves_vertical_merged_cells():
    from app.infrastructure.ocr.pymupdf_extractor import _infer_merged_ranges

    rows = [
        SimpleNamespace(cells=[(0, 0, 50, 10), (50, 0, 100, 10)]),
        SimpleNamespace(cells=[(0, 10, 50, 30), (50, 10, 100, 20)]),
        SimpleNamespace(cells=[None, (50, 20, 100, 30)]),
    ]

    merges = _infer_merged_ranges(rows)

    assert [merge.model_dump() for merge in merges] == [
        {"row_start": 1, "row_end": 2, "col_start": 0, "col_end": 0}
    ]


def test_pymupdf_provider_is_available_without_optional_pdf_extra():
    extractor = build_pdf_table_extractor(Settings(pdf_table_provider="pymupdf", _env_file=None))

    assert extractor is not None
    assert extractor.name == "pymupdf"


def test_rapidocr_engine_groups_ocr_tokens_into_text_and_raw_table(monkeypatch, tmp_path):
    class _FakeRapidOCR:
        def __call__(self, image):
            return [
                ([[20, 20], [40, 20], [40, 30], [20, 30]], "型号", 0.99),
                ([[90, 20], [120, 20], [120, 30], [90, 30]], "规格", 0.99),
                ([[20, 50], [45, 50], [45, 60], [20, 60]], "T700", 0.98),
                ([[90, 50], [120, 50], [120, 60], [90, 60]], "12K", 0.98),
            ], 0.01

    fake_rapidocr = SimpleNamespace(RapidOCR=lambda: _FakeRapidOCR())
    monkeypatch.setitem(__import__("sys").modules, "rapidocr_onnxruntime", fake_rapidocr)

    from app.infrastructure.ocr.rapidocr_engine import RapidOcrEngine

    image = tmp_path / "scan.png"
    from PIL import Image, ImageDraw

    scan = Image.new("RGB", (170, 80), "white")
    draw = ImageDraw.Draw(scan)
    for x in (10, 80, 150):
        draw.line((x, 10, x, 70), fill="black")
    for y in (10, 40, 70):
        draw.line((10, y, 150, y), fill="black")
    scan.save(image)

    engine = RapidOcrEngine()
    result = engine.recognize(str(image), content_type="image/png")

    assert engine.name == "rapidocr"
    assert len(result.pages) == 1
    assert result.pages[0].text == "型号 规格\nT700 12K"
    assert result.pages[0].tables[0].raw_matrix == [["型号", "规格"], ["T700", "12K"]]


def test_pdfplumber_text_pdf_fixture_flows_to_table_facts(tmp_path):
    pytest.importorskip("pdfplumber")

    from app.infrastructure.ocr.pdfplumber_extractor import PdfplumberTableExtractor

    pdf_path = tmp_path / "table.pdf"
    _write_text_table_pdf(pdf_path)

    parser = AdvancedPdfParser(table_extractor=PdfplumberTableExtractor())
    doc = parser.parse(
        str(pdf_path), file_id="f_pdf", file_name="table.pdf", content_type="application/pdf"
    )
    assert doc.tables

    repo = _table_fact_repo_from_document(doc)
    xctg = repo.query_by_company("kb1", "XCTG")
    baowu = repo.query_by_company("kb1", "BAOWU")

    assert [fact.product_model for fact in xctg] == ["T700"]
    assert [fact.product_model for fact in baowu] == ["B800"]


def test_rapidocr_scanned_pdf_fixture_reaches_table_fact_gate(tmp_path):
    pytest.importorskip("rapidocr_onnxruntime")
    pytest.importorskip("numpy")

    from app.infrastructure.ocr.rapidocr_engine import RapidOcrEngine

    scan_path = tmp_path / "scan.pdf"
    _write_scanned_table_pdf(scan_path)

    parser = AdvancedPdfParser(ocr_engine=RapidOcrEngine())
    doc = parser.parse(
        str(scan_path), file_id="f_scan", file_name="scan.pdf", content_type="application/pdf"
    )
    if not doc.tables:
        pytest.skip("RapidOCR did not recover a tabular structure from the generated scan")

    repo = _table_fact_repo_from_document(doc)
    xctg = repo.query_by_company("kb1", "XCTG")
    baowu = repo.query_by_company("kb1", "BAOWU")
    if not xctg or not baowu:
        pytest.skip("RapidOCR did not recover enough headers for TM-1 auto-accept")

    assert [fact.product_model for fact in xctg] == ["T700"]
    assert [fact.product_model for fact in baowu] == ["B800"]


def _write_text_table_pdf(path) -> None:
    rows = [
        ["company", "model", "spec"],
        ["XCTG", "T700", "12K"],
        ["BAOWU", "B800", "24K"],
    ]
    col_widths = [120, 100, 100]
    row_height = 30
    left = 40
    top = 50

    doc = fitz.open()
    page = doc.new_page(width=420, height=220)
    table_width = sum(col_widths)
    table_height = row_height * len(rows)

    for row_index in range(len(rows) + 1):
        y = top + row_index * row_height
        page.draw_line((left, y), (left + table_width, y), color=(0, 0, 0), width=0.8)
    x = left
    for width in [0, *col_widths]:
        x += width
        page.draw_line((x, top), (x, top + table_height), color=(0, 0, 0), width=0.8)

    y = top
    for row in rows:
        x = left
        for width, cell in zip(col_widths, row, strict=True):
            page.insert_text((x + 6, y + 20), cell, fontsize=10, fontname="helv")
            x += width
        y += row_height
    doc.save(path)
    doc.close()


def _write_scanned_table_pdf(path) -> None:
    source = path.with_name("source_table.pdf")
    _write_text_table_pdf(source)
    source_doc = fitz.open(source)
    page = source_doc[0]
    pixmap = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)

    scan = fitz.open()
    scan_page = scan.new_page(width=page.rect.width, height=page.rect.height)
    scan_page.insert_image(scan_page.rect, stream=pixmap.tobytes("png"))
    scan.save(path)
    scan.close()
    source_doc.close()


def _table_fact_repo_from_document(doc: ParsedDocument) -> InMemoryTableFactRepository:
    service = MappingResolutionService(InMemoryMappingRegistry(), InMemoryReviewStore())
    repo = InMemoryTableFactRepository()
    for table in doc.tables:
        resolved = service.resolve(table, kb_id="kb1", file_id=doc.file_id, parser_family="pdf")
        repo.add_many(resolved.facts)
    return repo
