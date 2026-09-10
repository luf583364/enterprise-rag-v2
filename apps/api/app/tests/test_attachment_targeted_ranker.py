from __future__ import annotations

import pytest

from app.domain.context.attachment_analysis import AttachmentSourceLocatorV1
from app.domain.retrieval.attachment_targeted import (
    AttachmentRetrievalUniverseMemberV1,
    AttachmentRetrievalUniverseV1,
    AttachmentTargetedChunkV1,
    AttachmentTargetedRetrievalPolicyV1,
    lexical_score,
    rank_attachment_targeted_chunks,
)


def _universe(*refs: str) -> AttachmentRetrievalUniverseV1:
    return AttachmentRetrievalUniverseV1(
        members=tuple(
            AttachmentRetrievalUniverseMemberV1(
                attachment_ref=ref,
                attachment_order=index,
                manifest_hash=("a" if index == 0 else "b") * 64,
                chunk_manifest_hash=("c" if index == 0 else "d") * 64,
                index_hash=("e" if index == 0 else "f") * 64,
            )
            for index, ref in enumerate(refs)
        )
    )


def _chunk(
    chunk_id: str,
    ordinal: int,
    text: str,
    *,
    attachment_ref: str = "attachment-a",
    vector: tuple[float, ...] | None = None,
    tokens: int = 2,
    page: int | None = None,
    heading_path: tuple[str, ...] = (),
    table_id: str | None = None,
    row_start: int | None = None,
) -> AttachmentTargetedChunkV1:
    return AttachmentTargetedChunkV1(
        attachment_ref=attachment_ref,
        chunk_id=chunk_id,
        ordinal=ordinal,
        text=text,
        content_hash=("0" + str(ordinal % 10)) * 32,
        token_estimate=tokens,
        locator=AttachmentSourceLocatorV1(
            page=page,
            heading_path=heading_path,
            table_id=table_id,
            row_start=row_start,
            row_end=row_start,
        ),
        vector=vector,
    )


def test_clause_locator_is_protected_ahead_of_semantic_result() -> None:
    result = rank_attachment_targeted_chunks(
        query="第八条怎么规定？",
        universe=_universe("attachment-a"),
        query_vector=(1.0, 0.0),
        chunks=(
            _chunk("semantic", 1, "付款期限另有约定", vector=(1.0, 0.0)),
            _chunk("clause-eight", 2, "第八条 违约责任", vector=(0.0, 1.0)),
        ),
    )

    assert result.outcome == "hits"
    assert result.chunks[0].chunk.chunk_id == "clause-eight"
    assert result.chunks[0].protected_exact_match is True
    assert result.reason_codes == ("ATTACHMENT_TARGETED_EXACT_LOCATOR_MATCH",)


@pytest.mark.parametrize(
    ("query", "chunk"),
    (
        ("标题：违约责任", _chunk("heading", 1, "责任说明", heading_path=("合同", "违约责任"))),
        ("第2页", _chunk("page", 1, "付款条件", page=2)),
        ("表2第3行", _chunk("table-row", 1, "应付金额", table_id="table-2", row_start=3)),
    ),
)
def test_structural_locators_are_deterministic(
    query: str, chunk: AttachmentTargetedChunkV1
) -> None:
    result = rank_attachment_targeted_chunks(
        query=query,
        universe=_universe("attachment-a"),
        chunks=(chunk,),
        allow_exact_locator_without_semantic=True,
    )

    assert result.outcome == "hits"
    assert result.chunks[0].protected_exact_match is True


def test_lexical_keyword_and_semantic_paraphrase_are_fused() -> None:
    result = rank_attachment_targeted_chunks(
        query="违约后需要承担什么后果",
        universe=_universe("attachment-a"),
        query_vector=(1.0, 0.0),
        chunks=(
            _chunk("lexical", 1, "违约责任包括赔偿损失", vector=(0.0, 1.0)),
            _chunk("semantic", 2, "未履行义务应赔付损失", vector=(1.0, 0.0)),
        ),
    )

    assert result.outcome == "hits"
    assert {item.chunk.chunk_id for item in result.chunks[:2]} == {"lexical", "semantic"}
    assert all(item.fused_score > 0.0 for item in result.chunks[:2])
    assert lexical_score("违约责任", "违约责任包括赔偿") > 0.0


def test_stable_ties_deduplicate_and_respect_multi_file_order() -> None:
    result = rank_attachment_targeted_chunks(
        query="付款",
        universe=_universe("attachment-a", "attachment-b"),
        chunks=(
            _chunk("a-1", 1, "付款安排", attachment_ref="attachment-a", vector=(1.0, 0.0)),
            _chunk("a-1", 1, "付款安排", attachment_ref="attachment-a", vector=(1.0, 0.0)),
            _chunk("b-1", 1, "付款安排", attachment_ref="attachment-b", vector=(1.0, 0.0)),
        ),
        query_vector=(1.0, 0.0),
    )

    assert result.outcome == "hits"
    assert [item.chunk.chunk_id for item in result.chunks[:2]] == ["a-1", "b-1"]


def test_neighbour_expansion_stays_inside_attachment_and_context_budget() -> None:
    result = rank_attachment_targeted_chunks(
        query="违约责任",
        universe=_universe("attachment-a"),
        chunks=(
            _chunk("one", 1, "背景", tokens=10),
            _chunk("two", 2, "违约责任", tokens=10, vector=(1.0, 0.0)),
            _chunk("three", 3, "后果", tokens=10),
        ),
        query_vector=(1.0, 0.0),
        policy=AttachmentTargetedRetrievalPolicyV1(max_context_tokens=10),
    )

    assert result.outcome == "hits"
    assert [item.chunk.chunk_id for item in result.chunks] == ["two"]
    assert result.context_tokens == 10


def test_empty_and_low_confidence_are_explicit() -> None:
    universe = _universe("attachment-a")
    assert (
        rank_attachment_targeted_chunks(query="付款", universe=universe, chunks=()).outcome
        == "empty"
    )
    low = rank_attachment_targeted_chunks(
        query="完全无关的外部问题",
        universe=universe,
        chunks=(_chunk("a", 1, "付款期限", vector=(0.0, 1.0)),),
        query_vector=(1.0, 0.0),
    )
    assert low.outcome == "low_confidence"
    assert low.reason_codes == ("ATTACHMENT_TARGETED_LOW_CONFIDENCE",)


def test_exact_match_does_not_silently_bypass_semantic_validation() -> None:
    result = rank_attachment_targeted_chunks(
        query="第八条",
        universe=_universe("attachment-a"),
        chunks=(_chunk("eight", 1, "第八条 违约责任"),),
    )

    assert result.outcome == "low_confidence"
    assert result.reason_codes == (
        "ATTACHMENT_TARGETED_EXACT_MATCH_NOT_AUTHORIZED_FOR_SEMANTIC_BYPASS",
    )


def test_ranker_rejects_foreign_or_divergent_duplicate_chunks() -> None:
    with pytest.raises(ValueError, match="outside the sealed universe"):
        rank_attachment_targeted_chunks(
            query="付款",
            universe=_universe("attachment-a"),
            chunks=(_chunk("foreign", 1, "付款", attachment_ref="attachment-b"),),
        )
    with pytest.raises(ValueError, match="divergent"):
        rank_attachment_targeted_chunks(
            query="付款",
            universe=_universe("attachment-a"),
            chunks=(
                _chunk("same", 1, "付款"),
                _chunk("same", 1, "不同内容"),
            ),
        )
