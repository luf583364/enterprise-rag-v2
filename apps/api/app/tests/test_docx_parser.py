from pathlib import Path

from docx import Document

from app.application.ingestion.ingestion_service import IngestionService
from app.application.data_services.mapping_resolution_service import MappingResolutionService
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.domain.ingestion.parsers.docx_parser import DocxParserReal
from app.domain.ingestion.parsers.router import ParserRouter
from app.domain.retrieval.table_text_renderer import render_table_text_records
from app.domain.table_facts.registry import InMemoryMappingRegistry
from app.domain.table_facts.preprocess import preprocess_table
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.domain.table_facts.review_store import InMemoryReviewStore
from app.infrastructure.vector.memory_store import InMemoryVectorStore

DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def test_docx_parser_preserves_paragraphs_tables_and_context(tmp_path: Path):
    path = _company_docx(tmp_path)

    doc = DocxParserReal().parse(
        str(path), file_id="f1", file_name="company.docx", content_type=DOCX_TYPE
    )

    assert [block.text for block in doc.blocks] == ["中简科技", "产品参数表"]
    assert doc.blocks[0].kind == "heading"
    table = doc.tables[0]
    assert table.raw_matrix == [
        ["企业名称", "型号"],
        ["新创碳谷", "XC-12"],
        ["宝武碳业", "BW-24"],
    ]
    assert table.merged_ranges == []
    assert table.title_candidates == ["产品参数表"]
    assert table.context is not None
    assert table.context.source_type == "docx"
    assert table.context.document_title == "中简科技"
    assert table.parser_name == "python-docx"


def test_docx_ingestion_auto_infers_multi_company_table_without_cross_company_leak(
    tmp_path: Path,
):
    path = _company_docx(tmp_path)
    repo = InMemoryTableFactRepository()
    service = IngestionService(
        ParserRouter([DocxParserReal()]),
        InMemoryVectorStore(),
        repo,
        collection="kb_default",
        mapping_resolution=MappingResolutionService(
            InMemoryMappingRegistry(),
            InMemoryReviewStore(),
        ),
    )

    result = service.ingest(
        IngestionJob(
            job_id="j1",
            kb_id="kb1",
            file_id="f1",
            file_name="company.docx",
            content_type=DOCX_TYPE,
        ),
        str(path),
    )

    assert result.job.status is IngestionStatus.ready
    assert result.fact_count == 2
    facts = repo.query_by_company("kb1", "新创碳谷")
    assert {fact.product_model for fact in facts} == {"XC-12"}
    assert "BW-24" not in {fact.product_model for fact in facts}


def test_docx_preserves_vertical_and_horizontal_header_merges(tmp_path: Path):
    document = Document()
    table = document.add_table(rows=3, cols=3)
    table.cell(0, 0).merge(table.cell(1, 0)).text = "型号"
    table.cell(0, 1).merge(table.cell(0, 2)).text = "物理性能"
    table.cell(1, 1).text = "强度（MPa）"
    table.cell(1, 2).text = "模量（GPa）"
    for cell, value in zip(table.rows[2].cells, ("X1", "3500", "230"), strict=True):
        cell.text = value
    path = tmp_path / "merged.docx"
    document.save(path)

    doc = DocxParserReal().parse(
        str(path), file_id="f1", file_name=path.name, content_type=DOCX_TYPE
    )
    normalized = preprocess_table(doc.tables[0])
    assert normalized.header_row_indices == [0, 1]
    assert normalized.rows[0].cells == {
        "型号": "X1",
        "物理性能 / 强度(MPa)": "3500",
        "物理性能 / 模量(GPa)": "230",
    }


def test_docx_list_tail_does_not_label_unrelated_table_rows(tmp_path: Path):
    document = Document()
    document.add_heading("样品", level=1)
    document.add_paragraph("-甲系列 A11")
    document.add_paragraph("-乙系列 B22")
    document.add_paragraph("")
    for i in range(2):
        if i:
            document.add_paragraph("材料明细")
        table = document.add_table(rows=3, cols=2)
        for row, values in zip(
            table.rows, (("牌号", "数量（件）"), ("A11", "0"), ("B22", "4")), strict=True
        ):
            for cell, text in zip(row.cells, values, strict=True):
                cell.text = text
    path = tmp_path / "sample.docx"
    document.save(path)
    parsed = DocxParserReal().parse(
        str(path), file_id="f", file_name=path.name, content_type=DOCX_TYPE
    )
    assert parsed.blocks[2].text == "-乙系列 B22"
    assert parsed.tables[1].title_candidates == ["材料明细"]
    records = render_table_text_records(
        preprocess_table(parsed.tables[0]), kb_id="kb", file_id="f", file_name=path.name
    )
    assert "B22" not in records[0].text
    assert "A11" in records[0].text and "数量(件)=0" in records[0].text
    assert "B22" in records[1].text


def _company_docx(tmp_path: Path) -> Path:
    document = Document()
    document.add_heading("中简科技", level=1)
    document.add_paragraph("产品参数表")
    table = document.add_table(rows=3, cols=2)
    table.cell(0, 0).text = "企业名称"
    table.cell(0, 1).text = "型号"
    table.cell(1, 0).text = "新创碳谷"
    table.cell(1, 1).text = "XC-12"
    table.cell(2, 0).text = "宝武碳业"
    table.cell(2, 1).text = "BW-24"
    path = tmp_path / "company.docx"
    document.save(path)
    return path
