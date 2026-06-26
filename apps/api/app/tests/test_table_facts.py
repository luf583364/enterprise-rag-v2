"""D5 fix: row-level table facts isolate companies by exact structured match,
now produced by the TM-1 inference pipeline (not a hand-written mapping)."""

from app.domain.ingestion.parsers.base import ParsedTable, ParsedTableRow
from app.domain.table_facts.fact_builder import build_table_facts
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.domain.table_facts.schema_inference import infer_schema
from app.domain.table_facts.scoring import score_table

# A single table that lists *multiple* companies' models — the exact V1
# contamination scenario (新创碳谷's models must never surface for 宝武碳业).
_TABLE = ParsedTable(
    table_id="t1",
    page=7,
    headers=["企业名称", "型号", "规格"],
    rows=[
        ParsedTableRow(
            row_id="r1",
            cells={"企业名称": "新创碳谷", "型号": "XC-12", "规格": "12K"},
            source_span="p7:r1",
        ),
        ParsedTableRow(
            row_id="r2",
            cells={"企业名称": "宝武碳业", "型号": "T700", "规格": "24K"},
            source_span="p7:r2",
        ),
        ParsedTableRow(
            row_id="r3",
            cells={"企业名称": "宝武碳业", "型号": "T800", "规格": "12K"},
            source_span="p7:r3",
        ),
    ],
)


def _facts(kb_id="kb1", file_id="f1"):
    result = score_table(_TABLE, infer_schema(_TABLE))
    return result, build_table_facts(_TABLE, result, kb_id=kb_id, file_id=file_id)


def test_inferred_facts_are_row_level_with_provenance():
    result, facts = _facts()
    assert result.decision == "auto_accept"
    assert result.candidate.company_source == "column"
    assert len(facts) == 3
    f = facts[0]
    assert f.company == "新创碳谷"
    assert f.product_model == "XC-12"
    assert f.specification == {"规格": "12K"}  # dict, not blob
    assert f.source_span == "p7:r1"
    assert f.fact_id == "f1:t1:r1"


def test_query_by_company_never_leaks_other_company_models():
    repo = InMemoryTableFactRepository()
    repo.add_many(_facts()[1])
    models = {f.product_model for f in repo.query_by_company("kb1", "新创碳谷")}
    assert models == {"XC-12"}
    assert "T700" not in models and "T800" not in models  # D5


def test_query_unknown_company_returns_empty_not_fabrication():
    repo = InMemoryTableFactRepository()
    repo.add_many(_facts()[1])
    assert repo.query_by_company("kb1", "某不存在企业") == []  # TF08


def test_reindex_same_file_is_idempotent():
    repo = InMemoryTableFactRepository()
    facts = _facts()[1]
    repo.add_many(facts)
    repo.delete_by_file("f1")
    repo.add_many(facts)
    assert len(repo.all("kb1")) == 3  # no dirty duplicates on rebuild
