from pathlib import Path

import fitz
from docx import Document
from openpyxl import Workbook

from app.application.ingestion_service import IngestionService
from app.application.mapping_resolution_service import MappingResolutionService
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.domain.ingestion.parsers.pdf_parser import PdfTextParser, _extract_page_text
from app.domain.ingestion.parsers.router import ParserRouter
from app.domain.table_facts.registry import InMemoryMappingRegistry
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.domain.table_facts.review_store import InMemoryReviewStore
from app.infrastructure.vector.memory_store import InMemoryVectorStore

PDF_TYPE = "application/pdf"
DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class _BrokenFontPage:
    def get_texttrace(self):
        return [
            {
                "font": "BrokenIdentityFont",
                "chars": [
                    (ord("犌"), 72),
                    (ord("犅"), 67),
                    (ord("犜"), 85),
                ],
            }
        ]

    def get_text(self, output: str, *, sort: bool = False):
        assert output == "dict"
        assert sort is True
        return {
            "blocks": [
                {
                    "lines": [
                        {
                            "spans": [
                                {
                                    "font": "BrokenIdentityFont",
                                    "text": "犌犅／犜２６７５２",
                                }
                            ]
                        }
                    ]
                }
            ]
        }


class _UnmappedFontPage:
    def get_texttrace(self):
        return [
            {
                "font": "MissingToUnicodeFont",
                "chars": [(0xFFFD, glyph_id) for glyph_id in range(1, 9)],
            }
        ]

    def get_text(self, output: str, *, sort: bool = False):
        assert output == "dict"
        assert sort is True
        return {
            "blocks": [
                {
                    "lines": [
                        {"spans": [{"font": "MissingToUnicodeFont", "text": "!\"#$%&'("}]}
                    ]
                }
            ]
        }


def test_pdf_text_repairs_identity_font_ascii_and_fullwidth_forms():
    text, is_low_quality = _extract_page_text(_BrokenFontPage())

    assert text == "GB/T26752"
    assert is_low_quality is False


def test_pdf_text_marks_missing_tounicode_page_for_ocr():
    text, is_low_quality = _extract_page_text(_UnmappedFontPage())

    assert text
    assert is_low_quality is True


def test_text_pdf_uses_text_parser_and_indexes_page_provenance(tmp_path: Path):
    path = _text_pdf(tmp_path)
    parser = ParserRouter().select(PDF_TYPE, "evidence.pdf")
    assert isinstance(parser, PdfTextParser)

    service, vector_store, repo = _service()
    result = service.ingest(
        _job(file_name="evidence.pdf", content_type=PDF_TYPE),
        str(path),
    )

    assert result.job.status is IngestionStatus.ready
    assert result.fact_count == 0
    records = _records(vector_store)
    assert len(records) == 2
    assert {record.metadata["page"] for record in records} == {1, 2}
    assert {record.metadata["source_span"] for record in records} == {"page:1", "page:2"}
    assert all(record.metadata["source_type"] == "pdf" for record in records)
    assert all(record.metadata["block_id"] for record in records)
    assert repo.all("kb1") == []


def test_blank_pdf_lands_in_needs_ocr_without_empty_index(tmp_path: Path):
    path = _blank_pdf(tmp_path)
    service, vector_store, repo = _service()

    result = service.ingest(
        _job(file_name="scan.pdf", content_type=PDF_TYPE),
        str(path),
    )

    assert result.job.status is IngestionStatus.needs_ocr
    assert "NEEDS_OCR" in (result.job.error or "")
    assert vector_store.count("kb_default") == 0
    assert repo.all("kb1") == []


def test_docx_indexes_body_text_and_table_text_plus_table_facts(tmp_path: Path):
    path = _docx_with_body_and_table(tmp_path)
    service, vector_store, repo = _service()

    result = service.ingest(
        _job(file_name="report.docx", content_type=DOCX_TYPE),
        str(path),
    )

    assert result.job.status is IngestionStatus.ready
    assert result.fact_count == 2
    records = _records(vector_store)
    kinds = {record.metadata["chunk_type"] for record in records}
    assert {"prose", "table_text"} <= kinds
    prose = next(record for record in records if record.metadata["chunk_type"] == "prose")
    assert prose.metadata["source_type"] == "docx"
    assert prose.metadata["block_id"] == "b0"
    table_text = [record for record in records if record.metadata["chunk_type"] == "table_text"]
    assert table_text
    assert all(record.metadata["table_id"] for record in table_text)
    assert all(record.metadata["row_id"] for record in table_text)
    assert "model=XC-12" in table_text[0].text
    assert {fact.product_model for fact in repo.query_by_company("kb1", "Xinchuang")} == {"XC-12"}


def test_xlsx_without_model_column_still_indexes_table_text(tmp_path: Path):
    path = _xlsx_without_model_column(tmp_path)
    service, vector_store, repo = _service()

    result = service.ingest(
        _job(file_name="unmapped.xlsx", content_type=XLSX_TYPE),
        str(path),
    )

    assert result.job.status is IngestionStatus.ready
    assert result.fact_count == 0
    assert any("low confidence" in warning for warning in result.warnings)
    records = _records(vector_store)
    assert records
    assert {record.metadata["chunk_type"] for record in records} == {"table_text"}
    assert all(record.metadata["source_type"] == "xlsx" for record in records)
    assert all(record.metadata["sheet_name"] == "Unmapped" for record in records)
    assert any("raw description=unmapped carbon fiber row" in record.text for record in records)
    assert repo.all("kb1") == []


def _service() -> tuple[IngestionService, InMemoryVectorStore, InMemoryTableFactRepository]:
    vector_store = InMemoryVectorStore()
    repo = InMemoryTableFactRepository()
    service = IngestionService(
        ParserRouter(),
        vector_store,
        repo,
        collection="kb_default",
        mapping_resolution=MappingResolutionService(
            InMemoryMappingRegistry(),
            InMemoryReviewStore(),
        ),
    )
    return service, vector_store, repo


def _job(*, file_name: str, content_type: str) -> IngestionJob:
    return IngestionJob(
        job_id=f"job-{file_name}",
        kb_id="kb1",
        file_id=f"file-{file_name}",
        file_name=file_name,
        content_type=content_type,
    )


def _records(vector_store: InMemoryVectorStore):
    return list(vector_store._collections.get("kb_default", {}).values())


def _text_pdf(tmp_path: Path) -> Path:
    path = tmp_path / "evidence.pdf"
    document = fitz.open()
    page1 = document.new_page()
    page1.insert_text((72, 72), "Alpha evidence page one has enough searchable text.")
    page2 = document.new_page()
    page2.insert_text((72, 72), "Beta evidence page two has enough searchable text.")
    document.save(path)
    document.close()
    return path


def _blank_pdf(tmp_path: Path) -> Path:
    path = tmp_path / "scan.pdf"
    document = fitz.open()
    document.new_page()
    document.save(path)
    document.close()
    return path


def _docx_with_body_and_table(tmp_path: Path) -> Path:
    path = tmp_path / "report.docx"
    document = Document()
    document.add_heading("Carbon fiber report", level=1)
    document.add_paragraph("This paragraph gives searchable background evidence for the document.")
    document.add_paragraph("This second paragraph proves body text is not lost during ingestion.")
    table = document.add_table(rows=3, cols=3)
    table.cell(0, 0).text = "company"
    table.cell(0, 1).text = "model"
    table.cell(0, 2).text = "spec"
    table.cell(1, 0).text = "Xinchuang"
    table.cell(1, 1).text = "XC-12"
    table.cell(1, 2).text = "12K"
    table.cell(2, 0).text = "Baowu"
    table.cell(2, 1).text = "BW-24"
    table.cell(2, 2).text = "24K"
    document.save(path)
    return path


def _xlsx_without_model_column(tmp_path: Path) -> Path:
    path = tmp_path / "unmapped.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Unmapped"
    sheet.append(["raw description", "value"])
    sheet.append(["unmapped carbon fiber row", "high tensile material"])
    workbook.save(path)
    return path
