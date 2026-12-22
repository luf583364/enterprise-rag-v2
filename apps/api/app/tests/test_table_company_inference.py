"""A table caption alone must not create a product's manufacturer."""

import pytest

from app.application.data_services.mapping_resolution_service import MappingResolutionService
from app.domain.ingestion.parsers.base import DocumentContext, ParsedTable, ParsedTableRow
from app.domain.table_facts.registry import InMemoryMappingRegistry
from app.domain.table_facts.review_store import InMemoryReviewStore
from app.domain.table_facts.schema_inference import infer_schema


def _table(*titles: str) -> ParsedTable:
    return ParsedTable(
        table_id="t",
        title_candidates=list(titles),
        headers=["型号", "拉伸强度 MPa"],
        rows=[ParsedTableRow(row_id="r1", cells={"型号": "A", "拉伸强度 MPa": "3000"})],
    )


@pytest.mark.parametrize("caption", ["产品数据表", "2、技术 参数表：", "主要性能对比表"])
def test_generic_table_caption_requires_review_and_keeps_approved_signature(caption):
    pending = InMemoryReviewStore()
    resolver = MappingResolutionService(InMemoryMappingRegistry(), pending)
    table = _table(caption)
    first = resolver.resolve(table, kb_id="k", file_id="f", parser_family="docx")
    assert first.result.decision == "needs_review"
    assert first.result.candidate.company_source == "unknown"
    assert first.facts == []
    assert pending.list_pending()[0].sample_title == caption
    # Pinned to the pre-change shape. Existing registry entries still apply.
    signature = "a0d42305de95bacea9712658756d8f716dc4a2e4"
    assert first.result.signature_hash == signature
    approved = resolver.confirm(
        signature,
        first.result.candidate.model_copy(
            update={"company_source": "document_context", "company_value": "甲方有限公司"}
        ),
        parser_family="docx",
        reviewer="test",
    )
    second = resolver.resolve(table, kb_id="k", file_id="f", parser_family="docx")
    assert second.result.approved_mapping_id == approved.mapping_id
    (fact,) = second.facts
    assert fact.company == "甲方有限公司"
    assert fact.normalized_specification == {"拉伸强度": "3000 MPa"}
    assert not pending.list_pending()


def test_caption_does_not_displace_company_sources():
    table = _table("物性数据表")
    table.context = DocumentContext(
        file_id="f", file_name="a.docx", source_type="docx", known_company="示例有限公司"
    )
    assert infer_schema(table).company_value == "示例有限公司"
    table.title_candidates.append("示例仪表")
    assert infer_schema(table).company_value == "示例仪表"
    table.headers.append("厂商")
    table.rows[0].cells["厂商"] = "其他有限公司"
    assert infer_schema(table).company_column == "厂商"
