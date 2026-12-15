import json
from hashlib import sha256
from types import SimpleNamespace as NS

import pytest

from app.domain.agent_run.attachment_analysis_draft import AttachmentDraftReviewV1
from app.domain.agent_run.attachment_read import AttachmentReadSource
from app.domain.context.attachment_analysis import (
    AttachmentAnalysisManifestV1,
    AttachmentSegmentV1,
    AttachmentSourceLocatorV1,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.schemas.events import AnswerDeltaEvent, DoneEvent
from app.tests.test_bounded_chat_agent import run_agent, request


def material(ref, text):
    return AttachmentReadSource(
        AttachmentAnalysisManifestV1(
            attachment_ref=ref,
            file_name=ref + ".docx",
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            content_hash=sha256(text.encode()).hexdigest(),
            segments=(
                AttachmentSegmentV1(
                    segment_id="block:0",
                    kind="text",
                    text=text,
                    locator=AttachmentSourceLocatorV1(source_span="paragraph:0"),
                ),
            ),
        ),
        "v1",
        "a" * 64,
    )


@pytest.mark.anyio
async def test_read_but_omitted_requirement_returns_source_and_edit_position(tmp_path):
    text = "仅限室内，18–25 ℃；保修期限尚未确认，需负责人补充。"
    proposal = {
        "claims": [
            {
                "source_refs": ["attachment"],
                "document": {"slot": "conclusion", "body": "仅限室内，18–25 ℃。"},
            },
            {
                "source_refs": ["attachment"],
                "document": {"slot": "finding", "title": "待补充", "body": "需负责人补充。"},
            },
        ]
    }
    revised = {"slot": "finding", "title": "待补充", "body": "保修期限尚未确认，需负责人补充。"}
    seen = []

    async def delegate(req, **kwargs):
        candidate = kwargs["attachment_analysis_draft"]
        seen.append(candidate)
        if len(seen) == 1:
            kwargs["attachment_draft_review_consumer"](
                AttachmentDraftReviewV1(
                    request_id=kwargs["request_id_override"],
                    draft_hash=canonical_sha256(candidate),
                    rejected_documents=(),
                    coverage_document_indices=(1,),
                    allowed_source_refs=("attachment",),
                    missing_requirements=[
                        {
                            "requirement_id": "R1",
                            "requirement": "说明保修期限",
                            "reason": "遗漏未知状态",
                        }
                    ],
                )
            )
        else:
            assert candidate.claims[0] == seen[0].claims[0]
            assert candidate.claims[1].document.body == revised["body"]
        kwargs["delivery_view_consumer"](
            NS(
                view_model_id="checked",
                status="partial" if len(seen) == 1 else "ready",
                blocks=[],
                citations=(),
            )
        )
        yield AnswerDeltaEvent(content="partial" if len(seen) == 1 else revised["body"])
        yield DoneEvent(request_id="test-request", latency_ms=1)

    state, inputs, events, _ = await run_agent(
        tmp_path,
        [
            ("read_attachment", {"attachment_ref": "attachment"}),
            ("submit_attachment_analysis", {"draft": proposal}),
            (
                "revise_attachment_analysis",
                {"revisions": [{"candidate_index": 1, "document": revised}]},
            ),
        ],
        read_manifest=lambda ref: material(ref, text),
        delegate=delegate,
    )
    feedback = json.loads([m for m in inputs[2]["messages"] if m["role"] == "tool"][-1]["content"])
    assert feedback["rejected_documents"] == []
    assert feedback["coverage_documents"][0]["candidate_index"] == 1
    assert feedback["coverage_documents"][0]["document"]["body"] == "需负责人补充。"
    assert text in feedback["selected_source_text"].values()
    location = next(iter(feedback["selected_source_locations"].values()))
    assert location["source_ref"] == "attachment" and location["source_version"] == "v1"
    assert location["locator"]["source_span"] == "paragraph:0"
    assert len(seen) == 2 and sum(c["name"] == "read_attachment" for c in state["tool_calls"]) == 1
    assert [e.content for e in events if e.type == "answer_delta"] == [revised["body"]]
    assert not any(e.type == "error" for e in events)


def test_repair_context_suggests_only_read_neighbors_from_the_selected_source():
    from app.domain.agent_run.attachment_read import adjacent_read_context, READ_CHAR_LIMIT

    keys = [f"attachment:chunk:{n}:aaaaaaaaaaaaaaaa" for n in range(1, 9)]
    read = dict(
        zip(
            keys,
            [
                "公司",
                "基地简介",
                "装置说明",
                "未在本轮读取",
                "其它章节",
                "x" * (READ_CHAR_LIMIT + 1),
                "参数表",
                "单位",
            ],
            strict=True,
        )
    )
    sources = {
        "attachment": {"read_chunks": read, "reused_chunk_ids": [keys[3]]},
        "foreign": {"read_chunks": {"foreign:chunk:2:aaaaaaaaaaaaaaaa": "其它文件"}},
    }
    selected = {keys[2]: read[keys[2]], keys[6]: read[keys[6]]}
    assert adjacent_read_context(sources, selected) == {keys[1]: "基地简介", keys[7]: "单位"}


@pytest.mark.anyio
@pytest.mark.parametrize("invalid", [None, "other_row", "replace", "source"])
async def test_coverage_deficient_record_can_be_completed_without_rewriting_verified_rows(
    tmp_path, invalid
):
    text = "项目甲已受理。此表为上期快照，不能证明当前处理进展。项目乙待补单。"
    rows = [
        ["项目甲", "已受理", "仅载有受理记录", "原文明确"],
        ["项目乙", "待补单", "需补单", "原文明确"],
    ]
    draft = {
        "claims": [
            {
                "source_refs": ["attachment"],
                "statement_kind": "fact",
                "source_type_column": 3,
                "record_set": {
                    "title": "登记",
                    "columns": ["项目", "登记状态", "当前进展", "来源性质"],
                    "rows": rows,
                },
            }
        ]
    }
    replacement = "按上期快照无法确认项目甲当前进展，需本期处理记录。"
    seen = []

    async def delegate(req, **kwargs):
        candidate = kwargs["attachment_analysis_draft"]
        seen.append(candidate)
        if len(seen) == 1:
            kwargs["attachment_draft_review_consumer"](
                AttachmentDraftReviewV1(
                    request_id=kwargs["request_id_override"],
                    draft_hash=canonical_sha256(candidate),
                    rejected_documents=(),
                    coverage_record_coordinates=((0, 0),),
                    allowed_source_refs=("attachment",),
                    missing_requirements=[
                        {
                            "requirement_id": "R1",
                            "requirement": "逐项说明当前进展",
                            "reason": "项目甲未回应当前进展",
                        }
                    ],
                )
            )
        else:
            record = candidate.claims[0].record_set
            assert record.rows[0] == ("项目甲", "已受理", replacement, "原文明确")
            assert record.rows[1] == tuple(rows[1])
            assert record.columns == seen[0].claims[0].record_set.columns
        kwargs["delivery_view_consumer"](
            NS(
                view_model_id="checked",
                status="partial" if len(seen) == 1 else "ready",
                blocks=[],
                citations=(),
            )
        )
        yield AnswerDeltaEvent(content="partial" if len(seen) == 1 else replacement)
        yield DoneEvent(request_id="test-request", latency_ms=1)

    edit = {
        "candidate_index": 0,
        "row_index": 0,
        "cell_updates": [{"column_index": 2, "value": replacement}],
    }
    turns = [
        ("read_attachment", {"attachment_ref": "attachment"}),
        ("submit_attachment_analysis", {"draft": draft}),
    ]
    if invalid:
        bad = dict(edit)
        if invalid == "other_row":
            bad["row_index"] = 1
        if invalid == "replace":
            bad.pop("cell_updates")
            bad["values"] = ["项目甲", "已受理", replacement, "原文明确"]
        if invalid == "source":
            bad["cell_updates"] = [{"column_index": 3, "value": "补充建议"}]
        turns.append(("revise_attachment_analysis", {"record_revisions": [bad]}))
    turns.append(("revise_attachment_analysis", {"record_revisions": [edit]}))
    state, inputs, events, _ = await run_agent(
        tmp_path, turns, read_manifest=lambda ref: material(ref, text), delegate=delegate
    )
    feedback = json.loads([m for m in inputs[2]["messages"] if m["role"] == "tool"][-1]["content"])
    assert feedback["coverage_record_coordinates"] == [[0, 0]]
    assert feedback["coverage_records"][0]["record_set"]["rows"] == [rows[0]]
    assert text in feedback["selected_source_text"].values()
    from app.domain.agent_run.context_retention import project_task_state, _receipt

    assert project_task_state({**state, "draft_review": feedback})["review"][
        "coverage_record_coordinates"
    ] == [[0, 0]]
    retained = _receipt(
        {"id": "old", "function": {"name": "submit_attachment_analysis", "arguments": "{}"}},
        {"content": json.dumps(feedback)},
    )
    assert retained["coverage_record_coordinates"] == [[0, 0]]
    assert retained["coverage_records"] == feedback["coverage_records"]
    if invalid:
        rejection = json.loads(
            [m for m in inputs[3]["messages"] if m["role"] == "tool"][-1]["content"]
        )
        assert rejection["status"] == "invalid_parameters" and rejection["side_effects"] is False
    assert len(seen) == 2
    assert [e.content for e in events if e.type == "answer_delta"] == [replacement]


@pytest.mark.anyio
@pytest.mark.parametrize("source_in_review", [True, False])
async def test_repair_recovers_only_a_read_receipt_in_the_current_review_scope(
    tmp_path, source_in_review
):
    text = "保修期限尚未确认，需负责人补充。"
    manifest = {"owned": material("owned", text), "other": material("other", "另一附件的内容。")}
    draft = {
        "claims": [
            {"source_refs": ["owned"], "document": {"slot": "conclusion", "body": "保修期为一年。"}}
        ]
    }
    calls = []

    async def delegate(req, **kwargs):
        candidate = kwargs["attachment_analysis_draft"]
        calls.append(candidate)
        if len(calls) == 1:
            kwargs["attachment_draft_review_consumer"](
                AttachmentDraftReviewV1(
                    request_id=kwargs["request_id_override"],
                    draft_hash=canonical_sha256(candidate),
                    rejected_documents=[
                        {
                            "candidate_index": 0,
                            "slot": "conclusion",
                            "reason_code": "ATTACHMENT_SEMANTIC_NOT_ENTAILED",
                        }
                    ],
                )
            )
        kwargs["delivery_view_consumer"](
            NS(
                view_model_id="checked",
                status="partial" if len(calls) == 1 else "ready",
                blocks=[],
                citations=(),
            )
        )
        yield AnswerDeltaEvent(content="pending" if len(calls) == 1 else text)
        yield DoneEvent(request_id="test-request", latency_ms=1)

    state, inputs, events, _ = await run_agent(
        tmp_path,
        [
            ("read_attachment", {"attachment_ref": "owned"}),
            ("read_attachment", {"attachment_ref": "other"}),
            ("submit_attachment_analysis", {"draft": draft}),
            ("recover_tool_observation", {"call_id": "call-1" if source_in_review else "call-2"}),
            (
                "revise_attachment_analysis",
                {
                    "revisions": [
                        {"candidate_index": 0, "document": {"slot": "conclusion", "body": text}}
                    ]
                },
            ),
        ],
        read_manifest=manifest.__getitem__,
        delegate=delegate,
        chat_request=request(attachment_refs=["owned", "other"]),
    )
    recovered = json.loads(
        [m for m in inputs[-1]["messages"] if m["role"] == "tool"][-1]["content"]
    )
    if source_in_review:
        assert recovered["status"] == "context_recovered"
        assert recovered["observation"]["read_chunks"][0]["text"] == text
    else:
        assert recovered["status"] == "unavailable" and "observation" not in recovered
    assert sum(item["name"] == "read_attachment" for item in state["tool_calls"]) == 2
    assert [event.content for event in events if event.type == "answer_delta"] == [text]


@pytest.mark.anyio
@pytest.mark.parametrize("text", ["设备验收状态仍待现场确认。", "教学活动的报名人数尚未统计。"])
@pytest.mark.parametrize("mode", ["read", "foreign", "invented_chunk"])
async def test_revision_unread_source_enters_normal_read_before_draft_mutation(
    tmp_path, text, mode
):
    sources = {
        "original": material("original", "已记录历史情况。"),
        "supplement": material("supplement", text),
    }
    proposal = {
        "claims": [
            {
                "source_refs": ["original"],
                "document": {"slot": "conclusion", "body": "已记录历史情况。"},
            },
            {
                "source_refs": ["original"],
                "document": {"slot": "overview", "title": "概述", "body": "材料包含历史记录。"},
            },
            {
                "source_refs": ["original"],
                "document": {"slot": "finding", "title": "已知", "body": "已记录历史情况。"},
            },
        ]
    }
    addition = {
        "source_refs": ["supplement"],
        "document": {"slot": "finding", "title": "待确认事项", "body": text},
    }
    if mode == "foreign":
        addition["source_refs"] = ["outside"]
    if mode == "invented_chunk":
        addition["source_chunk_ids"] = ["not-read"]
    seen = []

    async def delegate(req, **kwargs):
        candidate = kwargs["attachment_analysis_draft"]
        seen.append(candidate)
        if len(seen) == 1:
            kwargs["attachment_draft_review_consumer"](
                AttachmentDraftReviewV1(
                    request_id=kwargs["request_id_override"],
                    draft_hash=canonical_sha256(candidate),
                    rejected_documents=(),
                    missing_requirements=[
                        {
                            "requirement_id": "R1",
                            "requirement": "说明待确认事项",
                            "reason": "未回答",
                        }
                    ],
                    allowed_source_refs=("original", "supplement"),
                )
            )
        else:
            assert candidate.claims[:3] == seen[0].claims
            assert candidate.claims[3].source_chunk_ids
        kwargs["delivery_view_consumer"](
            NS(
                view_model_id="checked",
                status="partial" if len(seen) == 1 else "ready",
                blocks=[],
                citations=(),
            )
        )
        yield AnswerDeltaEvent(
            content="partial" if len(seen) == 1 else candidate.claims[3].document.body
        )
        yield DoneEvent(request_id="test-request", latency_ms=1)

    turns = [
        ("read_attachment", {"attachment_ref": "original"}),
        ("submit_attachment_analysis", {"draft": proposal}),
        ("revise_attachment_analysis", {"additions": [addition]}),
    ]
    if mode == "read":
        turns.extend(
            [
                (
                    "read_attachment",
                    {
                        "attachment_ref": "supplement",
                        "query": text,
                        "gap": {
                            "missing": "待确认事项",
                            "impact": "回答不完整",
                            "target": "补充记录",
                            "stop_when": "取得具体记录",
                        },
                    },
                ),
                ("revise_attachment_analysis", {"additions": [addition]}),
            ]
        )
    state, inputs, events, _ = await run_agent(
        tmp_path,
        turns,
        read_manifest=sources.__getitem__,
        delegate=delegate,
        chat_request=request(attachment_refs=["original", "supplement"]),
    )
    if mode == "read":
        feedback = json.loads(
            [m for m in inputs[3]["messages"] if m["role"] == "tool"][-1]["content"]
        )
        assert feedback["status"] == "read_required" and feedback["side_effects"] is False
        assert feedback["attachment_refs"] == ["supplement"]
        assert len(seen) == 2 and len(state["analysis_draft"]["claims"]) == 4
        assert [e.content for e in events if e.type == "answer_delta"] == [text]
        assert not any(e.type == "error" for e in events)
        assert [
            c["outcome"] for c in state["tool_calls"] if c["name"] == "revise_attachment_analysis"
        ] == ["read_required", "submitted"]
    else:
        assert len(seen) == 1 and state["analysis_draft"] == seen[0].model_dump(mode="json")
        assert state["error"] == (
            "AGENT_ATTACHMENT_OUT_OF_SCOPE"
            if mode == "foreign"
            else "AGENT_ATTACHMENT_CHUNK_OUT_OF_SCOPE"
        )


@pytest.mark.anyio
async def test_row_binding_cannot_submit_a_manifest_chunk_that_was_not_read(tmp_path):
    from app.domain.agent_run.attachment_read import select_attachment_read
    from app.tests.test_bounded_attachment_read import source

    original = source()
    later = select_attachment_read(original, query="实际验收")["read_chunks"][0]["chunk_id"]
    assert later not in [c["chunk_id"] for c in select_attachment_read(original)["read_chunks"]]
    proposal = {
        "claims": [
            {
                "source_refs": ["attachment"],
                "row_source_chunk_ids": [[later]],
                "statement_kind": "fact",
                "source_type_column": 1,
                "record_set": {
                    "title": "验收",
                    "columns": ["结论", "来源"],
                    "rows": [["已完成", "原文明确"]],
                },
            }
        ]
    }
    state, _, _, _ = await run_agent(
        tmp_path,
        [
            ("read_attachment", {"attachment_ref": "attachment"}),
            ("submit_attachment_analysis", {"draft": proposal}),
        ],
        read_manifest=lambda _: original,
    )
    assert state["error"] == "AGENT_ATTACHMENT_CHUNK_OUT_OF_SCOPE"
    assert not state.get("analysis_draft")


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["corrected", "second_typo", "unseen"])
async def test_initial_submit_can_correct_a_chunk_prefix_once_within_the_read_scope(tmp_path, mode):
    from app.domain.agent_run.attachment_read import select_attachment_read

    original = material("attachment", "当前有三件样品。")
    read_id = select_attachment_read(original)["read_chunks"][0]["chunk_id"]
    tail = read_id.partition(":chunk:")[2]
    typo = f"wrong-prefix:chunk:{tail}"
    received = []

    def submit(identifier):
        return (
            "submit_attachment_analysis",
            {
                "draft": {
                    "claims": [
                        {
                            "source_refs": ["attachment"],
                            "source_chunk_ids": [identifier],
                            "document": {"slot": "finding", "body": "当前有三件样品。"},
                        }
                    ]
                }
            },
        )

    async def delegate(req, **kwargs):
        received.append(kwargs["attachment_analysis_draft"])
        yield AnswerDeltaEvent(content="当前有三件样品。")
        yield DoneEvent(request_id="test-request", latency_ms=1)

    turns = [
        ("read_attachment", {"attachment_ref": "attachment"}),
        submit(typo if mode != "unseen" else read_id + "0"),
    ]
    if mode != "unseen":
        turns.append(submit(read_id if mode == "corrected" else f"another-typo:chunk:{tail}"))
    state, inputs, events, _ = await run_agent(
        tmp_path,
        turns,
        delegate=delegate,
        read_manifest=lambda ref: (
            original if ref == "attachment" else pytest.fail("scope expanded")
        ),
    )
    if mode != "unseen":
        feedback = next(
            json.loads(m["content"])
            for m in inputs[2]["messages"]
            if m["role"] == "tool" and "already_read_chunk_id" in m["content"]
        )
        assert feedback["candidate_index"] == 0 and feedback["side_effects"] is False
        assert feedback["corrections"] == [
            {"field": "source_chunk_ids[0]", "already_read_chunk_id": read_id}
        ]
    if mode == "corrected":
        assert received[0].claims[0].source_chunk_ids == (read_id,)
        assert any(event.type == "answer_delta" for event in events)
        assert not any(event.type == "error" for event in events)
    else:
        assert not received and not state.get("analysis_draft")
        assert state["error"] == "AGENT_ATTACHMENT_CHUNK_OUT_OF_SCOPE"


@pytest.mark.anyio
async def test_record_rejection_can_read_same_source_before_revising_row(tmp_path):
    from app.tests.test_bounded_attachment_read import source

    original = source()
    proposal = {
        "claims": [
            {
                "source_refs": ["attachment"],
                "statement_kind": "fact",
                "source_type_column": 1,
                "record_set": {
                    "title": "验收记录",
                    "columns": ["实际数", "来源类型"],
                    "rows": [["100", "原文明确"], ["已登记", "原文明确"]],
                },
            }
        ]
    }
    received = []

    async def delegate(req, **kwargs):
        candidate = kwargs["attachment_analysis_draft"]
        received.append(candidate)
        if len(received) == 1:
            kwargs["attachment_draft_review_consumer"](
                AttachmentDraftReviewV1(
                    request_id=kwargs["request_id_override"],
                    draft_hash=canonical_sha256(candidate),
                    rejected_documents=(),
                    rejected_records=[
                        {
                            "candidate_index": 0,
                            "row_index": 0,
                            "reason_code": "ATTACHMENT_SEMANTIC_NOT_ENTAILED",
                        }
                    ],
                )
            )
        else:
            assert candidate.claims[0].record_set.rows == (
                ("92", "原文明确"),
                ("已登记", "原文明确"),
            )
            assert set(candidate.claims[0].chunks_for_row(0)) > set(
                received[0].claims[0].source_chunk_ids
            )
            assert candidate.claims[0].chunks_for_row(1) == received[0].claims[0].source_chunk_ids
            assert candidate.claims[0].source_refs == received[0].claims[0].source_refs
        kwargs["delivery_view_consumer"](
            NS(
                view_model_id="checked",
                status="partial" if len(received) == 1 else "ready",
                blocks=[],
                citations=(),
            )
        )
        yield AnswerDeltaEvent(content="partial" if len(received) == 1 else "92")
        yield DoneEvent(request_id="test-request", latency_ms=1)

    state, inputs, events, _ = await run_agent(
        tmp_path,
        [
            ("read_attachment", {"attachment_ref": "attachment"}),
            ("submit_attachment_analysis", {"draft": proposal}),
            (
                "read_attachment",
                {
                    "attachment_ref": "attachment",
                    "query": "实际验收",
                    "gap": {
                        "missing": "实际数量",
                        "impact": "规划与实际混淆",
                        "target": "验收记录",
                        "stop_when": "读到验收实际数",
                    },
                },
            ),
            (
                "revise_attachment_analysis",
                {
                    "record_revisions": [
                        {"candidate_index": 0, "row_index": 0, "values": ["92", "原文明确"]}
                    ]
                },
            ),
        ],
        read_manifest=lambda ref: original,
        delegate=delegate,
    )
    assert len(received) == 2
    assert (
        len(
            [
                c
                for c in state["tool_calls"]
                if c["name"] == "read_attachment" and c["outcome"] == "completed"
            ]
        )
        == 2
    )
    assert not any(e.type == "error" for e in events)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "invalid",
    [None, "range", "label", "other_row", "duplicate", "mixed", "missing", "surplus_closer"],
)
async def test_cell_repair_preserves_other_facts_and_still_enters_independent_verification(
    tmp_path, invalid
):
    original = material("attachment", "项目甲在历史快照中已受理，当前进展无法确认。项目乙已完成。")
    rows = [
        ["项目甲", "已受理", "无后续进展", "原文明确"],
        ["项目乙", "已完成", "已完成", "原文明确"],
    ]
    proposal = {
        "claims": [
            {
                "source_refs": ["attachment"],
                "statement_kind": "fact",
                "source_type_column": 3,
                "record_set": {
                    "title": "登记与进展",
                    "columns": ["项目", "历史状态", "当前进展", "来源性质"],
                    "rows": rows,
                },
            }
        ]
    }
    received = []

    async def delegate(req, **kwargs):
        draft = kwargs["attachment_analysis_draft"]
        received.append(draft)
        if len(received) == 1:
            kwargs["attachment_draft_review_consumer"](
                AttachmentDraftReviewV1(
                    request_id=kwargs["request_id_override"],
                    draft_hash=canonical_sha256(draft),
                    rejected_documents=(),
                    rejected_records=[
                        dict(
                            candidate_index=0,
                            row_index=0,
                            reason_code="ATTACHMENT_SEMANTIC_NOT_ENTAILED",
                            unsupported_summary="claim.content.rows[0][2]: 无后续进展缺少依据。",
                        )
                    ],
                )
            )
        else:
            assert draft.claims[0].record_set.rows == (
                ("项目甲", "已受理", "按历史快照无法确认当前进展", "原文明确"),
                tuple(rows[1]),
            )
            assert draft.claims[0].chunks_for_row(0) == received[0].claims[0].chunks_for_row(0)
            assert draft.claims[0].source_refs == received[0].claims[0].source_refs
        kwargs["delivery_view_consumer"](
            NS(
                view_model_id="checked",
                status="partial" if len(received) == 1 else "ready",
                blocks=[],
                citations=(),
            )
        )
        yield AnswerDeltaEvent(content="未完成" if len(received) == 1 else "核验后的正文")
        yield DoneEvent(request_id="test-request", latency_ms=1)

    update = {
        "candidate_index": 0,
        "row_index": 0,
        "cell_updates": [{"column_index": 2, "value": "按历史快照无法确认当前进展"}],
    }
    invalid_edits = {
        "range": {**update, "cell_updates": [{"column_index": 5, "value": "不存在的列"}]},
        "label": {**update, "cell_updates": [{"column_index": 3, "value": "补充建议"}]},
        "other_row": {**update, "row_index": 1},
        "duplicate": {**update, "cell_updates": update["cell_updates"] * 2},
        "mixed": {**update, "values": rows[0]},
        "missing": {"candidate_index": 0, "row_index": 0},
    }
    turns = [
        ("read_attachment", {"attachment_ref": "attachment"}),
        ("submit_attachment_analysis", {"draft": proposal}),
    ]
    if invalid == "surplus_closer":
        from app.domain.model_access.tool_turn import ToolArgumentSyntaxDiagnosticV1
        from app.infrastructure.llm.model_access_generator import InvalidToolArgumentsError

        turns.append(
            (
                "revise_attachment_analysis",
                InvalidToolArgumentsError(
                    ToolArgumentSyntaxDiagnosticV1(
                        name="revise_attachment_analysis",
                        id="recovered-call",
                        error="Extra data",
                        arguments=json.dumps({"record_revisions": [update]}, ensure_ascii=False)
                        + "}",
                    )
                ),
            )
        )
    elif invalid:
        turns.append(("revise_attachment_analysis", {"record_revisions": [invalid_edits[invalid]]}))
    if invalid != "surplus_closer":
        turns.append(("revise_attachment_analysis", {"record_revisions": [update]}))
    state, inputs, events, _ = await run_agent(
        tmp_path, turns, read_manifest=lambda ref: original, delegate=delegate
    )
    assert len(received) == 2
    if invalid == "surplus_closer":
        assert len(inputs) == 3
        assert (
            state["model_measurements"][-1]["tool_argument_normalization"]["reason_code"]
            == "REDUNDANT_JSON_OBJECT_CLOSER"
        )
    elif invalid:
        feedback = json.loads(
            [m for m in inputs[3]["messages"] if m["role"] == "tool"][-1]["content"]
        )
        assert feedback["status"] == "invalid_parameters" and feedback["side_effects"] is False
    assert [e.content for e in events if e.type == "answer_delta"] == ["核验后的正文"]
    assert not any(e.type == "error" for e in events)


@pytest.mark.anyio
@pytest.mark.parametrize("all_rejected", [True, False])
async def test_shared_table_title_reenters_verification_with_all_rows(tmp_path, all_rejected):
    rows = [["一期", "原文明确"], ["二期", "原文明确"]]
    proposal = {
        "claims": [
            {
                "source_refs": ["attachment"],
                "statement_kind": "fact",
                "source_type_column": 1,
                "record_set": {"title": "两个产业基地", "columns": ["工厂", "来源"], "rows": rows},
            }
        ]
    }
    targets = range(2) if all_rejected else range(1)
    seen = []

    async def delegate(req, **kwargs):
        draft = kwargs["attachment_analysis_draft"]
        seen.append(draft.claims[0].record_set.title)
        if len(seen) == 1:
            kwargs["attachment_draft_review_consumer"](
                AttachmentDraftReviewV1(
                    request_id=kwargs["request_id_override"],
                    draft_hash=canonical_sha256(draft),
                    rejected_documents=(),
                    rejected_records=[
                        dict(
                            candidate_index=0,
                            row_index=i,
                            reason_code="ATTACHMENT_SEMANTIC_NOT_ENTAILED",
                        )
                        for i in targets
                    ],
                )
            )
        kwargs["delivery_view_consumer"](
            NS(view_model_id="test", status="partial", blocks=[], citations=())
        )
        yield DoneEvent(request_id="test-request", latency_ms=1)

    def edit(i, **extra):
        return (
            "revise_attachment_analysis",
            {
                "record_revisions": [
                    dict(
                        candidate_index=0,
                        row_index=i,
                        values=[rows[i][0] + "工厂", rows[i][1]],
                        **extra,
                    )
                ]
            },
        )

    state, inputs, _, _ = await run_agent(
        tmp_path,
        [
            ("read_attachment", {"attachment_ref": "attachment"}),
            ("submit_attachment_analysis", {"draft": proposal}),
            edit(0, table_title="工厂与装置"),
            edit(1 if all_rejected else 0),
        ],
        read_manifest=lambda ref: material(ref, "一期和二期工厂。"),
        delegate=delegate,
    )
    assert seen == ["两个产业基地", "工厂与装置"]
    assert state["analysis_draft"]["claims"][0]["record_set"]["rows"] == [
        [row[0] + "工厂" if i in targets else row[0], row[1]] for i, row in enumerate(rows)
    ]


@pytest.mark.anyio
@pytest.mark.parametrize("split_batch", [False, True])
async def test_repair_verifies_only_after_all_coordinates_are_submitted(tmp_path, split_batch):
    from app.tests.test_bounded_attachment_read import source

    initial = {
        "claims": [
            {"source_refs": ["attachment"], "document": {"slot": slot, "body": "待核实"}}
            for slot in ("conclusion", "finding")
        ]
    }
    received = []

    async def delegate(req, **kwargs):
        candidate = kwargs["attachment_analysis_draft"]
        received.append(candidate)
        if len(received) == 1:
            kwargs["attachment_draft_review_consumer"](
                AttachmentDraftReviewV1(
                    request_id=kwargs["request_id_override"],
                    draft_hash=canonical_sha256(candidate),
                    rejected_documents=[
                        {
                            "candidate_index": i,
                            "slot": c.document.slot,
                            "reason_code": "ATTACHMENT_SEMANTIC_NOT_ENTAILED",
                        }
                        for i, c in enumerate(candidate.claims)
                    ],
                )
            )
        kwargs["delivery_view_consumer"](
            NS(
                view_model_id="checked",
                status="partial" if len(received) == 1 else "ready",
                blocks=[],
                citations=(),
            )
        )
        yield AnswerDeltaEvent(content="initial" if len(received) == 1 else "verified")
        yield DoneEvent(request_id="test-request", latency_ms=1)

    turns = [
        ("read_attachment", {"attachment_ref": "attachment"}),
        ("submit_attachment_analysis", {"draft": initial}),
    ]
    edits = [
        {"candidate_index": i, "document": {"slot": slot, "body": f"修订{i}"}}
        for i, slot in enumerate(("conclusion", "finding"))
    ]
    for batch in [edits[:1], edits[1:]] if split_batch else [edits]:
        turns.append(("revise_attachment_analysis", {"revisions": batch}))
    state, inputs, events, _ = await run_agent(
        tmp_path, turns, read_manifest=lambda ref: source(), delegate=delegate
    )
    first_repair = next(
        m["content"]
        for m in inputs[2]["messages"]
        if m.get("content", "").startswith("The current repair targets")
    )
    assert "[(0, 'conclusion'), (1, 'finding')]" in first_repair
    assert (
        any(
            "revision_pending" in m.get("content", "")
            for m in inputs[-1]["messages"]
            if m["role"] == "tool"
        )
        == split_batch
    )
    assert len(received) == 2 and [c.document.body for c in received[1].claims] == [
        "修订0",
        "修订1",
    ]
    assert [e.content for e in events if e.type == "answer_delta"] == ["verified"]
    assert state["draft_revision_stage"] is None
