import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.application.execution.authorized_resource_routing_service import _signals_from_route
from app.application.knowledge_base.retrieval_service import RetrievalService
from app.domain.agent_run.resource_selection import ResourceDescriptor
from app.domain.retrieval import business_terms
from app.domain.retrieval.planner import RetrievalPlanner
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.infrastructure.persistence.tables import VectorRecordRow
from app.infrastructure.vector.base import VectorRecord
from app.infrastructure.vector.base import term_candidates
from app.infrastructure.vector.memory_store import InMemoryVectorStore
from app.infrastructure.vector.sqlite_store import SqliteVectorStore


@pytest.mark.parametrize("global_ranking", [False, True])
@pytest.mark.parametrize("hybrid,compound", [(True, True), (False, True), (True, False)])
def test_complementary_passages_survive_whole_question_reranking(
    monkeypatch, global_ranking, hybrid, compound
):
    from app.tests.test_multi_kb_global_rerank import _CountingEmbedding

    monkeypatch.setattr(
        business_terms, "_catalog", lambda: {"lab": {"equivalents": [["轴承", "bearing"]]}}
    )
    question = "轴承维护周期及更换条件有哪些？" + ("扭矩单位是什么？" if compound else "")
    texts = {
        "a": "轴承维护周期及更换条件按工况确定。",
        "b": "轴承维护周期，按月检查。",
        "c": "组装规范\n轴承安装扭矩单位为牛米。",
        "d": "轴承维护周期及更换条件和扭矩单位不适用。",
    }
    store = InMemoryVectorStore(_CountingEmbedding())
    store.upsert(
        "test",
        [
            VectorRecord(
                id=k,
                text=t,
                metadata={
                    "kb_id": "lab",
                    "file_id": k,
                    "enabled": k != "d",
                },
            )
            for k, t in texts.items()
        ],
    )

    class WholeQuestionRanker:
        calls = 0

        def rerank(self, query, items):
            assert query == question
            self.calls += 1
            return sorted(items, key=lambda i: i.file_id)

    reranker = WholeQuestionRanker()
    service = RetrievalService(
        RetrievalPlanner(
            InMemoryTableFactRepository(),
            store,
            collection="test",
            identifier_hybrid_enabled=hybrid,
        ),
        reranker=reranker,
        identifier_hybrid_enabled=hybrid,
        query_policy={},
        default_top_k=6,
        context_config={"default_top_n": 2},
    )
    if global_ranking:
        raw = service.retrieve_raw(question, "lab")
        if hybrid and compound:
            assert [i.file_id for i in raw.pack.items[:2]] == ["a", "c"]
        pack = service.finalize_multi_kb(question, (raw,), searched_resource_ids=("lab",))
    else:
        pack = service.retrieve(question, "lab")
    assert reranker.calls == 1
    assert [i.file_id for i in pack.items] == (["a", "c"] if hybrid and compound else ["a", "b"])


def test_second_question_keeps_its_own_passage_within_term_budget():
    records = [
        VectorRecord(id="a", text="轴承维护周期及更换条件按工况确定。"),
        VectorRecord(id="b", text="轴承维护周期及更换条件，分级实施。"),
        VectorRecord(id="c", text="拆装操作要求\n轴承安装使用专用扳手，扭矩单位为牛米。"),
        VectorRecord(id="d", text="通用扳手的扭矩单位是什么？"),
    ]
    question = "轴承维护周期及更换条件有哪些？扭矩单位是什么？"
    for pool in (records, records[::-1]):
        hits = term_candidates(pool, question, ("轴承",), 2)
        assert [h.record.id for h in hits] == ["a", "c"]
        assert term_candidates(pool, question, ("轴承",), 1) == hits[:1]
        single = term_candidates(pool, question.split("？")[0], ("轴承",), 2)
        assert [h.record.id for h in single] == ["a", "b"]


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
@pytest.mark.parametrize(
    "kb_id, questions, text",
    [
        (
            "policy-v2",
            ["刚满10年能休几天年假？", "刚满10年能休几天年休假？"],
            "6.4 年休假规定\n已满10年未满20年，年休假10天。",
        ),
        (
            "PP",
            ["pp的包装要求是什么？", "聚丙烯的包装要求是什么？"],
            "聚丙烯包装要求\n每袋25公斤。",
        ),
    ],
)
def test_scoped_term_recall_keeps_original_question(backend, kb_id, questions, text):
    if backend == "sqlite":
        engine = create_engine("sqlite://")
        VectorRecordRow.__table__.create(engine)
        store = SqliteVectorStore(sessionmaker(engine))
    else:
        store = InMemoryVectorStore()
    for record_id, owner, enabled in [
        ("target", kb_id, True),
        ("disabled", kb_id, False),
        ("other", "elsewhere", True),
    ]:
        store.upsert(
            "test",
            [
                VectorRecord(
                    id=record_id,
                    text=text,
                    metadata={"kb_id": owner, "file_id": record_id, "enabled": enabled},
                )
            ],
        )
    planner = RetrievalPlanner(
        InMemoryTableFactRepository(), store, collection="test", identifier_hybrid_enabled=True
    )
    for query in questions:
        pack = planner.plan(query, kb_id, request_context=store.prepare_query(query))
        assert pack.query == query
        assert [item.file_id for item in pack.items] == ["target"]
        assert planner.plan(query, kb_id, metadata_filter={"file_id": "other"}).items == []


def test_related_unknown_ambiguous_and_identifier_terms(monkeypatch):
    for query, kb in [
        ("如何调休", "policy-v2"),
        ("有哪些休假", "policy-v2"),
        ("PPH-101", "PP"),
        ("X-PP", "PP"),
        ("pp", "policy-v2"),
        ("聚丙烯腈有什么用途", "PP"),
        ("新年假期安排", "policy-v2"),
    ]:
        assert not business_terms.search_terms(query, kb)
    monkeypatch.setattr(
        business_terms,
        "_catalog",
        lambda: {"domain": {"equivalents": [["甲概念", "ABC"], ["乙概念", "ABC"]]}},
    )
    assert not business_terms.search_terms("ABC有什么要求", "domain")


def test_profile_signals_use_only_reviewed_equivalence_in_descriptor_scope():
    descriptor = ResourceDescriptor(
        resource_id="policy-v2",
        source_id="kb",
        name="人事",
        routing_terms=("年休假",),
        retrieval_capabilities=("dense",),
        release_id="r",
        index_version="i",
    )
    assert _signals_from_route("年假条件是什么", (descriptor,)).routing_terms == ("年休假",)
    assert not _signals_from_route(
        "年假条件是什么", (descriptor.model_copy(update={"resource_id": "other"}),)
    ).routing_terms


def test_term_evidence_ranking_preserves_action_and_excludes_longer_distinct_term():
    records = [
        VectorRecord(id="wrong", text="聚丙烯腈的包装要求", metadata={"kb_id": "PP"}),
        VectorRecord(id="pack", text="聚丙烯产品的包装要求", metadata={"kb_id": "PP"}),
        VectorRecord(id="store", text="聚丙烯产品的贮存温度", metadata={"kb_id": "PP"}),
    ]
    for action, expected in [("包装要求", "pack"), ("贮存温度", "store")]:
        for spelling in ("PP", "聚丙烯"):
            query = spelling + "的" + action
            hits = term_candidates(records, query, business_terms.search_terms(query, "PP"), 2)
            assert hits[0].record.id == expected
            assert "wrong" not in [item.record.id for item in hits]
