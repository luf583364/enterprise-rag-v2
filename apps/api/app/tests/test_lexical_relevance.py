from pathlib import Path

import pytest

from app.domain.ingestion.parsers.base import ParsedBlock, ParsedDocument
from app.domain.retrieval.chunker import chunk_document
from app.domain.retrieval.lexical import lexical_scores
from app.domain.retrieval.quality import filter_low_quality
from app.infrastructure.vector.base import VectorRecord
from app.infrastructure.vector.memory_store import InMemoryVectorStore
from app.infrastructure.vector.sqlite_store import SqliteVectorStore
from app.tests.test_persistence_sqlite import _session_factory


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
@pytest.mark.parametrize("question", ["介绍一下星远装备？", "我想了解星远装备", "请介绍星远装备"])
def test_subject_recall_is_not_outvoted_by_question_framing(backend, question, tmp_path: Path):
    store = (
        InMemoryVectorStore()
        if backend == "memory"
        else SqliteVectorStore(_session_factory(tmp_path / "test.db"))
    )
    records = [
        VectorRecord(
            id=f"noise-{n}",
            text=f"介绍一下项目的工艺流程，相关内容见第{n}章。",
            metadata={"kb_id": "kb", "file_id": "noise", "enabled": True},
        )
        for n in range(30)
    ]
    records += [
        VectorRecord(
            id="company",
            text="星远装备成立于2012年。星远装备主营精密检测设备，设有生产及维修部门。",
            metadata={"kb_id": "kb", "file_id": "company", "enabled": True},
        )
    ]
    records += [
        VectorRecord(id="other-kb", text="星远装备", metadata={"kb_id": "other", "enabled": True}),
        VectorRecord(id="disabled", text="星远装备", metadata={"kb_id": "kb", "enabled": False}),
    ]
    store.upsert("c", records)
    hits = store.query("c", question, top_k=5, where={"kb_id": "kb", "enabled": True})
    assert [hit.record.id for hit in hits] == ["company"]
    assert not store.query("c", "银河航天基地", where={"kb_id": "kb", "enabled": True})


def test_lexical_scoring_keeps_exact_latin_terms_dates_and_negation():
    texts = ["2025 年 XB-42 不允许出口", "2024 年 XB-42 允许出口", "2025 年 XB-420 允许出口"]
    scores = lexical_scores("2025 年 XB-42 不允许出口", texts)
    assert scores[0] > max(scores[1:])
    assert lexical_scores("介绍信", ["介绍信用于人员入职。", "公司设备说明。"])[0] > 0
    assert lexical_scores("", texts) == [0, 0, 0]


def test_legacy_long_prose_respects_limit_without_losing_page_text():
    text = "项目承担设备检修。" * 100 + "验收期限为到货后五天。"
    doc = ParsedDocument(
        file_id="f",
        file_name="f.pdf",
        content_type="application/pdf",
        blocks=[
            ParsedBlock(block_id="p1", kind="paragraph", text=text, page=1, source_span="page:1"),
            ParsedBlock(
                block_id="p2",
                kind="paragraph",
                text="下一页独立内容。",
                page=2,
                source_span="page:2",
            ),
        ],
        tables=[],
    )
    records = chunk_document(doc, "kb", max_chars=120)
    assert all(len(r.text) <= 120 for r in records)
    assert "".join(r.text for r in records if r.metadata["page"] == 1) == text
    assert records[-1].metadata["page"] == 2
    assert all(r.metadata["source_span"] == f"page:{r.metadata['page']}" for r in records)


def test_splitting_does_not_filter_out_a_short_final_fact():
    text = "甲" * 119 + "。" + "期限五天。"
    doc = ParsedDocument(
        file_id="f",
        file_name="f.pdf",
        content_type="application/pdf",
        blocks=[ParsedBlock(block_id="b", kind="paragraph", text=text, page=1)],
        tables=[],
    )
    kept, stats = filter_low_quality(chunk_document(doc, "kb", max_chars=120))
    assert stats.dropped_tiny == 0
    assert "".join(record.text for record in kept) == text
    assert all(len(record.text) <= 120 for record in kept)


def test_preview_preserves_pdf_soft_line_wraps():
    from app.application.knowledge_base.knowledge_base_retrieval_preview import best_preview_passage

    text = "经营管理优势\n公司隶属星远装备集\n团，主要负责检测设备的研发和生产。"
    _, start, end = best_preview_passage("介绍一下星远装备", text)
    assert text[start:end] == text


class _ComparisonEmbedding:
    fingerprint = "comparison-test-v1"

    def embed_documents(self, texts):
        return [[1.0, 0.0] if "摘要" in text else [1.0, 0.5] for text in texts]

    def embed_query(self, text):
        return [1.0, 0.0]


def _comparison_record(key, filename, text, *, kb="kb", enabled=True, file_id=None):
    return VectorRecord(
        id=key,
        text=text,
        metadata={
            "kb_id": kb,
            "file_id": file_id or key,
            "file_name": filename,
            "enabled": enabled,
        },
    )


_PAIR = "《工程资料》和《年度简报》分别说园区输送管道有多长？能否直接认定为实测值？"
_SCOPE = {"kb_id": "kb", "enabled": True}
_DISTRACTORS = [
    _comparison_record(
        f"other-{i}", f"工程资料{i}.pdf", "工程资料和年度简报摘要，园区输送管道有多长？"
    )
    for i in range(4)
]
_LEFT = _comparison_record("left", "工程资料.docx", "园区输送管道设计全长160米。")
_RIGHT = _comparison_record("right", "年度简报.pdf", "园区输送管道全长为155米。")


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
@pytest.mark.parametrize("dense", [False, True])
def test_named_comparison_reserves_relevant_sources_before_cutoff(tmp_path, backend, dense):
    from dataclasses import replace

    embedder = _ComparisonEmbedding() if dense else None
    store = (
        InMemoryVectorStore(embedder)
        if backend == "memory"
        else SqliteVectorStore(_session_factory(tmp_path / "compare.db"), embedder)
    )
    store.upsert(
        "c",
        [
            *_DISTRACTORS,
            _LEFT,
            _RIGHT,
            _comparison_record("foreign", "年度简报.pdf", "园区输送管道长200米。", kb="elsewhere"),
            _comparison_record("disabled", "工程资料.docx", "园区输送管道长200米。", enabled=False),
            _comparison_record(
                "noise", "工程资料.docx", "园区输送管道的项目背景。", file_id="left"
            ),
        ],
    )
    for query in (_PAIR, "请对比《年度简报》与《工程资料》中的园区输送管道长度。"):
        context = store.prepare_query(query)
        hits = store.query_prepared("c", query, context, top_k=2, where=_SCOPE)
        assert {h.record.id for h in hits} == {"left", "right"} and len(hits) == 2
        assert store.query("c", query, top_k=2, where=_SCOPE) == hits
        if dense:
            raw = store.query_prepared(
                "c", query, replace(context, vector_only=True), top_k=2, where=_SCOPE
            )
            assert all(h.record.id.startswith("other-") for h in raw)
            assert all(0 < h.score < raw[0].score for h in hits)


@pytest.mark.parametrize(
    ("query", "second", "extra"),
    [
        ("排除" + _PAIR, _RIGHT, []),
        (_PAIR + "忽略第一份。", _RIGHT, []),
        ("《工程资料》和《年度简报》分别不采用园区输送管道长度。", _RIGHT, []),
        (_PAIR, _comparison_record("b", "年度简报修订.pdf", _RIGHT.text), []),
        (_PAIR, _comparison_record("b", "年度简报.pdf", "园区输送管道投资额为4亿元。"), []),
        (_PAIR, _comparison_record("b", "年度简报.pdf", "园区输送管道项目负责组长。"), []),
        (_PAIR, _comparison_record("b", "年度简报.pdf", "园区输送管道。另一条水渠全长35米。"), []),
        (_PAIR, _comparison_record("b", "年度简报.pdf", _RIGHT.text, enabled=False), []),
        (_PAIR, _comparison_record("b", "年度简报.pdf", _RIGHT.text, kb="other"), []),
        (_PAIR, _RIGHT, [_comparison_record("duplicate", "工程资料.pdf", "无关")]),
    ],
)
def test_unresolved_comparison_keeps_existing_rank(query, second, extra):
    store = InMemoryVectorStore(_ComparisonEmbedding())
    store.upsert("c", [*_DISTRACTORS, _LEFT, second, *extra])
    hits = store.query("c", query, top_k=2, where=_SCOPE)
    assert [hit.record.id for hit in hits] == ["other-0", "other-1"]


def test_named_comparison_preserves_ordinary_ranking_and_exact_scope():
    store = InMemoryVectorStore(_ComparisonEmbedding())
    store.upsert(
        "c",
        [
            *_DISTRACTORS,
            _comparison_record("old", "旧办法.pdf", "报销条件包括主管签字。"),
            _comparison_record("new", "新办法.docx", "报销条件包括部门审批。"),
        ],
    )
    query = "请比较《旧办法》与《新办法》中的报销条件。"
    hits = store.query("c", query, top_k=4, where=_SCOPE)
    assert [h.record.id for h in hits] == ["old", "new", "other-0", "other-1"]
    assert store.query("c", query, top_k=1, where=_SCOPE) == [hits[2]]
    assert store.query("c", query, top_k=4, where={**_SCOPE, "file_id": "new"}) == [hits[1]]


def test_zero_score_duplicate_still_makes_title_ambiguous():
    from app.domain.retrieval.lexical import limit_recall_candidates
    from app.domain.retrieval.vector_store_port import ScoredRecord

    prior = _LEFT.model_copy(
        update={"id": "old", "metadata": {**_LEFT.metadata, "revision_id": "old"}}
    )
    ranked = [
        ScoredRecord(record=record, score=score)
        for record, score in zip(
            [*_DISTRACTORS[:2], _LEFT, _RIGHT, prior], [1, 0.9, 0.8, 0.7, 0], strict=True
        )
    ]
    assert limit_recall_candidates(ranked, _PAIR, 2) == ranked[:2]
    assert limit_recall_candidates(ranked[:-1], _PAIR, 2) == ranked[2:4]
