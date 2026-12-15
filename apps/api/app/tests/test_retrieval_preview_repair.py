"""Regressions for misleading excerpts and unnecessary vector materialization."""

import pytest
from sqlalchemy import event

from app.api.knowledge_base_retrieval_preview import _citations
from app.application.knowledge_base.knowledge_base_retrieval_preview import rank_preview_candidates
from app.domain.retrieval.evidence import EvidenceItem
from app.infrastructure.vector.base import VectorRecord
from app.infrastructure.vector.memory_store import InMemoryVectorStore
from app.infrastructure.vector.sqlite_store import SqliteVectorStore
from app.tests.test_persistence_sqlite import _session_factory


def test_short_preview_keeps_both_subjects_visible():
    text = (
        "星远（南城）制造有限公司成立于2023年。"
        + "项目建设情况。" * 35
        + "星远股份有限公司成立于1996年，总部位于甲城。"
    )
    [hit] = _citations(
        "介绍一下星远？",
        [
            EvidenceItem(
                text=text,
                source_type="chunk",
                kb_id="kb",
                file_id="file",
            )
        ],
    )
    assert hit.focus_text is None
    assert hit.preview_text == text


def test_long_preview_discloses_multiple_equal_matches():
    text = "星远负责采购。" + "其他项目。" * 200 + "星远负责生产。" + "其他项目。" * 200
    [hit] = _citations(
        "介绍一下星远？",
        [
            EvidenceItem(
                text=text,
                source_type="chunk",
                kb_id="kb",
                file_id="file",
            )
        ],
    )
    assert hit.focus_text is None
    assert "星远负责生产。" in hit.preview_text


def test_rank_prefers_direct_description_of_explicit_short_name():
    child = EvidenceItem(
        text="星远（南城）设备厂成立于2023年。是星远装备股份有限公司（以下简称“星远”）的子公司。",
        source_type="chunk",
        kb_id="kb",
        file_id="child",
    )
    parent = child.model_copy(
        update={
            "text": "报告目录。星远装备股份有限公司成立于1996年。",
            "file_id": "parent",
        }
    )
    competing = child.model_copy(
        update={
            "text": "星远物流有限公司（以下简称“星远”）提供运输服务。",
            "file_id": "competing",
        }
    )
    ranked, subject = rank_preview_candidates("介绍一下星远？", [child, parent])
    assert ranked == [parent, child]
    assert (
        _citations("介绍一下星远？", ranked, subject)[0].focus_text
        == "星远装备股份有限公司成立于1996年。"
    )
    assert rank_preview_candidates("介绍一下星远（南城）设备厂。", [child, parent])[0][0] == child
    assert (
        rank_preview_candidates("介绍一下星远装备股份有限公司。", [child, parent])[0][0] == parent
    )
    assert rank_preview_candidates("介绍一下星远？", [child, parent, competing]) == (
        [child, parent, competing],
        None,
    )
    competing = competing.model_copy(
        update={"text": "星远（东城）物流有限公司（以下简称“星远”）提供运输服务。"}
    )
    assert rank_preview_candidates("介绍一下星远？", [child, parent, competing])[1] is None


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
def test_identifier_preview_reserves_room_for_other_authorized_files(tmp_path, backend):
    store = (
        InMemoryVectorStore()
        if backend == "memory"
        else SqliteVectorStore(_session_factory(tmp_path / "records.db"))
    )
    store.upsert(
        "c",
        [
            VectorRecord(id=key, text="试样规格 12K", metadata={"kb_id": kb, "file_id": file_id})
            for key, file_id, kb in (
                ("a1", "a", "kb"),
                ("a2", "a", "kb"),
                ("b1", "b", "kb"),
                ("0", "c", "other"),
            )
        ],
    )
    where = {"kb_id": "kb"}
    assert [hit.record.id for hit in store.query_identifiers("c", "12K", top_k=2, where=where)] == [
        "a1",
        "a2",
    ]
    hits = store.query_identifiers("c", "12K", top_k=2, where=where, diversify_sources=True)
    assert [hit.record.id for hit in hits] == ["a1", "b1"]


def test_preview_prefers_fields_that_support_the_requested_correspondence():
    row = EvidenceItem(
        text="headers: 型号 / 规格\nrow: 型号=样品A; 规格=12K",
        source_type="chunk",
        kb_id="kb",
        file_id="first",
        table_id="t",
        row_id="r1",
    )
    comparison = row.model_copy(
        update={
            "text": "headers: 样品甲 / 样品乙\nrow: 样品甲=12K; 样品乙=12K",
            "file_id": "second",
        }
    )
    mention = row.model_copy(
        update={"text": "目录：表中标有 12K 的那一行及其对应型号。", "row_id": None}
    )
    ranked, _ = rank_preview_candidates(
        "表中标有 12K 的那一行，对应型号是什么？", [mention, row, comparison]
    )
    assert ranked == [comparison, row, mention]


def test_direct_preview_uses_subject_description_after_report_title():
    item = EvidenceItem(
        text="星远设备有限公司扩建项目\n报告编号：01\n单位情况：星远设备有限公司，成立于2023年。母公司成立于1996年。",
        source_type="chunk",
        kb_id="kb",
        file_id="report",
    )
    query = "介绍一下星远设备有限公司。"
    ranked, subject = rank_preview_candidates(query, [item])
    assert (
        _citations(query, ranked, subject)[0].focus_text
        == "单位情况：星远设备有限公司，成立于2023年。"
    )


@pytest.mark.parametrize("read", ["inspect", "lexical", "identifier"])
def test_non_vector_reads_preserve_scope_without_selecting_vector_payload(tmp_path, read):
    sessions = _session_factory(tmp_path / "records.db")
    store = SqliteVectorStore(sessions)
    store.upsert(
        "c",
        [
            VectorRecord(
                id=key,
                text="XB-42 星远设备",
                metadata={
                    "kb_id": kb,
                    "file_id": key,
                    "enabled": True,
                },
            )
            for key, kb in [("allowed", "kb"), ("foreign", "other")]
        ],
    )
    sql = []
    engine = sessions.kw["bind"]

    def capture(_conn, _cursor, statement, *_args):
        sql.append(statement)

    event.listen(engine, "before_cursor_execute", capture)
    try:
        if read == "inspect":
            result = store.inspect_collection("c")
            assert len(result.records) == 2
            assert all(not record.embedded for record in result.records)
        else:
            query = store.query if read == "lexical" else store.query_identifiers
            result = query("c", "XB-42", where={"kb_id": "kb", "enabled": True})
            assert [hit.record.id for hit in result] == ["allowed"]
        # A boolean presence expression is needed for inspection; vector values are not.
        assert sql
        assert all("vector_records.embedding_json," not in statement for statement in sql)
    finally:
        event.remove(engine, "before_cursor_execute", capture)
