"""P3 skeleton: planner (table-fact first + vector fallback, D5), answer + refusal."""

from app.application.answer_service import AnswerService
from app.application.retrieval_service import RetrievalService
from app.domain.db.models import DbResultDTO
from app.domain.generation.grounded_prompt import build_grounded_prompt
from app.domain.retrieval.planner import RetrievalPlanner
from app.domain.table_facts.models import TableFact
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.infrastructure.vector.base import VectorRecord
from app.infrastructure.vector.memory_store import InMemoryVectorStore

_COLLECTION = "kb_default"


def _fact(row_id: str, company: str, model: str) -> TableFact:
    return TableFact(
        fact_id=f"f1:t1:{row_id}",
        kb_id="kb1",
        file_id="f1",
        table_id="t1",
        row_id=row_id,
        company=company,
        company_source="column",
        product_model=model,
        specification={"规格": "12K"},
        source_span=f"p7:{row_id}",
    )


def _planner() -> RetrievalPlanner:
    repo = InMemoryTableFactRepository()
    repo.add_many([_fact("r1", "新创碳谷", "XC-12"), _fact("r2", "宝武碳业", "T700")])
    store = InMemoryVectorStore()
    store.upsert(
        _COLLECTION,
        [
            VectorRecord(
                id="c1",
                text="新创碳谷 碳纤维 型号 XC-12 高强",
                metadata={"kb_id": "kb1", "file_id": "f1", "chunk_type": "prose", "page": 1},
            ),
            VectorRecord(
                id="c2",
                text="generic 公司 介绍 boilerplate",
                metadata={"kb_id": "kb1", "file_id": "f1", "chunk_type": "prose", "page": 2},
            ),
        ],
    )
    return RetrievalPlanner(repo, store, collection=_COLLECTION)


def test_planner_detects_company_and_table_fact_is_first_and_isolated():
    pack = _planner().plan("新创碳谷生产什么型号", "kb1")
    assert pack.detected_company == "新创碳谷"
    assert pack.table_fact_hits == 1
    assert pack.items[0].source_type == "table_fact"
    table_fact_texts = [i.text for i in pack.items if i.source_type == "table_fact"]
    assert all("新创碳谷" in t and "宝武碳业" not in t for t in table_fact_texts)  # D5
    assert pack.items[0].source_span == "p7:r1"  # citation provenance survives


def test_planner_without_company_uses_vector_only():
    pack = _planner().plan("碳纤维 型号", "kb1")
    assert pack.detected_company is None
    assert pack.table_fact_hits == 0
    assert all(i.source_type == "chunk" for i in pack.items)
    assert pack.vector_hits >= 1


def test_answer_service_extractive_grounds_in_evidence():
    service = AnswerService(RetrievalService(_planner()))
    result = service.answer("新创碳谷生产什么型号", "kb1")
    assert result.refused is False
    assert "XC-12" in result.answer
    assert result.evidence.detected_company == "新创碳谷"


def test_answer_service_refuses_without_evidence():
    empty = RetrievalPlanner(
        InMemoryTableFactRepository(), InMemoryVectorStore(), collection=_COLLECTION
    )
    result = AnswerService(RetrievalService(empty)).answer("不存在的问题", "kb1")
    assert result.refused is True
    assert "未在知识库中找到" in result.answer


def test_grounded_prompt_forbids_fabrication_and_lists_evidence():
    pack = _planner().plan("新创碳谷生产什么型号", "kb1")
    prompt = build_grounded_prompt("新创碳谷生产什么型号", pack)
    assert "不得编造" in prompt
    assert "XC-12" in prompt
    assert "新创碳谷生产什么型号" in prompt


def test_db_result_dto_missing_fields_and_empty():
    dto = DbResultDTO(columns=["order_no"], rows=[], missing_fields=["production_base"])
    assert dto.is_empty is True
    assert dto.missing_fields == ["production_base"]
