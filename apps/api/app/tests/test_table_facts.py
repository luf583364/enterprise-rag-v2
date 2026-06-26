"""D5 fix: row-level table facts isolate companies by exact structured match."""

from app.domain.ingestion.parsers.base import ParsedTable, ParsedTableRow
from app.domain.table_facts.indexer import index_table
from app.domain.table_facts.models import TableSchemaMapping
from app.domain.table_facts.repository import InMemoryTableFactRepository

# A single table that lists *multiple* companies' models — the exact V1
# contamination scenario (新创碳谷's models must never surface for 宝武碳业).
_TABLE = ParsedTable(
    table_id="t1",
    page=7,
    headers=["公司", "型号", "规格"],
    rows=[
        ParsedTableRow(
            row_id="r1",
            cells={"公司": "新创碳谷", "型号": "XC-12", "规格": "12K"},
            source_span="p7:r1",
        ),
        ParsedTableRow(
            row_id="r2",
            cells={"公司": "宝武碳业", "型号": "T700", "规格": "24K"},
            source_span="p7:r2",
        ),
        ParsedTableRow(
            row_id="r3",
            cells={"公司": "宝武碳业", "型号": "T800", "规格": "12K"},
            source_span="p7:r3",
        ),
    ],
)
_MAPPING = TableSchemaMapping(
    company_source="column",
    company_column="公司",
    product_model_column="型号",
    specification_columns=["规格"],
)


def test_index_table_produces_row_level_facts_with_provenance():
    facts = index_table(_TABLE, _MAPPING, kb_id="kb1", file_id="f1")
    assert len(facts) == 3
    f = facts[0]
    assert f.company == "新创碳谷"
    assert f.product_model == "XC-12"
    assert f.specification == "12K"
    assert f.source_span == "p7:r1"  # citation can point at the exact row (TF06)
    assert f.fact_id == "f1:t1:r1"


def test_query_by_company_never_leaks_other_company_models():
    repo = InMemoryTableFactRepository()
    repo.add_many(index_table(_TABLE, _MAPPING, kb_id="kb1", file_id="f1"))

    xinchuang = repo.query_by_company("kb1", "新创碳谷")
    models = {f.product_model for f in xinchuang}
    assert models == {"XC-12"}
    # the D5 assertion: no 宝武碳业 model bleeds in (TF01 forbidden_facts)
    assert "T700" not in models and "T800" not in models


def test_query_unknown_company_returns_empty_not_fabrication():
    repo = InMemoryTableFactRepository()
    repo.add_many(index_table(_TABLE, _MAPPING, kb_id="kb1", file_id="f1"))
    assert repo.query_by_company("kb1", "某不存在企业") == []  # TF08


def test_company_constant_source_for_single_company_table():
    table = ParsedTable(
        table_id="t2",
        headers=["型号"],
        rows=[ParsedTableRow(row_id="r1", cells={"型号": "XC-9"})],
    )
    mapping = TableSchemaMapping(company_source="constant", product_model_column="型号")
    facts = index_table(table, mapping, kb_id="kb1", file_id="f2", doc_company="新创碳谷")
    assert facts[0].company == "新创碳谷"


def test_reindex_same_file_is_idempotent():
    repo = InMemoryTableFactRepository()
    facts = index_table(_TABLE, _MAPPING, kb_id="kb1", file_id="f1")
    repo.add_many(facts)
    repo.delete_by_file("f1")
    repo.add_many(facts)
    assert len(repo.all("kb1")) == 3  # no dirty duplicates on rebuild
