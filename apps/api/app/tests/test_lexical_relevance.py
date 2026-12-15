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
