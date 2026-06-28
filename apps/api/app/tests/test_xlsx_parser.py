from pathlib import Path

from openpyxl import Workbook

from app.application.ingestion_service import IngestionService
from app.application.mapping_resolution_service import MappingResolutionService
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.domain.ingestion.parsers.router import ParserRouter
from app.domain.ingestion.parsers.xlsx_parser import XlsxParser
from app.domain.table_facts.registry import InMemoryMappingRegistry
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.domain.table_facts.review_store import InMemoryReviewStore
from app.infrastructure.vector.memory_store import InMemoryVectorStore

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def test_xlsx_parser_preserves_matrix_merges_and_context(tmp_path: Path):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "性能表"
    sheet.merge_cells("A1:F1")
    sheet["A1"] = "中简科技"
    sheet.append(["型号", "规格", "拉伸强度 MPa", "拉伸模量 GPa", "线密度 g/km", "伸度 %"])
    sheet.append(["ZT7", "3K", "4900", "235", "198", "1.8"])
    sheet.append(["", "12K", "4900", "235", "792", "1.8"])
    sheet.merge_cells("A3:A4")

    path = tmp_path / "carbon.xlsx"
    workbook.save(path)

    doc = XlsxParser().parse(
        str(path), file_id="f1", file_name="carbon.xlsx", content_type=XLSX_TYPE
    )

    assert doc.blocks == []
    table = doc.tables[0]
    assert table.raw_matrix[0] == ["中简科技", "", "", "", "", ""]
    assert table.raw_matrix[2][0] == "ZT7"
    assert table.raw_matrix[3][0] == ""
    assert len(table.raw_matrix) == 4
    assert {(m.row_start, m.col_start, m.row_end, m.col_end) for m in table.merged_ranges} == {
        (0, 0, 0, 5),
        (2, 0, 3, 0),
    }
    assert table.context is not None
    assert table.context.sheet_name == "性能表"
    assert table.context.document_title == "carbon"
    assert table.parser_name == "openpyxl"


def test_xlsx_ingestion_auto_infers_multi_company_table_without_cross_company_leak(
    tmp_path: Path,
):
    path = _multi_company_xlsx(tmp_path)
    repo = InMemoryTableFactRepository()
    service = IngestionService(
        ParserRouter([XlsxParser()]),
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
            file_name="multi.xlsx",
            content_type=XLSX_TYPE,
        ),
        str(path),
    )

    assert result.job.status is IngestionStatus.ready
    assert result.fact_count == 2
    facts = repo.query_by_company("kb1", "新创碳谷")
    assert {fact.product_model for fact in facts} == {"XC-12"}
    assert all(fact.company == "新创碳谷" for fact in facts)
    assert "BW-24" not in {fact.product_model for fact in facts}


def _multi_company_xlsx(tmp_path: Path) -> Path:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "多公司"
    sheet.append(["企业名称", "型号", "规格"])
    sheet.append(["新创碳谷", "XC-12", "12K"])
    sheet.append(["宝武碳业", "BW-24", "24K"])
    path = tmp_path / "multi.xlsx"
    workbook.save(path)
    return path
