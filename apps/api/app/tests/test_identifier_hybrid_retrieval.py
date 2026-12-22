from __future__ import annotations

from pathlib import Path

import anyio
import pytest
import yaml

from app.application.conversation.chat_service import _decompose_if_multi
from app.application.knowledge_base.retrieval_service import RetrievalService
from app.core.config import FeatureFlags
from app.domain.query.classifier import classify_query
from app.domain.retrieval.identifiers import extract_identifiers, matched_identifiers
from app.domain.retrieval.planner import RetrievalPlanner
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.infrastructure.vector.base import VectorRecord
from app.infrastructure.vector.memory_store import InMemoryVectorStore
from app.infrastructure.vector.sqlite_store import SqliteVectorStore
from app.tests._configuration_surface_fixtures import local_application_config
from app.tests.test_persistence_sqlite import _session_factory


class _MisleadingEmbedder:
    """Ranks the generic chunk above the exact identifier unless hybrid is on."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[0.0, 1.0] if "GQ3522" in text else [1.0, 0.0] for text in texts]

    def embed_query(self, text: str) -> list[float]:
        del text
        return [1.0, 0.0]


class _ReverseReranker:
    def rerank(self, query, items):
        del query
        return list(reversed(items))


class _TopTwentyReranker:
    def rerank(self, query, items):
        del query
        return list(items[:20])

    def rerank_candidates(self, query, items):
        return self.rerank(query, items)


class _UnavailableQueryEmbedder:
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]

    def embed_query(self, text: str) -> list[float]:
        del text
        raise RuntimeError("semantic embedding unavailable")


def _planner(*, enabled: bool) -> RetrievalPlanner:
    store = InMemoryVectorStore(_MisleadingEmbedder())
    store.upsert(
        "kb_default",
        [
            VectorRecord(
                id="generic",
                text="碳纤维项目 T800 产能与生产路线",
                metadata={"kb_id": "pdf", "file_id": "generic-file", "enabled": True},
            ),
            VectorRecord(
                id="exact",
                text="GQ3522 拉伸强度 3500~<4500 MPa，拉伸弹性模量 220~<260 GPa",
                metadata={"kb_id": "pdf", "file_id": "standard-file", "enabled": True},
            ),
        ],
    )
    return RetrievalPlanner(
        InMemoryTableFactRepository(),
        store,
        collection="kb_default",
        identifier_hybrid_enabled=enabled,
    )


def test_generic_identifier_extraction_is_not_bound_to_one_product() -> None:
    assert extract_identifiers("查询GQ3522的性能指标") == ("GQ3522",)
    assert "T800" in extract_identifiers("T800 12K 的技术参数")
    assert "GBT267522020" in extract_identifiers("GB/T 26752-2020 标准")


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
def test_exact_rows_exclude_longer_models_and_disconnected_cells(backend, tmp_path):
    store = (
        InMemoryVectorStore()
        if backend == "memory"
        else SqliteVectorStore(_session_factory(tmp_path / "rows.db"))
    )
    rows = ["XC29S", "XC29", "XC290", "XC29-A", "XC2; 数量=9", "TXC29", "XC29", "XC29"]
    store.upsert(
        "c",
        [
            VectorRecord(
                id=str(i),
                text=f"row: 型号={model}; 规格={i}K",
                metadata={
                    "kb_id": "kb",
                    "file_id": "f",
                    "table_id": "t",
                    "row_id": f"r{i}",
                    "enabled": i != 7,
                },
            )
            for i, model in enumerate(rows)
        ],
    )
    planner = RetrievalPlanner(
        InMemoryTableFactRepository(), store, collection="c", identifier_hybrid_enabled=True
    )
    service = RetrievalService(planner, identifier_hybrid_enabled=True)
    pack = service.retrieve("列出 XC29 的全部规格", "kb", top_k=2)
    assert [item.row_id for item in pack.items] == ["r1", "r6"]


def test_exact_match_preserves_aliases_and_partial_comparison_coverage():
    assert matched_identifiers("XC29 120K", "XC29S; 120K") == ("120K",)
    assert matched_identifiers("M100H 和 M200H", "注塑料 m100h/M200H") == ("M100H", "M200H")
    assert matched_identifiers("AB-123", "牌号=AB123") == ("AB123",)
    assert matched_identifiers("GB/T 26752-2020", "GB/T 26752—2020") == ("GBT267522020",)


def test_enabled_identifier_hybrid_outranks_semantic_neighbour() -> None:
    query = "聚丙烯腈基碳纤维GQ3522的性能指标"

    disabled = _planner(enabled=False).plan(query, "pdf", top_k=1)
    enabled = _planner(enabled=True).plan(query, "pdf", top_k=1)

    assert disabled.items[0].file_id == "generic-file"
    assert enabled.items[0].file_id == "standard-file"


def test_tombstoned_exact_identifier_hit_does_not_hide_available_semantic_fallback() -> None:
    planner = _planner(enabled=True)
    planner._is_file_enabled = lambda kb_id, file_id: (  # noqa: SLF001
        kb_id == "pdf" and file_id == "generic-file"
    )

    pack = planner.plan("聚丙烯腈基碳纤维GQ3522的性能指标", "pdf", top_k=2)

    assert [item.file_id for item in pack.items] == ["generic-file"]


def test_identifier_constraint_survives_provider_reranking() -> None:
    query = "聚丙烯腈基碳纤维GQ3522的性能指标"
    service = RetrievalService(
        _planner(enabled=True),
        reranker=_ReverseReranker(),
        identifier_hybrid_enabled=True,
    )

    pack = service.retrieve(query, "pdf", top_k=2)

    assert pack.items[0].file_id == "standard-file"


def test_exact_identifier_does_not_depend_on_semantic_embedding() -> None:
    store = InMemoryVectorStore(_UnavailableQueryEmbedder())
    store.upsert(
        "kb_default",
        [
            VectorRecord(
                id="exact-contract",
                text="合同号=HT0862603030006; 牌号=T03; 销售总额 USD=129500",
                metadata={"kb_id": "xlsx", "file_id": "purchase", "enabled": True},
            )
        ],
    )
    planner = RetrievalPlanner(
        InMemoryTableFactRepository(),
        store,
        collection="kb_default",
        identifier_hybrid_enabled=True,
    )

    pack = planner.plan("查询合同号 HT0862603030006", "xlsx", top_k=5)

    assert [item.file_id for item in pack.items] == ["purchase"]


@pytest.mark.parametrize("target", ["T03", "Y40"])
def test_exact_identifier_rows_are_complete_and_source_ordered_beyond_semantic_top_k(
    target: str,
) -> None:
    store = InMemoryVectorStore()
    records = [
        VectorRecord(
            id=f"sales-row-{row_number}",
            text=(
                f"headers: 牌号 / 数量 / 交期\nrow: 牌号={target}; 数量={row_number}; 交期=46173"
            ),
            metadata={
                "kb_id": "xlsx",
                "file_id": "purchase",
                "table_id": "purchase:Sheet1",
                "row_id": f"r{row_number}",
                "enabled": True,
            },
        )
        for row_number in range(1, 20)
    ]
    records.append(
        VectorRecord(
            id="semantic-neighbour",
            text="headers: 牌号 / 数量\nrow: 牌号=OTHER99; 数量=999",
            metadata={
                "kb_id": "xlsx",
                "file_id": "purchase",
                "table_id": "purchase:Sheet1",
                "row_id": "r20",
                "enabled": True,
            },
        )
    )
    store.upsert("kb_default", records)
    planner = RetrievalPlanner(
        InMemoryTableFactRepository(),
        store,
        collection="kb_default",
        identifier_hybrid_enabled=True,
    )

    pack = planner.plan(f"查询牌号 {target} 的订单记录", "xlsx", top_k=15)

    assert len(pack.items) == 19
    assert [item.row_id for item in pack.items] == [f"r{row}" for row in range(1, 20)]
    assert all(f"牌号={target}" in item.text for item in pack.items)


@pytest.mark.parametrize("global_path", [False, True])
def test_exact_identifier_row_set_uses_bounded_complete_context_budget(global_path) -> None:
    store = InMemoryVectorStore()
    store.upsert(
        "kb_default",
        [
            VectorRecord(
                id=f"sales-row-{row_number}",
                text=(
                    "headers: 牌号 / 数量 / 成交方式 / 备注 / 交期\n"
                    f"row: 牌号=Y40; 数量={row_number}; 成交方式=FOB宁波; "
                    f"备注={'已上传交单资料' * 40}; 交期=46173"
                ),
                metadata={
                    "kb_id": "xlsx",
                    "file_id": "purchase",
                    "table_id": "purchase:Sheet1",
                    "row_id": f"r{row_number}",
                    "enabled": True,
                },
            )
            for row_number in range(1, 37)
        ],
    )
    planner = RetrievalPlanner(
        InMemoryTableFactRepository(),
        store,
        collection="kb_default",
        identifier_hybrid_enabled=True,
    )
    service = RetrievalService(
        planner,
        reranker=_TopTwentyReranker(),
        query_policy={
            "list": {
                "candidate_k": 15,
                "rerank_top_n": 8,
                "context_top_n": 4,
                "max_context_tokens": 6000,
            }
        },
        context_config={"default_top_n": 4, "max_context_tokens": 6000},
        identifier_hybrid_enabled=True,
    )

    query = "查询牌号 Y40 的订单记录，输出数量、成交方式和交期"
    if global_path:
        raw = service.retrieve_raw(query, "xlsx")
        pack = service.finalize_multi_kb(query, (raw,), searched_resource_ids=("xlsx",))
        assert pack.rerank_input_count > pack.rerank_top_n
    else:
        pack = service.retrieve(query, "xlsx")

    assert len(pack.items) == 36
    assert pack.context_tokens > 6000
    assert [item.row_id for item in pack.items] == [f"r{row}" for row in range(1, 37)]
    assert pack.context_selection_mode == "identifier_complete_rows"


def test_identifier_hybrid_flag_defaults_off_and_local_profile_enables_it(monkeypatch) -> None:
    monkeypatch.delenv("FF_V2_IDENTIFIER_HYBRID_RETRIEVAL", raising=False)
    assert FeatureFlags(_env_file=None).identifier_hybrid_retrieval is False

    monkeypatch.setenv("FF_V2_IDENTIFIER_HYBRID_RETRIEVAL", "true")
    assert FeatureFlags(_env_file=None).identifier_hybrid_retrieval is True

    root = Path(__file__).resolve().parents[4]
    local = local_application_config(root)
    example = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )
    assert example["feature_flags"]["identifier_hybrid_retrieval"] is False
    assert local["feature_flags"]["identifier_hybrid_retrieval"] is True


def test_exact_business_identifier_field_list_is_not_full_table_aggregation() -> None:
    query = (
        "查询合同号 HT0862603030006，列出成交方式、牌号、数量、销售单价 USD、"
        "销售总额 USD、采购单价 USD、采购总额 USD 和交期。"
    )

    result = classify_query(query)

    assert result.query_type == "list"
    assert result.is_table_aggregation is False


def test_question_decomposition_cannot_drop_an_exact_identifier() -> None:
    query = "查询合同号 HT0862603030006 的成交方式以及交期"

    class DroppingDecomposer:
        def decompose(self, _query: str) -> list[str]:
            return ["成交方式是什么", "交期是什么"]

    result = anyio.run(_decompose_if_multi, DroppingDecomposer(), query)

    assert result == [query]
