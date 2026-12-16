"""P3 skeleton: planner (table-fact first + vector fallback, D5), answer + refusal."""

from datetime import date

import pytest

from app.application.orchestration.answer_service import AnswerService
from app.application.knowledge_base.retrieval_service import RetrievalService
from app.domain.db.models import DbResultDTO
from app.domain.generation.grounded_prompt import build_grounded_prompt
from app.domain.retrieval.planner import RetrievalPlanner
from app.domain.table_facts.models import TableFact
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.infrastructure.vector.base import VectorRecord
from app.infrastructure.vector.memory_store import InMemoryVectorStore

_COLLECTION = "kb_default"


@pytest.mark.parametrize("raw", [False, True])
def test_document_scope_filters_recall_before_rerank_and_preserves_top_k(raw):
    from app.application.access.knowledge_base_access_guard import KnowledgeBaseSourceBinding
    from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
    from app.domain.knowledge_base.errors import KnowledgeBaseSnapshotError

    records = InMemoryVectorStore()
    records.upsert(
        _COLLECTION,
        [
            VectorRecord(
                id=f"chunk-{doc}", text="差旅制度", metadata={"kb_id": "kb1", "file_id": doc}
            )
            for doc in ("allowed", "unrelated")
        ],
    )
    planner = RetrievalPlanner(InMemoryTableFactRepository(), records, collection=_COLLECTION)

    class Reranker:
        def __init__(self):
            self.calls = []

        def rerank(self, query, items):
            self.calls.append(items)
            assert {item.file_id for item in items} == {"allowed"}
            return items

    reranker = Reranker()
    service = RetrievalService(planner, reranker=reranker)
    kwargs = {"source_bindings": (KnowledgeBaseSourceBinding("source", "kb1", ("allowed",)),)}
    result = (
        service.retrieve_raw("差旅制度", "kb1", **kwargs)
        if raw
        else service.retrieve(
            "差旅制度",
            "kb1",
            top_k=1,
            **kwargs,
        )
    )
    pack = result.pack if raw else result
    assert {item.file_id for item in pack.items} == {"allowed"}
    assert len(reranker.calls) == (0 if raw else 1)

    class LeakingPlanner:
        def plan(self, query, kb, **options):
            assert options["metadata_filter"]["file_id"] == "allowed"
            return EvidencePack(
                query=query,
                items=[
                    EvidenceItem(
                        text="must not enter a reranker",
                        kb_id=kb,
                        file_id="unrelated",
                        source_type="chunk",
                    )
                ],
            )

    service = RetrievalService(LeakingPlanner(), reranker=reranker)
    method = service.retrieve_raw if raw else service.retrieve
    with pytest.raises(KnowledgeBaseSnapshotError, match="DOCUMENT_SCOPE_VIOLATION"):
        method("差旅制度", "kb1", **kwargs)
    assert len(reranker.calls) == (0 if raw else 1)
    with pytest.raises(KnowledgeBaseSnapshotError, match="DOCUMENT_SCOPE_CONFLICT"):
        method("差旅制度", "kb1", metadata_filter={"file_id": "unrelated"}, **kwargs)


@pytest.mark.parametrize("raw", [False, True])
def test_two_bound_documents_share_recall_and_rerank_budgets(raw):
    from app.application.access.knowledge_base_access_guard import KnowledgeBaseSourceBinding
    from app.domain.knowledge_base.errors import KnowledgeBaseSnapshotError
    from app.domain.retrieval.policy import RetrievalProfile

    reads, reranks = [], []

    class Store(InMemoryVectorStore):
        def query_prepared(self, collection, text, context, **kwargs):
            reads.append((kwargs["where"]["file_id"], kwargs["top_k"], context))
            return super().query_prepared(collection, text, context, **kwargs)

    class Reranker:
        def rerank(self, query, items):
            reranks.append(items)
            return sorted(items, key=lambda item: item.file_id)

    store = Store()
    store.upsert(
        _COLLECTION,
        [
            VectorRecord(
                id=f"{doc}-{i}",
                text=f"数据 {i}",
                metadata={
                    "kb_id": "kb1",
                    "file_id": doc,
                    "source_span": f"r{i}",
                },
            )
            for doc in ("a", "b", "c")
            for i in range(5)
        ],
    )
    service = RetrievalService(
        RetrievalPlanner(InMemoryTableFactRepository(), store, collection=_COLLECTION),
        reranker=Reranker(),
        multi_kb_profile=RetrievalProfile(per_resource_recall_top_k=5),
    )
    kwargs = dict(source_bindings=(KnowledgeBaseSourceBinding("source", "kb1", ("a", "b")),))
    if raw:
        initial = service.retrieve_raw("数据", "kb1", **kwargs)
        pack = service.finalize_multi_kb("数据", (initial,), searched_resource_ids=("kb1",))
    else:
        pack = service.retrieve("数据", "kb1", **kwargs)
    assert [(doc, k) for doc, k, _ in reads] == [("a", 3), ("b", 2)]
    assert reads[0][2] is reads[1][2]
    assert len(reranks) == 1 and {i.file_id for i in reranks[0]} == {"a", "b"}
    assert [item.file_id for item in pack.items[:2]] == ["a", "b"]
    with pytest.raises(KnowledgeBaseSnapshotError, match="DOCUMENT_SCOPE_CARDINALITY_UNSUPPORTED"):
        service.retrieve("数据", "kb1", top_k=1, **kwargs)
    for bad in ({"file_id": "c"}, {"file_id_in": ("c",)}):
        with pytest.raises(KnowledgeBaseSnapshotError, match="DOCUMENT_SCOPE_CONFLICT"):
            service.retrieve("数据", "kb1", metadata_filter=bad, **kwargs)
    assert len(reads) == 2


def test_multi_document_rejects_wrong_scope_before_reranking():
    from types import SimpleNamespace
    from app.application.access.knowledge_base_access_guard import KnowledgeBaseSourceBinding
    from app.domain.knowledge_base.errors import KnowledgeBaseSnapshotError
    from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
    from app.domain.retrieval.metadata_filter import matches_vector_metadata

    class Planner:
        def plan(self, query, kb_id, **kwargs):
            assert kwargs["metadata_filter"] == {"file_id": "a"}
            return EvidencePack(
                query=query,
                items=[
                    EvidenceItem(
                        text="wrong document", kb_id=kb_id, file_id="b", source_type="chunk"
                    ),
                ],
            )

    class Reranker:
        def rerank(self, *args):
            pytest.fail("wrong document must not enter reranking")

    service = RetrievalService(Planner(), reranker=Reranker())
    kwargs = dict(source_bindings=(KnowledgeBaseSourceBinding("source", "kb1", ("a", "b")),))
    with pytest.raises(KnowledgeBaseSnapshotError, match="DOCUMENT_SCOPE_UNAVAILABLE"):
        service.retrieve("资料", "kb1", scope_grant=SimpleNamespace(document_ids=("a",)), **kwargs)
    with pytest.raises(KnowledgeBaseSnapshotError, match="DOCUMENT_SCOPE_VIOLATION"):
        service.retrieve("资料", "kb1", request_context=object(), **kwargs)
    where = {"file_id_in": ("a", "b")}
    assert matches_vector_metadata({"file_id": "a"}, where)
    assert not matches_vector_metadata({"file_id": "c"}, where)
    assert not matches_vector_metadata({}, where)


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


def test_cached_retrieval_service_records_current_request_embedding_identity():
    current = ["published-space-one"]
    service = RetrievalService(_planner(), embedding_fingerprint=lambda: current[0])
    first = service.retrieve("新创碳谷生产什么型号", "kb1")
    current[0] = "published-space-two"
    second = service.retrieve("新创碳谷生产什么型号", "kb1")
    assert first.embedding_fingerprint == "published-space-one"
    assert second.embedding_fingerprint == "published-space-two"


def test_planner_detects_company_and_table_fact_is_first_and_isolated():
    pack = _planner().plan("新创碳谷生产什么型号", "kb1")
    assert pack.detected_company == "新创碳谷"
    assert pack.table_fact_hits == 1
    assert pack.items[0].source_type == "table_fact"
    table_fact_texts = [i.text for i in pack.items if i.source_type == "table_fact"]
    assert all("新创碳谷" in t and "宝武碳业" not in t for t in table_fact_texts)  # D5
    assert pack.items[0].source_span == "p7:r1"  # citation provenance survives


def test_table_fact_evidence_includes_row_text_grade():
    # row_text carries 牌号, which product_model/specification drop. The evidence
    # text must surface it so 牌号 questions are answerable.
    repo = InMemoryTableFactRepository()
    fact = _fact("r1", "永成新材", "YC7系列")
    fact.row_text = "型号=YC7系列; 牌号=YC7S; 规格=12K; 拉伸强度 MPa=4900"
    repo.add_many([fact])
    planner = RetrievalPlanner(repo, InMemoryVectorStore(), collection=_COLLECTION)
    pack = planner.plan("永成新材生产什么型号", "kb1")
    text = pack.items[0].text
    assert "牌号=YC7S" in text
    assert "永成新材" in text


def test_planner_without_company_uses_vector_only():
    pack = _planner().plan("碳纤维 型号", "kb1")
    assert pack.detected_company is None
    assert pack.table_fact_hits == 0
    assert all(i.source_type == "chunk" for i in pack.items)
    assert pack.vector_hits >= 1


def test_planner_excludes_disabled_file_facts_and_vectors_without_deleting_them():
    repo = InMemoryTableFactRepository()
    repo.add_many([_fact("r1", "新创碳谷", "XC-12")])
    store = InMemoryVectorStore()
    store.upsert(
        _COLLECTION,
        [
            VectorRecord(
                id="c1",
                text="新创碳谷 碳纤维 型号 XC-12",
                metadata={"kb_id": "kb1", "file_id": "f1", "enabled": False},
            )
        ],
    )
    planner = RetrievalPlanner(
        repo,
        store,
        collection=_COLLECTION,
        is_file_enabled=lambda _kb_id, file_id: file_id != "f1",
    )

    pack = planner.plan("新创碳谷生产什么型号", "kb1")

    assert pack.items == []
    assert store.list_by_file(_COLLECTION, "f1")
    assert repo.all("kb1")


def test_planner_rechecks_live_document_availability_for_enabled_vector_hits():
    store = InMemoryVectorStore()
    store.upsert(
        _COLLECTION,
        [
            VectorRecord(
                id="still-enabled-after-tombstone",
                text="tombstoned document must not remain queryable",
                metadata={"kb_id": "kb1", "file_id": "f1", "enabled": True},
            ),
            VectorRecord(
                id="available",
                text="available document remains queryable",
                metadata={"kb_id": "kb1", "file_id": "f2", "enabled": True},
            ),
            VectorRecord(
                id="invalid-identity-type",
                text="numeric document identity must fail closed",
                metadata={"kb_id": "kb1", "file_id": 123, "enabled": True},
            ),
        ],
    )
    planner = RetrievalPlanner(
        InMemoryTableFactRepository(),
        store,
        collection=_COLLECTION,
        is_file_enabled=lambda kb_id, file_id: kb_id == "kb1" and file_id in {"f2", "123"},
    )

    pack = planner.plan("document queryable", "kb1", top_k=10)

    assert {item.file_id for item in pack.items} == {"f2"}
    assert store.list_by_file(_COLLECTION, "f1")


def test_planner_requires_nonblank_identity_and_literal_true_availability():
    store = InMemoryVectorStore()
    store.upsert(
        _COLLECTION,
        [
            VectorRecord(
                id="blank-file-id",
                text="blank identity must never reach the live guard",
                metadata={"kb_id": "kb1", "file_id": "   ", "enabled": True},
            ),
            VectorRecord(
                id="truthy-not-bool",
                text="truthy non-boolean guard result must fail closed",
                metadata={"kb_id": "kb1", "file_id": "f1", "enabled": True},
            ),
            VectorRecord(
                id="available",
                text="identity guard literal boolean true remains available",
                metadata={"kb_id": "kb1", "file_id": "f2", "enabled": True},
            ),
        ],
    )
    seen: list[str] = []

    def availability(_kb_id: str, file_id: str) -> bool:
        seen.append(file_id)
        if file_id == "f1":
            return 1  # type: ignore[return-value]
        return file_id == "f2"

    planner = RetrievalPlanner(
        InMemoryTableFactRepository(),
        store,
        collection=_COLLECTION,
        is_file_enabled=availability,
    )

    pack = planner.plan("identity guard", "kb1", top_k=10)

    assert {item.file_id for item in pack.items} == {"f2"}
    assert set(seen) == {"f1", "f2"}


def test_table_fact_availability_also_requires_nonblank_identity_and_literal_true():
    repo = InMemoryTableFactRepository()
    repo.add_many(
        [
            _fact("r1", "Guarded Company", "MODEL-1"),
            _fact("r2", "Guarded Company", "MODEL-2").model_copy(update={"file_id": "   "}),
        ]
    )
    seen: list[str] = []

    def truthy_not_bool(_kb_id: str, file_id: str) -> bool:
        seen.append(file_id)
        return 1  # type: ignore[return-value]

    planner = RetrievalPlanner(
        repo,
        InMemoryVectorStore(),
        collection=_COLLECTION,
        is_file_enabled=truthy_not_bool,
    )

    pack = planner.plan("model", "kb1", company="Guarded Company")

    assert pack.table_fact_hits == 0
    assert pack.items == []
    assert seen == ["f1"]


def test_planner_propagates_live_availability_failure_without_returning_vectors():
    store = InMemoryVectorStore()
    store.upsert(
        _COLLECTION,
        [
            VectorRecord(
                id="candidate",
                text="candidate must not survive a state-store outage",
                metadata={"kb_id": "kb1", "file_id": "f1", "enabled": True},
            )
        ],
    )
    planner = RetrievalPlanner(
        InMemoryTableFactRepository(),
        store,
        collection=_COLLECTION,
        is_file_enabled=lambda _kb_id, _file_id: (_ for _ in ()).throw(
            RuntimeError("state unavailable")
        ),
    )

    with pytest.raises(RuntimeError, match="state unavailable"):
        planner.plan("candidate", "kb1")


def test_planner_denies_cross_kb_table_fact_from_misbehaving_repository():
    fact = _fact("r1", "Other KB Company", "LEAK").model_copy(
        update={"kb_id": "kb-other", "file_id": "other-file"}
    )
    planner = RetrievalPlanner(
        _CrossKbFactRepository(fact),
        InMemoryVectorStore(),
        collection=_COLLECTION,
        is_file_enabled=lambda _kb_id, _file_id: True,
    )

    explicit = planner.plan("model", "kb1", company="Other KB Company")
    detected = planner.plan("Other KB Company model", "kb1")

    assert explicit.items == []
    assert detected.detected_company is None
    assert detected.items == []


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


def test_retrieval_service_uses_configured_default_top_k():
    planner = _CapturingPlanner()
    service = RetrievalService(planner, default_top_k=10)  # type: ignore[arg-type]

    service.retrieve("产品参数", "kb1")

    assert planner.seen_top_k == 10


def test_retrieval_period_filters_daily_notes_without_matching_standard_years():
    store = InMemoryVectorStore()
    store.upsert(
        _COLLECTION,
        [
            VectorRecord(
                id="old-note",
                text="项目知识总结 路由链路",
                metadata={
                    "kb_id": "kb1",
                    "file_id": "old",
                    "file_name": "2026-07-20.md",
                },
            ),
            VectorRecord(
                id="yesterday-note",
                text="项目知识总结 路由链路",
                metadata={
                    "kb_id": "kb1",
                    "file_id": "yesterday",
                    "file_name": "2026-07-22.md",
                },
            ),
            VectorRecord(
                id="formal-date",
                text="项目知识总结 正式日期元数据",
                metadata={
                    "kb_id": "kb1",
                    "file_id": "formal",
                    "file_name": "项目复盘.md",
                    "event_date": "2026-07-22",
                },
            ),
            VectorRecord(
                id="standard",
                text="项目知识总结 国家标准",
                metadata={
                    "kb_id": "kb1",
                    "file_id": "standard",
                    "file_name": "GB-T-26752-2020.md",
                },
            ),
        ],
    )
    planner = RetrievalPlanner(
        InMemoryTableFactRepository(),
        store,
        collection=_COLLECTION,
    )

    pack = RetrievalService(planner).retrieve(
        "知识总结",
        "kb1",
        top_k=10,
        period_start=date(2026, 7, 22),
        period_end=date(2026, 7, 22),
    )

    assert {item.file_id for item in pack.items} == {"yesterday", "formal"}


def test_answer_prompt_includes_the_governed_resolved_date():
    store = InMemoryVectorStore()
    store.upsert(
        _COLLECTION,
        [
            VectorRecord(
                id="daily-note",
                text="昨天的知识总结：完成了知识检索链路修复。",
                metadata={
                    "kb_id": "kb1",
                    "file_id": "daily-note",
                    "file_name": "2026-07-22.md",
                },
            )
        ],
    )
    planner = RetrievalPlanner(
        InMemoryTableFactRepository(),
        store,
        collection=_COLLECTION,
    )
    generator = _StreamingGenerator()
    service = AnswerService(RetrievalService(planner), generator=generator)

    result = service.stream_answer(
        "昨天的知识总结",
        "kb1",
        period_start=date(2026, 7, 22),
        period_end=date(2026, 7, 22),
    )
    list(result.chunks)

    assert generator.prompt is not None
    assert "系统已解析的时间范围：2026-07-22" in generator.prompt


def test_answer_service_streams_generator_tokens():
    generator = _StreamingGenerator()
    service = AnswerService(RetrievalService(_planner()), generator=generator)

    result = service.stream_answer("新创碳谷生产什么型号", "kb1")

    assert result.refused is False
    assert list(result.chunks) == ["第", "一", "段"]
    assert generator.prompt and "新创碳谷生产什么型号" in generator.prompt


def test_answer_service_stream_falls_back_to_sync_generate():
    generator = _SyncOnlyGenerator()
    service = AnswerService(RetrievalService(_planner()), generator=generator)  # type: ignore[arg-type]

    result = service.stream_answer("新创碳谷生产什么型号", "kb1")

    assert result.refused is False
    assert "".join(result.chunks) == "同步回答"


def test_answer_service_replaces_false_no_answer_when_evidence_exists():
    service = AnswerService(RetrievalService(_planner()), generator=_FalseNoAnswerGenerator())

    result = service.stream_answer("新创碳谷生产什么型号", "kb1")

    answer = "".join(result.chunks)
    assert result.evidence_answer_conflict is True
    assert "未在知识库中找到" not in answer
    assert "XC-12" in answer
    assert len(answer) < 500
    assert "自动生成结果与知识库证据不一致" in answer


def test_partial_coverage_limitation_is_not_treated_as_global_evidence_conflict():
    class _PartialCoverageGenerator:
        def stream_generate(self, _prompt, _evidence):
            yield "已检索到并总结了2026-07-22的内容。"
            yield "知识库没有提供2026-07-23和2026-07-24的内容，因此这两天无法总结。"

    service = AnswerService(
        RetrievalService(_planner()),
        generator=_PartialCoverageGenerator(),  # type: ignore[arg-type]
    )

    result = service.stream_answer("新创碳谷生产什么型号", "kb1")
    answer = "".join(result.chunks)

    assert result.evidence_answer_conflict is False
    assert "2026-07-22" in answer
    assert "2026-07-23" in answer
    assert "自动生成结果与知识库证据不一致" not in answer


def test_grounded_prompt_forbids_fabrication_and_lists_evidence():
    pack = _planner().plan("新创碳谷生产什么型号", "kb1")
    prompt = build_grounded_prompt(
        "新创碳谷生产什么型号", pack, current_query="再简短一点，只用文字。"
    )
    assert "不得编造" in prompt
    assert "XC-12" in prompt
    assert "新创碳谷生产什么型号" in prompt
    assert "再简短一点，只用文字。" in prompt
    assert "不扩大证据范围" in prompt
    assert "先以“结论：”" not in prompt


def test_db_result_dto_missing_fields_and_empty():
    dto = DbResultDTO(columns=["order_no"], rows=[], missing_fields=["production_base"])
    assert dto.is_empty is True
    assert dto.missing_fields == ["production_base"]


class _StreamingGenerator:
    def __init__(self) -> None:
        self.prompt: str | None = None

    def generate(self, prompt, _evidence):
        self.prompt = prompt
        return "同步回答"

    def stream_generate(self, prompt, _evidence):
        self.prompt = prompt
        yield "第"
        yield "一"
        yield "段"


class _SyncOnlyGenerator:
    def generate(self, _prompt, _evidence):
        return "同步回答"


class _FalseNoAnswerGenerator:
    def generate(self, _prompt, _evidence):
        return "未在知识库中找到相关信息。"

    def stream_generate(self, _prompt, _evidence):
        yield "未在知识库中"
        yield "找到相关信息。"


class _CapturingPlanner:
    def __init__(self) -> None:
        self.seen_top_k: int | None = None

    def plan(self, _query, _kb_id, *, company=None, top_k=5):
        self.seen_top_k = top_k
        return _planner().plan("新创碳谷生产什么型号?", "kb1", company=company, top_k=top_k)


class _CrossKbFactRepository(InMemoryTableFactRepository):
    def __init__(self, fact: TableFact) -> None:
        super().__init__()
        self._fact = fact

    def query_by_company(self, kb_id: str, company: str) -> list[TableFact]:
        del kb_id, company
        return [self._fact]

    def all(self, kb_id: str) -> list[TableFact]:
        del kb_id
        return [self._fact]
