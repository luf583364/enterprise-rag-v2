import pytest

from app.application.answer_service import (
    AnswerService,
    AuthorizedResourceRetrievalError,
    merge_evidence_packs,
)
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack


def test_multi_resource_merge_deduplicates_and_preserves_kb_index_lineage() -> None:
    procurement = EvidencePack(
        query="制度",
        index_version="procurement-v2",
        items=[
            _item("kb-procurement", "file-a", "采购审批要求", 0.91),
            _item("kb-procurement", "file-a", "采购审批要求", 0.80),
        ],
        vector_hits=2,
    )
    finance = EvidencePack(
        query="制度",
        index_version="finance-v3",
        items=[_item("kb-finance", "file-b", "付款审批要求", 0.88)],
        vector_hits=1,
    )

    merged = merge_evidence_packs(
        "制度",
        (
            ("kb-procurement", procurement),
            ("kb-finance", finance),
        ),
    )

    assert [item.text for item in merged.items] == ["采购审批要求", "付款审批要求"]
    assert [item.index_version for item in merged.items] == [
        "procurement-v2",
        "finance-v3",
    ]
    assert merged.searched_resource_ids == ["kb-procurement", "kb-finance"]
    assert merged.hit_resource_ids == ["kb-procurement", "kb-finance"]
    assert merged.vector_hits == 3
    assert merged.context_selection_mode == "multi_resource"


def test_multi_resource_merge_surfaces_partial_failure_and_global_budget() -> None:
    pack = EvidencePack(
        query="制度",
        items=[
            _item("kb-procurement", f"file-{index}", f"证据-{index}", 1 - index / 100)
            for index in range(25)
        ],
    )

    merged = merge_evidence_packs(
        "制度",
        (("kb-procurement", pack),),
        failed_resource_ids=("kb-finance",),
        max_items=20,
    )

    assert len(merged.items) == 20
    assert merged.failed_resource_ids == ["kb-finance"]
    assert merged.searched_resource_ids == ["kb-procurement", "kb-finance"]
    assert merged.context_dropped_count == 5


def test_authorized_merge_preserves_exact_identifier_after_provider_rerank() -> None:
    query = "查询合同号 HT0862603030006 的成交方式、牌号和数量"
    exact = EvidenceItem(
        text="合同号=HT0862603030006; 成交方式=FOB宁波; 牌号=T03; 数量=140",
        score=-9.0,
        retrieval_score=2.0,
        source_type="chunk",
        kb_id="xlsx",
        file_id="purchase-file",
        source_span="Sheet1:r1",
    )
    semantic_neighbours = [
        _item("xlsx", f"generic-{index}", f"采购合同相似行-{index}", 1.0 - index / 100)
        for index in range(20)
    ]
    pack = EvidencePack(query=query, items=[exact, *semantic_neighbours], reranked=True)

    merged = merge_evidence_packs(query, (("xlsx", pack),), max_items=20)

    assert merged.items[0].source_span == "Sheet1:r1"
    assert any("HT0862603030006" in item.text for item in merged.items)
    assert merged.searched_resource_ids == ["xlsx"]
    assert {item.kb_id for item in merged.items} == {"xlsx"}


def test_authorized_merge_does_not_truncate_bounded_exact_identifier_rows() -> None:
    query = "查询牌号 Y40 的订单记录"
    exact_rows = [
        EvidenceItem(
            text=f"headers: 牌号 / 数量\nrow: 牌号=Y40; 数量={row}",
            score=1.0 - row / 1000,
            source_type="chunk",
            kb_id="xlsx",
            file_id="purchase-file",
            table_id="purchase:Sheet1",
            row_id=f"r{row}",
            source_span=f"Sheet1:r{row}",
        )
        for row in range(1, 37)
    ]

    merged = merge_evidence_packs(
        query,
        (("xlsx", EvidencePack(query=query, items=exact_rows)),),
    )

    assert len(merged.items) == 36
    assert all("牌号=Y40" in item.text for item in merged.items)
    assert merged.context_dropped_count == 0


def test_multi_resource_retrieval_returns_governed_partial_result() -> None:
    class SelectiveRetrieval:
        def retrieve(self, query: str, kb_id: str, **_kwargs) -> EvidencePack:
            if kb_id == "kb-finance":
                raise TimeoutError("backend timeout")
            return EvidencePack(
                query=query,
                index_version="procurement-v2",
                items=[_item(kb_id, "file-a", "采购审批要求", 0.91)],
            )

    result = AnswerService(SelectiveRetrieval()).answer(
        "制度",
        "legacy-placeholder",
        resource_ids=("kb-procurement", "kb-finance"),
    )

    assert result.refused is False
    assert result.evidence.searched_resource_ids == ["kb-procurement", "kb-finance"]
    assert result.evidence.hit_resource_ids == ["kb-procurement"]
    assert result.evidence.failed_resource_ids == ["kb-finance"]


def test_multi_resource_retrieval_fails_closed_when_every_resource_fails() -> None:
    class FailingRetrieval:
        def retrieve(self, _query: str, _kb_id: str, **_kwargs) -> EvidencePack:
            raise TimeoutError("backend timeout")

    with pytest.raises(AuthorizedResourceRetrievalError) as captured:
        AnswerService(FailingRetrieval()).answer(
            "制度",
            "legacy-placeholder",
            resource_ids=("kb-procurement", "kb-finance"),
        )

    assert captured.value.code == "AUTHORIZED_RESOURCE_RETRIEVAL_UNAVAILABLE"
    assert captured.value.failed_resource_count == 2
    assert captured.value.failure_types == ("TimeoutError", "TimeoutError")
    assert str(captured.value) == "AUTHORIZED_RESOURCE_RETRIEVAL_UNAVAILABLE"


def _item(kb_id: str, file_id: str, text: str, score: float) -> EvidenceItem:
    return EvidenceItem(
        text=text,
        score=score,
        source_type="chunk",
        kb_id=kb_id,
        file_id=file_id,
    )
