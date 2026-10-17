from __future__ import annotations

from collections import Counter

import pytest

from app.domain.evidence.rank_fusion import evidence_identity_key, reciprocal_rank_fusion
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.domain.retrieval.evidence import EvidenceItem


def test_rrf_uses_only_one_based_local_rank_and_fixed_k_60() -> None:
    rankings = (
        (
            "kb-a",
            (
                _item("kb-a", "release-a", "chunk-a1", raw_score=-100.0),
                _item("kb-a", "release-a", "chunk-a2", raw_score=999.0),
            ),
        ),
        (
            "kb-b",
            (_item("kb-b", "release-b", "chunk-b1", raw_score=1000.0),),
        ),
    )

    fused = reciprocal_rank_fusion(rankings, max_items=20, require_lineage=True)

    assert [item.kb_id for item in fused] == ["kb-a", "kb-b", "kb-a"]
    assert fused[0].score == pytest.approx(1 / 61)
    assert fused[1].score == pytest.approx(1 / 61)
    assert fused[2].score == pytest.approx(1 / 62)
    assert fused[0].retrieval_score == -100.0
    assert fused[1].retrieval_score == 1000.0


def test_rrf_ties_are_stable_by_route_order_then_local_rank_then_identity() -> None:
    rankings = (
        ("kb-z", (_item("kb-z", "release-z", "chunk-z", raw_score=-1.0),)),
        ("kb-a", (_item("kb-a", "release-a", "chunk-a", raw_score=1.0),)),
        ("kb-m", (_item("kb-m", "release-m", "chunk-m", raw_score=0.0),)),
    )

    first = reciprocal_rank_fusion(rankings, max_items=20, require_lineage=True)
    second = reciprocal_rank_fusion(rankings, max_items=20, require_lineage=True)

    assert [item.kb_id for item in first] == ["kb-z", "kb-a", "kb-m"]
    assert [item.model_dump() for item in second] == [item.model_dump() for item in first]


def test_rrf_applies_a_fair_dynamic_quota_before_the_global_limit() -> None:
    rankings = tuple(
        (
            kb_id,
            tuple(
                _item(kb_id, f"release-{kb_id}", f"chunk-{kb_id}-{rank}", raw_score=rank)
                for rank in range(1, 11)
            ),
        )
        for kb_id in ("kb-a", "kb-b", "kb-c")
    )

    fused = reciprocal_rank_fusion(rankings, max_items=20, require_lineage=True)

    counts = Counter(item.kb_id for item in fused)
    assert len(fused) == 20
    assert counts == {"kb-a": 7, "kb-b": 7, "kb-c": 6}
    assert max(counts.values()) <= 7
    assert [item.knowledge_base_lineage.chunk_id for item in fused] == [
        *(f"chunk-{kb}-{rank}" for rank in range(1, 7) for kb in ("kb-a", "kb-b", "kb-c")),
        "chunk-kb-a-7",
        "chunk-kb-b-7",
    ]


@pytest.mark.parametrize("empty_count", [1, 2, 9])
def test_rrf_backfills_unused_empty_kb_capacity(empty_count: int) -> None:
    full = tuple(_item("kb-a", "release-a", f"a-{i}", raw_score=i) for i in range(20))
    rankings = (
        ("kb-a", full),
        *((f"kb-empty-{i}", ()) for i in range(empty_count)),
    )

    fused = reciprocal_rank_fusion(rankings, max_items=30, require_lineage=True)

    assert len(fused) == 20
    assert [item.knowledge_base_lineage.chunk_id for item in fused] == [f"a-{i}" for i in range(20)]
    assert [item.score for item in fused] == pytest.approx([1 / (61 + i) for i in range(20)])
    assert [item.retrieval_score for item in fused] == list(range(20))


@pytest.mark.parametrize("limit, expected_count", [(30, 21), (12, 12)])
def test_rrf_backfills_sparse_capacity_after_preserving_fair_candidates(
    limit: int, expected_count: int
) -> None:
    full = tuple(_item("kb-a", "release-a", f"a-{i}", raw_score=i) for i in range(20))
    sparse = (_item("kb-b", "release-b", "b-0", raw_score=1000),)

    fused = reciprocal_rank_fusion(
        (("kb-a", full), ("kb-b", sparse)), max_items=limit, require_lineage=True
    )

    assert len(fused) == expected_count
    assert fused[1].kb_id == "kb-b"
    assert [item.knowledge_base_lineage.chunk_id for item in fused if item.kb_id == "kb-a"] == [
        f"a-{i}" for i in range(expected_count - 1)
    ]
    assert fused == reciprocal_rank_fusion(
        (("kb-a", full), ("kb-b", sparse)), max_items=limit, require_lineage=True
    )


def test_rrf_backfill_deduplicates_without_renumbering_local_ranks() -> None:
    full = tuple(_item("kb-a", "release-a", f"a-{i}", raw_score=i) for i in range(6))
    duplicated = (full[0], full[0], full[1], full[2], full[2], *full[3:])

    fused = reciprocal_rank_fusion(
        (("kb-a", duplicated), ("kb-b", ()), ("kb-c", ())),
        max_items=6,
        require_lineage=True,
    )

    assert len(fused) == len({evidence_identity_key(item) for item in fused}) == 6
    assert [item.knowledge_base_lineage.chunk_id for item in fused] == [f"a-{i}" for i in range(6)]
    assert [item.score for item in fused] == pytest.approx(
        [1 / (60 + rank) for rank in (1, 3, 4, 6, 7, 8)]
    )


def test_rrf_backfill_preserves_protected_priority_and_hard_limit() -> None:
    full = tuple(_item("kb-a", "release-a", f"a-{i}", raw_score=i) for i in range(20))

    fused = reciprocal_rank_fusion(
        (("kb-a", full), ("kb-b", ())),
        max_items=6,
        require_lineage=True,
        protected_identities=(evidence_identity_key(full[-1]),),
    )

    assert [item.knowledge_base_lineage.chunk_id for item in fused] == [
        "a-19",
        "a-0",
        "a-1",
        "a-2",
        "a-3",
        "a-4",
    ]
    assert fused[0].score == pytest.approx(1 / 80)


@pytest.mark.parametrize("violation", ["kb", "lineage"])
def test_rrf_validates_over_quota_candidates_before_backfill(violation: str) -> None:
    valid = _item("kb-a", "release-a", "a-0", raw_score=1)
    invalid = _item("kb-a", "release-a", "a-1", raw_score=1).model_copy(
        update={"kb_id": "kb-outside"} if violation == "kb" else {"knowledge_base_lineage": None}
    )

    with pytest.raises(ValueError, match="resource ranking" if violation == "kb" else "lineage"):
        reciprocal_rank_fusion(
            (("kb-a", (valid, invalid)), ("kb-b", ())), max_items=2, require_lineage=True
        )


def test_rrf_identity_keeps_distinct_kb_and_release_atoms_but_deduplicates_exact_atom() -> None:
    exact = _item("kb-a", "release-a1", "chunk-shared", raw_score=0.1)
    duplicate = exact.model_copy(update={"score": 1000.0, "retrieval_score": 1000.0})
    rankings = (
        (
            "kb-a",
            (
                exact,
                duplicate,
                _item("kb-a", "release-a2", "chunk-shared", raw_score=0.2),
            ),
        ),
        (
            "kb-b",
            (_item("kb-b", "release-b", "chunk-shared", raw_score=0.3),),
        ),
    )

    fused = reciprocal_rank_fusion(rankings, max_items=20, require_lineage=True)

    assert len(fused) == 3
    assert {
        (item.kb_id, item.knowledge_base_lineage.kb_release_id)
        for item in fused
        if item.knowledge_base_lineage is not None
    } == {
        ("kb-a", "release-a1"),
        ("kb-a", "release-a2"),
        ("kb-b", "release-b"),
    }
    release_a1 = next(
        item
        for item in fused
        if item.knowledge_base_lineage is not None
        and item.knowledge_base_lineage.kb_release_id == "release-a1"
    )
    assert release_a1.retrieval_score == 0.1


def test_rrf_rejects_missing_lineage_on_the_pinned_path() -> None:
    legacy = EvidenceItem(
        text="legacy",
        score=0.9,
        source_type="chunk",
        kb_id="kb-a",
        file_id="doc-a",
    )

    with pytest.raises(ValueError, match="lineage"):
        reciprocal_rank_fusion(
            (("kb-a", (legacy,)),),
            max_items=20,
            require_lineage=True,
        )


def _item(
    kb_id: str,
    release_id: str,
    chunk_id: str,
    *,
    raw_score: float,
) -> EvidenceItem:
    document_id = f"doc-{kb_id}"
    lineage = KnowledgeBaseEvidenceLineageV1(
        source_kind="chunk",
        kb_id=kb_id,
        kb_release_id=release_id,
        content_version_id=f"content-{release_id}",
        document_index_version_id=f"index-{release_id}",
        document_id=document_id,
        document_revision_id=f"revision-{release_id}",
        chunk_id=chunk_id,
        content_hash="a" * 64,
    )
    return EvidenceItem(
        text=f"evidence {kb_id} {release_id} {chunk_id}",
        score=raw_score,
        retrieval_score=raw_score,
        source_type="chunk",
        kb_id=kb_id,
        file_id=document_id,
        index_version=lineage.document_index_version_id,
        knowledge_base_lineage=lineage,
    )
