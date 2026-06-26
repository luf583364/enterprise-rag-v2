"""TM-1: deterministic table mapping inference, scoring, decisions, registry."""

from app.application.mapping_resolution_service import MappingResolutionService
from app.domain.ingestion.parsers.base import DocumentContext, MergedRange, ParsedTable
from app.domain.table_facts.fact_builder import build_table_facts
from app.domain.table_facts.normalize import normalize_header, split_header_name_and_unit
from app.domain.table_facts.preprocess import preprocess_table
from app.domain.table_facts.registry import InMemoryMappingRegistry
from app.domain.table_facts.review_store import InMemoryReviewStore
from app.domain.table_facts.schema_inference import infer_schema
from app.domain.table_facts.scoring import score_table
from app.domain.table_facts.signatures import table_signature


def zhongjian_table() -> ParsedTable:
    # company is in the table title; the model column is vertically merged
    # (ZT7 spans the 3K and 12K rows); spec headers carry units on a 2nd line.
    return ParsedTable(
        table_id="tbl_zhongjian_001",
        context=DocumentContext(
            file_id="file_001",
            file_name="中简科技碳纤维参数.xlsx",
            source_type="xlsx",
            sheet_name="Sheet1",
            document_title="中简科技碳纤维产品参数表",
        ),
        title_candidates=["中简科技"],
        raw_matrix=[
            ["中简科技", "", "", "", "", "", ""],
            [
                "型号",
                "规格",
                "拉伸强度\nMPa",
                "拉伸模量\nGPa",
                "线密度\ng/km",
                "伸度\n%",
                "体密度\ng/cm3",
            ],
            ["ZT7", "3K", "4900", "235", "198", "1.8", "1.78"],
            ["", "12K", "4900", "235", "792", "1.8", "1.78"],
            ["ZT7H", "3K", "5500", "230", "198", "1.8", "1.78"],
            ["ZT8", "6K", "5500", "290", "396", "1.9", "1.78"],
        ],
        merged_ranges=[
            MergedRange(row_start=0, row_end=0, col_start=0, col_end=6),
            MergedRange(row_start=2, row_end=3, col_start=0, col_end=0),
        ],
    )


# --- normalize ---------------------------------------------------------------
def test_split_header_name_and_unit():
    assert split_header_name_and_unit("拉伸强度\nMPa") == ("拉伸强度", "MPa")
    assert split_header_name_and_unit("规格") == ("规格", None)
    assert normalize_header("１．型号") == "型号"  # full-width digit + ordinal stripped


# --- preprocess: merged forward-fill + title/header detection ----------------
def test_preprocess_detects_title_and_fills_merged_model():
    pre = preprocess_table(zhongjian_table())
    assert "中简科技" in pre.title_candidates
    assert pre.headers[0] == "型号"
    assert "拉伸强度 MPa" in pre.headers  # newline-in-header collapsed
    # rows: ZT7/3K, ZT7(inherited)/12K, ZT7H/3K, ZT8/6K
    assert pre.rows[0].cells["型号"] == "ZT7"
    assert pre.rows[1].cells["型号"] == "ZT7"  # inherited from the vertical merge
    assert pre.rows[1].cells["规格"] == "12K"


# --- inference + scoring: company from title, auto-accept --------------------
def test_infer_company_from_title_and_auto_accept():
    pre = preprocess_table(zhongjian_table())
    candidate = infer_schema(pre)
    result = score_table(pre, candidate)

    assert candidate.company_source == "table_title"
    assert candidate.company_value == "中简科技"
    assert candidate.product_model_column == "型号"
    assert "规格" in candidate.specification_columns
    assert result.decision == "auto_accept"
    assert result.inferred_company == "中简科技"


def test_build_facts_triples_with_dict_specification():
    pre = preprocess_table(zhongjian_table())
    result = score_table(pre, infer_schema(pre))
    facts = build_table_facts(pre, result, kb_id="kb1", file_id="file_001")

    triples = {(f.company, f.product_model, f.specification.get("规格")) for f in facts}
    assert ("中简科技", "ZT7", "3K") in triples
    assert ("中简科技", "ZT7", "12K") in triples  # merged model inherited
    assert ("中简科技", "ZT7H", "3K") in triples
    assert ("中简科技", "ZT8", "6K") in triples
    # specification is a queryable dict, not a blob
    zt8 = next(f for f in facts if f.product_model == "ZT8")
    assert zt8.specification["拉伸强度 MPa"] == "5500"
    assert zt8.normalized_specification["拉伸强度"] == "5500 MPa"


# --- company-source priority + hard failures ---------------------------------
def test_company_column_source_beats_title():
    from app.domain.ingestion.parsers.base import ParsedTableRow

    table = ParsedTable(
        table_id="t",
        headers=["企业名称", "型号", "规格"],
        rows=[
            ParsedTableRow(
                row_id="r1", cells={"企业名称": "新创碳谷", "型号": "XC-12", "规格": "12K"}
            ),
            ParsedTableRow(
                row_id="r2", cells={"企业名称": "宝武碳业", "型号": "T700", "规格": "24K"}
            ),
        ],
    )
    candidate = infer_schema(table)
    assert candidate.company_source == "column"
    assert candidate.company_column == "企业名称"


def test_no_model_column_is_hard_fail_fallback():
    from app.domain.ingestion.parsers.base import ParsedTableRow

    table = ParsedTable(
        table_id="t",
        headers=["企业名称", "规格"],
        rows=[ParsedTableRow(row_id="r1", cells={"企业名称": "新创碳谷", "规格": "12K"})],
    )
    result = score_table(table, infer_schema(table))
    assert "no_model_column" in result.hard_failures
    assert result.decision == "fallback_text"


def test_unknown_company_never_auto_accepts():
    from app.domain.ingestion.parsers.base import ParsedTableRow

    table = ParsedTable(
        table_id="t",
        headers=["型号", "规格"],
        rows=[ParsedTableRow(row_id="r1", cells={"型号": "XC-12", "规格": "12K"})],
    )
    result = score_table(table, infer_schema(table))
    assert result.candidate.company_source == "unknown"
    assert result.decision != "auto_accept"  # never fabricate a company


def test_synonym_header_brand_no_is_model():
    from app.domain.ingestion.parsers.base import ParsedTableRow

    table = ParsedTable(
        table_id="t",
        headers=["企业名称", "牌号"],
        rows=[ParsedTableRow(row_id="r1", cells={"企业名称": "新创碳谷", "牌号": "T300"})],
    )
    candidate = infer_schema(table)
    assert candidate.product_model_column == "牌号"


def test_hard_negative_customer_not_company():
    from app.domain.table_facts.alias_dict import classify_header

    assert classify_header("客户名称") is None
    assert classify_header("企业名称") == "company"
    assert classify_header("设备型号") is None
    assert classify_header("型号") == "product_model"


# --- signature + registry + review (learn-once-apply-many) --------------------
def test_same_shape_same_signature():
    from app.domain.ingestion.parsers.base import ParsedTableRow

    a = ParsedTable(
        table_id="a",
        headers=["企业名称", "型号"],
        rows=[ParsedTableRow(row_id="r1", cells={"企业名称": "新创碳谷", "型号": "X"})],
    )
    b = ParsedTable(
        table_id="b",
        headers=["企业名称", "型号"],
        rows=[ParsedTableRow(row_id="r1", cells={"企业名称": "宝武碳业", "型号": "Y"})],
    )
    assert table_signature(a, "xlsx") == table_signature(b, "xlsx")


def test_resolution_review_then_confirm_then_cache():
    from app.domain.ingestion.parsers.base import ParsedTableRow

    registry = InMemoryMappingRegistry()
    review = InMemoryReviewStore()
    service = MappingResolutionService(registry, review)

    # unknown company → needs_review, no facts, queued once
    table = ParsedTable(
        table_id="t1",
        headers=["型号", "规格"],
        rows=[ParsedTableRow(row_id="r1", cells={"型号": "XC-12", "规格": "12K"})],
    )
    res = service.resolve(table, kb_id="kb1", file_id="f1", parser_family="xlsx")
    assert res.enqueued_for_review and res.facts == []
    assert len(review.list_pending()) == 1

    # human confirms the type (company is actually document-level)
    confirmed = res.result.candidate.model_copy(
        update={"company_source": "document_context", "company_value": "新创碳谷"}
    )
    service.confirm(res.result.signature_hash, confirmed, reviewer="me", parser_family="xlsx")
    assert review.list_pending() == []

    # the next same-shape table auto-applies the approved mapping
    res2 = service.resolve(table, kb_id="kb1", file_id="f2", parser_family="xlsx")
    assert res2.result.decision == "auto_accept"
    assert res2.facts and res2.facts[0].company == "新创碳谷"
    assert res2.facts[0].mapping_id is not None
