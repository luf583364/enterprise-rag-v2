from types import SimpleNamespace as NS

import pytest

from app.application.delivery.bounded_agent_delivery import verified_table_export
from app.domain.agent_run.attachment_analysis_draft import AttachmentAnalysisDraftV1
from app.tests.test_bounded_chat_agent import run_agent
from app.schemas.events import AnswerDeltaEvent, DoneEvent


@pytest.mark.anyio
@pytest.mark.parametrize(
    "revision",
    [
        "supported",
        "extra_index",
        "wrong_slot",
        "declined",
        "malformed",
        "unchanged",
        "cycle",
        "budget",
        "denied",
    ],
)
async def test_rejected_document_returns_to_same_graph_with_original_budget(tmp_path, revision):
    from app.domain.agent_run.attachment_analysis_draft import AttachmentDraftReviewV1
    from app.domain.query_routing.hashing import canonical_sha256

    proposal = AttachmentAnalysisDraftV1.model_validate(
        {
            "claims": [
                {
                    "source_refs": ["attachment"],
                    "document": {"slot": "conclusion", "body": "材料建议坚持书写。"},
                },
                {
                    "source_refs": ["attachment"],
                    "document": {"slot": "overview", "title": "概览", "body": "全文没有任何方法。"},
                },
                {
                    "source_refs": ["attachment"],
                    "document": {"slot": "finding", "title": "方法", "body": "坚持书写。"},
                },
            ]
        }
    )
    received = []

    async def legacy(request, **kwargs):
        candidate = kwargs["attachment_analysis_draft"]
        received.append(candidate)
        first = len(received) == 1
        if first or revision == "cycle":
            kwargs["attachment_draft_review_consumer"](
                AttachmentDraftReviewV1(
                    request_id=kwargs["request_id_override"],
                    draft_hash=canonical_sha256(candidate),
                    rejected_documents=[
                        {
                            "candidate_index": 1,
                            "slot": "overview",
                            "reason_code": "ATTACHMENT_SEMANTIC_NOT_ENTAILED",
                            "unsupported_summary": "原文明确提出书写练习，不支持“全文没有任何方法”。",
                        }
                    ],
                )
            )
            if first:
                yield NS(type="verified_section", marker="already-verified-fact")
        else:
            assert request.verified_section_stream_version is None
            assert (
                candidate.claims[0] == proposal.claims[0]
                and candidate.claims[2] == proposal.claims[2]
            )
            assert candidate.claims[1].source_refs == proposal.claims[1].source_refs
        kwargs["delivery_view_consumer"](
            View(view_model_id="final", status="partial" if first else "ready", blocks=[])
        )
        yield AnswerDeltaEvent(content="首次部分结果" if first else "修订后结果")
        yield DoneEvent(request_id="test-request", latency_ms=1)

    correction = {
        "candidate_index": 1,
        "document": {
            "slot": "overview" if revision != "wrong_slot" else "finding",
            "title": "概览",
            "body": "材料讨论书写练习。",
        },
    }
    turns = [
        ("read_attachment", {"attachment_ref": "attachment"}),
        ("submit_attachment_analysis", {"draft": proposal.model_dump(mode="json")}),
    ]
    if revision == "extra_index":
        turns.extend(
            [
                (
                    "revise_attachment_analysis",
                    {"revisions": [correction, {**correction, "candidate_index": 2}]},
                ),
                ("revise_attachment_analysis", {"revisions": [correction]}),
            ]
        )
    elif revision == "malformed":
        from app.tests.test_bounded_chat_agent import syntax_failure

        turns.append(("revise_attachment_analysis", syntax_failure("revise_attachment_analysis")))
    elif revision in {"budget", "denied"}:
        from app.domain.network_policy.errors import EgressPolicyDenied

        turns.append(
            (
                None,
                EgressPolicyDenied(
                    "egress_budget_exceeded" if revision == "budget" else "egress_source_denied"
                ),
            )
        )
    elif revision in {"unchanged", "cycle"}:
        if revision == "cycle":
            turns.append(("revise_attachment_analysis", {"revisions": [correction]}))
        turns.append(
            (
                "revise_attachment_analysis",
                {
                    "revisions": [
                        {
                            **correction,
                            "document": proposal.claims[1].document.model_dump(mode="json"),
                        }
                    ]
                },
            )
        )
    else:
        turns.append(
            (None, {})
            if revision == "declined"
            else ("revise_attachment_analysis", {"revisions": [correction]})
        )
    if revision in {"wrong_slot", "malformed"}:
        turns.append(
            (None, {})
        )  # Explicitly decline after the rejected repair; no call-count stop.
    source = NS(
        source_id="attachment",
        text="坚持书写。",
        content_sha256="a" * 64,
        text_sha256="b" * 64,
        source_version="1",
    )
    state, inputs, events, _ = await run_agent(
        tmp_path, turns, read=lambda: [source], delegate=legacy
    )
    accepted = revision in {"supported", "extra_index"}
    expected_calls = 4 if revision in {"wrong_slot", "malformed", "extra_index", "cycle"} else 3
    assert state["model_calls"] == len(inputs) == expected_calls
    assert any(
        "revision_required" in message.get("content", "")
        for message in inputs[2]["messages"]
        if message["role"] == "tool"
    )
    assert any(
        "原文明确提出书写练习" in message.get("content", "")
        for message in inputs[2]["messages"]
        if message["role"] == "tool"
    )
    if revision == "extra_index":
        assert any(
            '"unexpected_indices": [2]' in message.get("content", "")
            for message in inputs[-1]["messages"]
            if message["role"] == "tool"
        )
    assert len(received) == (2 if accepted or revision == "cycle" else 1)
    assert sum(event.type == "verified_section" for event in events) == 1
    assert [event.content for event in events if event.type == "answer_delta"] == (
        []
        if revision == "denied"
        else ["修订后结果"]
        if accepted or revision == "cycle"
        else ["首次部分结果"]
    )
    assert sum(event.type == "done" for event in events) == 1
    assert any(event.type == "error" for event in events) == (revision == "denied")
    assert state["execution_progress"]["status"] == (
        "completed" if accepted else "failed" if revision == "denied" else "limited"
    )
    if revision in {"unchanged", "cycle", "budget"}:
        assert any(
            event.type == "warning"
            and event.code
            == (
                "AGENT_DRAFT_REVISION_BUDGET_EXHAUSTED"
                if revision == "budget"
                else "AGENT_NO_PROGRESS"
            )
            for event in events
        )


@pytest.mark.anyio
async def test_draft_review_identity_mismatch_is_not_repairable(tmp_path):
    from app.domain.agent_run.attachment_analysis_draft import AttachmentDraftReviewV1

    proposal = {
        "claims": [
            {
                "source_refs": ["attachment"],
                "document": {"slot": "conclusion", "body": "坚持书写。"},
            }
        ]
    }

    async def legacy(request, **kwargs):
        kwargs["attachment_draft_review_consumer"](
            AttachmentDraftReviewV1(
                request_id="other-request",
                draft_hash="a" * 64,
                rejected_documents=[
                    {
                        "candidate_index": 0,
                        "slot": "conclusion",
                        "reason_code": "ATTACHMENT_SEMANTIC_NOT_ENTAILED",
                    }
                ],
            )
        )
        yield DoneEvent(request_id="test-request", latency_ms=1)

    source = NS(
        source_id="attachment",
        text="坚持书写。",
        content_sha256="a" * 64,
        text_sha256="b" * 64,
        source_version="1",
    )
    state, inputs, events, _ = await run_agent(
        tmp_path,
        [
            ("read_attachment", {"attachment_ref": "attachment"}),
            ("submit_attachment_analysis", {"draft": proposal}),
        ],
        read=lambda: [source],
        delegate=legacy,
    )
    assert len(inputs) == 2 and state["error"] == "AGENT_DRAFT_REVIEW_BINDING_CHANGED"
    assert any(event.type == "error" for event in events)


@pytest.mark.anyio
@pytest.mark.parametrize("unread", [False, True, "targeted"])
async def test_revision_can_rebind_only_already_read_source_chunks(tmp_path, unread):
    from app.tests.test_bounded_attachment_read import source
    from app.domain.agent_run.attachment_read import AttachmentReadSource, select_attachment_read
    from app.domain.agent_run.attachment_analysis_draft import AttachmentDraftReviewV1
    from app.domain.query_routing.hashing import canonical_sha256

    original = source()
    manifest = original.manifest.model_copy(
        update={
            "segments": (
                original.manifest.segments[0].model_copy(update={"text": "书写练习"}),
                original.manifest.segments[1].model_copy(update={"text": "坚持给过去的自己写信。"}),
            )
        }
    )
    material = AttachmentReadSource(manifest, "version-1", "a" * 64)
    ids = [chunk["chunk_id"] for chunk in select_attachment_read(material)["read_chunks"]]
    assert len(ids) == 2
    proposal = {
        "claims": [
            {
                "source_refs": ["attachment"],
                "source_chunk_ids": [ids[0]],
                "document": {"slot": "conclusion", "body": "材料建议给过去的自己写信。"},
            }
        ]
    }
    received = []

    async def legacy(request, **kwargs):
        candidate = kwargs["attachment_analysis_draft"]
        received.append(candidate)
        if len(received) == 1:
            kwargs["attachment_draft_review_consumer"](
                AttachmentDraftReviewV1(
                    request_id="test-request",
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
            View(
                view_model_id="checked",
                status="partial" if len(received) == 1 else "ready",
                blocks=[],
            )
        )
        yield AnswerDeltaEvent(content="已核对正文")
        yield DoneEvent(request_id="test-request", latency_ms=1)

    first_read = {
        "attachment_ref": "attachment",
        **({"chunk_ids": [ids[0]]} if unread == "targeted" else {}),
    }
    gap = {
        "missing": "实际练习方式",
        "impact": "标题不足以确认具体写法",
        "target": "正文",
        "stop_when": "找到练习方式",
    }
    extra = (
        [
            ("read_attachment", {"attachment_ref": ref, "chunk_ids": [ids[1]], "gap": gap})
            for ref in ("other-source", "attachment")
        ]
        if unread == "targeted"
        else []
    )
    state, inputs, events, _ = await run_agent(
        tmp_path,
        [
            ("read_attachment", first_read),
            ("submit_attachment_analysis", {"draft": proposal}),
            *extra,
            (
                "revise_attachment_analysis",
                {
                    "revisions": [
                        {
                            "candidate_index": 0,
                            "document": {
                                "slot": "conclusion",
                                "body": "材料建议给过去的自己写信。",
                            },
                            "source_chunk_ids": ["not-read"] if unread is True else [ids[1]],
                        }
                    ]
                },
            ),
        ],
        read_manifest=lambda ref: (
            material if ref == "attachment" else pytest.fail("scope expanded")
        ),
        delegate=legacy,
    )
    assert len(inputs) == 3 + len(extra)
    if unread is True:
        assert len(received) == 1 and state["error"] == "AGENT_ATTACHMENT_CHUNK_OUT_OF_SCOPE"
        assert any(event.type == "error" for event in events)
    else:
        assert len(received) == 2 and received[1].claims[0].source_chunk_ids == (ids[1],)
        assert received[1].claims[0].source_refs == received[0].claims[0].source_refs
        assert not any(event.type == "error" for event in events)


def draft():
    return AttachmentAnalysisDraftV1.model_validate(
        {
            "claims": [
                {
                    "source_refs": ["attachment"],
                    "statement_kind": "fact",
                    "source_type_column": 1,
                    "record_set": {
                        "title": "行动",
                        "columns": ["方法", "来源类型"],
                        "rows": [["坚持书写", "原文明确"]],
                    },
                }
            ]
        }
    )


class View(NS):
    def __init__(self, **kwargs):
        kwargs.setdefault("citations", ())
        super().__init__(**kwargs)

    def model_dump(self, **kwargs):
        return {"view_model_id": self.view_model_id}


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("needs_second_revision", "interrupt", "decline"),
    [
        (False, False, False),
        (True, False, False),
        (True, True, False),
        (True, False, True),
    ],
)
async def test_real_analysis_protocol_recovery_semantic_revision_delivery_and_excel(
    tmp_path, needs_second_revision, interrupt, decline
):
    """Real graph/Evidence/Analysis/Delivery/export; only model decisions are scripted."""
    import hashlib
    import json
    from datetime import timedelta
    from openpyxl import load_workbook
    from app.application.delivery.answer_view_projector_v1 import attachment_compatibility_text
    from app.application.analysis.attachment_draft_review import attachment_draft_review
    from app.application.analysis.attachment_draft_strategy import AttachmentDraftStrategy
    from app.application.analysis.attachment_full_text_analysis import (
        AttachmentFullTextAnalysisCoordinator,
    )
    from app.application.delivery.attachment_full_text_delivery import (
        AttachmentFullTextDeliveryCoordinator,
    )
    from app.application.analysis.attachment_semantic_entailment_verifier import (
        BatchAttachmentSemanticEntailmentVerifier,
    )
    from app.application.analysis.attachment_verification_alignment import minimum_response
    from app.application.orchestration.bounded_chat_agent import BoundedChatAgent
    from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
    from app.tests._evidence_ingress_fixtures import NOW
    from app.tests.test_attachment_execution_evidence_contract import _payload
    from app.tests.test_attachment_full_text_analysis import _request
    from app.tests.test_bounded_chat_agent import Adapter, request, setup

    original = "Inspect before restart;Record the result after restart."
    source_ref = "att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    good, bad, corrected = (
        "Inspect before restart",
        "Restart without inspection",
        "Record the result after restart",
    )
    paraphrase = "Inspection can be skipped before restart"
    payload = _payload()
    excerpt = payload.excerpts[0].model_copy(
        update={
            "text": original,
            "char_end": len(original),
            "content_hash": hashlib.sha256(original.encode()).hexdigest(),
        }
    )
    handoff = _request(payload=payload.model_copy(update={"excerpts": (excerpt,)}))
    proposal = AttachmentAnalysisDraftV1.model_validate(
        {
            "claims": [
                {
                    "source_refs": [source_ref],
                    "statement_kind": "fact",
                    "source_type_column": 1,
                    "record_set": {
                        "title": "Inspection",
                        "columns": ["Action", "Source"],
                        "rows": [[good, "原文明确"], [bad, "原文明确"]],
                    },
                }
            ]
        }
    )

    class Completion:
        def __init__(self):
            self.calls = []
            self.broken_once = False

        def verification_limits(self):
            return 24_000, 4_096, 60_000

        def verification_uses_shared_reasoning(self):
            return False

        def complete(self, request):
            data = json.loads(
                request.prompt.split("VERIFICATION_DATA_START\n")[1].split(
                    "\nVERIFICATION_DATA_END"
                )[0]
            )
            self.calls.append((request, data))
            if data.get("task") == "request_coverage":
                from app.tests.test_attachment_full_text_analysis import _covered_response

                return _covered_response(data)
            candidates = data.get("candidates", [{"id": "single", "claim": data.get("claim")}])
            texts = {
                candidate["id"]: candidate["claim"]["content"]["rows"][0][0]
                for candidate in candidates
            }
            if bad in texts.values() and not self.broken_once:
                self.broken_once = True
                return '{"units":'  # Technical failure, never a semantic verdict.
            decisions = json.loads(minimum_response(data["review_units"], "fact"))["units"]
            for unit, decision in zip(data["review_units"], decisions, strict=True):
                text = texts[unit.get("candidate_id", "single")]
                rejected = text in {bad, paraphrase} and unit["path"].endswith("rows[0][0]")
                for assessment in (decision, *decision["parts"], *decision["relations"]):
                    assessment["evidence"] = ["Q2" if text == corrected else "Q1"]
                if rejected:
                    decision.update(
                        verdict="unsupported",
                        reason="contradiction",
                        gap="The source requires inspection before restart.",
                    )
                    del decision["parts"], decision["relations"]
            return json.dumps({"units": decisions})

    completion = Completion()
    coordinator = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(
            semantic_verifier=BatchAttachmentSemanticEntailmentVerifier(
                completion,
                repair_protocol=True,
                max_input_tokens=None,
                max_output_tokens=None,
                max_duration_ms=None,
            )
        )
    )
    analyses, views, drafts, reviews = [], [], [], []

    interrupted = False

    async def delegate(chat_request, **kwargs):
        nonlocal interrupted
        candidate = kwargs["attachment_analysis_draft"]
        if interrupt and not interrupted and len(drafts) == 2:
            assert candidate.claims[0].record_set.rows[1][0] == corrected
            interrupted = True
            raise RuntimeError("simulated interruption after second revision submission")
        drafts.append(candidate)
        result = coordinator.analyze(
            handoff,
            produced_at=NOW + timedelta(seconds=3),
            strategy=AttachmentDraftStrategy(candidate),
        )
        analyses.append(result)
        assert result.artifact is not None
        review = attachment_draft_review(candidate, result.artifact, handoff.evidence)
        if review is not None:
            reviews.append(review)
            kwargs["attachment_draft_review_consumer"](review)
        delivered = AttachmentFullTextDeliveryCoordinator().deliver(
            handoff.evidence,
            result.artifact,
            locale="zh-CN",
            timezone="Asia/Shanghai",
            observed_at=NOW + timedelta(seconds=4),
        )
        assert delivered.answer_view is not None
        views.append(delivered.answer_view)
        kwargs["delivery_view_consumer"](delivered.answer_view)
        yield AnswerDeltaEvent(content=attachment_compatibility_text(delivered.answer_view))
        yield DoneEvent(request_id="req-1", latency_ms=1)

    chat = request(attachment_refs=[source_ref])
    store, run_id = setup(tmp_path, chat)
    adapter = Adapter(
        [
            ("read_attachment", {"attachment_ref": source_ref}),
            (
                "submit_attachment_analysis",
                {"draft": proposal.model_dump(mode="json"), "sheet_name": "Checklist"},
            ),
            *(
                [
                    (
                        "revise_attachment_analysis",
                        {
                            "record_revisions": [
                                {
                                    "candidate_index": 0,
                                    "row_index": 1,
                                    "values": [paraphrase, "原文明确"],
                                },
                            ]
                        },
                    )
                ]
                if needs_second_revision
                else []
            ),
            (None, {})
            if decline
            else (
                "revise_attachment_analysis",
                {
                    "record_revisions": [
                        {"candidate_index": 0, "row_index": 1, "values": [corrected, "原文明确"]},
                    ]
                },
            ),
        ]
    )
    source = NS(
        source_id=source_ref,
        text=original,
        content_sha256="b" * 64,
        text_sha256=excerpt.content_hash,
        source_version="1",
    )

    def stream(model):
        agent = BoundedChatAgent(
            store=store,
            run_id=run_id,
            guard=lambda: [],
            query=None,
            read_sources=lambda: [source],
            bind_sources=lambda value: None,
        )
        return agent.stream(
            chat,
            runtime=NS(resolve=lambda *args: model),
            sources=None,
            legacy=delegate,
            request_id_override="req-1",
        )

    events = [event async for event in stream(adapter)]
    if interrupt:
        assert interrupted and any(event.type == "error" for event in events)
        assert not store.read(run_id)["files"] and not list(store.path(run_id).glob("*.xlsx"))
        store.update(run_id, resume=True, status="recovering", error=None)
        resumed = Adapter([])
        events = [event async for event in stream(resumed)]
        assert not resumed.inputs
    state = store.read(run_id)
    # API owns the outer run terminal write; this fixture executes the real graph
    # through its completed progress, final answer and file events.
    assert state["execution_progress"]["status"] == ("limited" if decline else "completed")
    assert state["error"] is None
    assert state["model_calls"] == len(adapter.inputs) == 3 + needs_second_revision
    assert len(analyses) == len(views) == len(drafts) == 2 + needs_second_revision - decline
    assert (
        len(reviews) == 1 + needs_second_revision and reviews[0].rejected_records[0].row_index == 1
    )
    assert reviews[0].missing_requirements
    assert drafts[1].claims[0].record_set.rows[0] == proposal.claims[0].record_set.rows[0]
    assert drafts[1].claims[0].source_refs == proposal.claims[0].source_refs
    assert (
        analyses[0].artifact.snapshot_result.snapshot.rejected_claims[0].reason_code
        == "ATTACHMENT_SEMANTIC_NOT_ENTAILED"
    )
    assert bool(analyses[-1].artifact.snapshot_result.snapshot.rejected_claims) is decline
    coverage_calls = [
        (req, data) for req, data in completion.calls if data.get("task") == "request_coverage"
    ]
    semantic_calls = [
        (req, data) for req, data in completion.calls if data.get("task") != "request_coverage"
    ]
    repair_calls = [
        (req, data) for req, data in semantic_calls if req.operation == "verification_repair"
    ]
    assert len(coverage_calls) == 2 + needs_second_revision - decline
    assert len(semantic_calls) == 3 + needs_second_revision - decline and len(repair_calls) == 1
    assert all(
        req.operation == "verification_reduce" and data["request_units"]
        for req, data in coverage_calls
    )
    assert [
        [candidate["content"]["rows"][0][0] for candidate in data["candidates"]]
        for _, data in coverage_calls
    ] == [
        [good, bad],
        *([[good, paraphrase]] if needs_second_revision else []),
        *([] if decline else [[good, corrected]]),
    ]
    initial = semantic_calls[0]
    assert len(initial[1]["candidates"]) == 2
    assert initial[0].operation == "verification_reduce"
    assert repair_calls[0][1] == initial[1]  # Same candidate, evidence and unit identities.
    assert repair_calls[0][0].timeout_ms <= initial[0].timeout_ms
    if interrupt:
        # A fresh attempt revalidates the candidate; the previous attempt's
        # in-memory positive receipts do not become durable authorization.
        assert [
            c["claim"]["content"]["rows"][0][0] for c in semantic_calls[-1][1]["candidates"]
        ] == [good, corrected]
    else:
        assert semantic_calls[-1][1]["claim"]["content"]["rows"] == [
            [paraphrase if decline else corrected, "原文明确"]
        ]
    feedback = "\n".join(message.get("content") or "" for message in adapter.inputs[2]["messages"])
    assert "The source requires inspection before restart." in feedback
    assert '{"units":' not in feedback  # Broken private response does not enter agent history.
    review = next(
        json.loads(message["content"])
        for message in reversed(adapter.inputs[2]["messages"])
        if message["role"] == "tool" and "revision_required" in message["content"]
    )
    assert review["requirements"][0]["candidate_completion"] == "answered"
    assert review["requirements"][0]["verified_completion"] == "partial"
    assert review["requirements"][0]["verified_claim_ids"] and review["prepared_claim_ids"]
    assert review["streamed_claim_ids"] == []
    assert sum(call["name"] == "read_attachment" for call in state["tool_calls"]) == 1
    answer = "\n".join(event.content for event in events if event.type == "answer_delta")
    assert good in answer and (corrected in answer) is not decline
    assert bad not in answer and paraphrase not in answer
    assert len(state["files"]) == 1 and sum(event.type == "done" for event in events) == 1
    assert len(list(store.path(run_id).glob("*.xlsx"))) == 1
    assert not any(event.type == "error" for event in events)
    with_file = store.path(run_id) / state["files"][0]["filename"]
    book = load_workbook(with_file)
    try:
        expected_rows = [("Action", "Source"), (good, "原文明确")]
        if decline:
            assert views[-1].status == "partial"
            assert "部分结果" in book["交付说明"]["A2"].value and "部分结果" in answer
        else:
            expected_rows.append((corrected, "原文明确"))
        assert list(book["Checklist"].values) == expected_rows
    finally:
        book.close()
    assert hashlib.sha256(with_file.read_bytes()).hexdigest() == state["files"][0]["sha256"]


def view(rows=None):
    rows = [["坚持书写", "原文明确"]] if rows is None else rows
    return View(
        view_model_id="verified-view",
        blocks=[
            NS(
                kind="data_table",
                data_view_id="verified-records",
                row_count=len(rows),
                columns=[NS(column_id="c0", label="方法"), NS(column_id="c1", label="来源类型")],
                rows=[
                    NS(
                        cells=[
                            NS(column_id=f"c{i}", value=v, status="supported")
                            for i, v in enumerate(row)
                        ]
                    )
                    for row in rows
                ],
            )
        ],
    )


@pytest.mark.anyio
@pytest.mark.parametrize("missing", ["advice", "current_status_and_confirmation"])
async def test_explicitly_requested_content_cannot_be_silently_omitted_from_draft(
    tmp_path, missing
):
    import json
    from app.domain.agent_run.attachment_analysis_draft import AttachmentDraftReviewV1
    from app.domain.query_routing.hashing import canonical_sha256
    from app.tests.test_bounded_chat_agent import request

    documents = [
        {"slot": "conclusion", "body": "记录列出检查步骤。"},
        {"slot": "overview", "body": "交接检查。"},
        {"slot": "finding", "title": "检查", "body": "记录要求检查阀门。"},
    ]
    recommendation = {"slot": "recommendation", "body": "建议安排复核。", "audience": "读者"}
    if missing == "advice":
        message = "请分析交接记录，列出关键发现和可执行建议。"
        gaps = [
            {
                "requirement_id": "R2",
                "requirement": "可执行建议",
                "reason": "尚未提供实际可执行的建议。",
            }
        ]
        additions = [recommendation]
    else:
        message = "请分析交接记录，列出当前执行状态、缺失或待确认事项和可执行建议。"
        documents.append(recommendation)
        gaps = [
            {
                "requirement_id": "R2",
                "requirement": "当前执行状态",
                "reason": "仅提到检查要求，没有说明当前状态。",
            },
            {
                "requirement_id": "R3",
                "requirement": "缺失或待确认事项",
                "reason": "没有指出缺失字段或需确认的信息。",
            },
        ]
        additions = [
            {
                "slot": "finding",
                "title": "当前执行状态",
                "body": "未记录检查结果，无法确认检查是否已执行。",
            },
            {"slot": "finding", "title": "待确认事项", "body": "需确认实际执行时间和检查结果。"},
        ]
    chat = request(attachment_refs=["attachment"]).model_copy(update={"message": message})
    claims = [{"source_refs": ["attachment"], "document": doc} for doc in documents]
    added_claims = [{"source_refs": ["attachment"], "document": doc} for doc in additions]
    submitted = []

    async def legacy(*args, **kwargs):
        candidate = kwargs["attachment_analysis_draft"]
        submitted.append(candidate)
        first = len(submitted) == 1
        if first:
            kwargs["attachment_draft_review_consumer"](
                AttachmentDraftReviewV1(
                    request_id=kwargs["request_id_override"],
                    draft_hash=canonical_sha256(candidate),
                    rejected_documents=[],
                    missing_requirements=gaps,
                    allowed_source_refs=["attachment"],
                )
            )
        else:
            assert candidate.claims[: len(claims)] == submitted[0].claims
        kwargs["delivery_view_consumer"](
            View(view_model_id="coverage", status="partial" if first else "ready", blocks=[])
        )
        yield AnswerDeltaEvent(
            content="缺项草稿" if first else "\n".join(doc["body"] for doc in additions)
        )
        yield DoneEvent(request_id="test-request", latency_ms=1)

    state, inputs, events, _ = await run_agent(
        tmp_path,
        [
            ("read_attachment", {"attachment_ref": "attachment"}),
            ("submit_attachment_analysis", {"draft": {"claims": claims}}),
            ("revise_attachment_analysis", {"additions": added_claims}),
        ],
        chat_request=chat,
        delegate=legacy,
        read=lambda: [
            NS(
                source_id="attachment",
                text="记录要求检查阀门。未记录检查结果和实际执行时间。",
                content_sha256="a" * 64,
                text_sha256="b" * 64,
                source_version="1",
            )
        ],
    )
    feedback = json.loads([m for m in inputs[-1]["messages"] if m["role"] == "tool"][-1]["content"])
    assert feedback["status"] == "revision_required" and not feedback["rejected_documents"]
    assert feedback["allowed_source_refs"] == ["attachment"]
    assert [
        (gap["requirement_id"], gap["requirement"], gap["reason"])
        for gap in feedback["missing_requirements"]
    ] == [(gap["requirement_id"], gap["requirement"], gap["reason"]) for gap in gaps]
    assert state["model_calls"] == len(inputs) == 3 and len(submitted) == 2
    assert [claim.document.body for claim in submitted[-1].claims[len(claims) :]] == [
        doc["body"] for doc in additions
    ]
    assert [event.content for event in events if event.type == "answer_delta"] == [
        "\n".join(doc["body"] for doc in additions)
    ]
    assert state["execution_progress"]["status"] == "completed" and not any(
        event.type == "error" for event in events
    )


@pytest.mark.anyio
async def test_workbook_with_missing_requested_source_class_returns_to_graph_before_writing(
    tmp_path,
):
    import json
    from openpyxl import load_workbook
    from app.tests.test_bounded_chat_agent import request, run_agent

    previous = "检测警报后按原文登记。另建议每周向班组反馈。"
    chat = request(attachment_refs=["attachment"]).model_copy(
        update={
            "message": "把上面的内容转成工作簿，来源类型分别标注“原文明确”和“补充建议”。",
            "history": [NS(role="assistant", content=previous)],
        }
    )
    proposed = draft().model_dump(mode="json")
    recommendation = {
        **proposed["claims"][0],
        "statement_kind": "recommendation",
        "record_set": {
            **proposed["claims"][0]["record_set"],
            "rows": [["每周向班组反馈", "补充建议"]],
        },
    }
    original = {
        **proposed["claims"][0],
        "record_set": {
            **proposed["claims"][0]["record_set"],
            "rows": [["检测警报后登记", "原文明确"]],
        },
    }
    rows = [*original["record_set"]["rows"], *recommendation["record_set"]["rows"]]

    async def legacy(*args, **kwargs):
        submitted = kwargs["attachment_analysis_draft"]
        assert [list(row) for claim in submitted.claims for row in claim.record_set.rows] == rows
        kwargs["delivery_view_consumer"](view(rows))
        yield DoneEvent(request_id="test-request", latency_ms=1)

    state, inputs, events, agent = await run_agent(
        tmp_path,
        [
            ("read_attachment", {"attachment_ref": "attachment"}),
            (
                "submit_attachment_analysis",
                {"draft": {"claims": [recommendation]}, "sheet_name": "交接事项"},
            ),
            (
                "submit_attachment_analysis",
                {"draft": {"claims": [original, recommendation]}, "sheet_name": "交接事项"},
            ),
        ],
        chat_request=chat,
        delegate=legacy,
        read=lambda: [
            NS(
                source_id="attachment",
                text="检测警报后登记",
                content_sha256="a" * 64,
                text_sha256="b" * 64,
                source_version="1",
            )
        ],
    )
    feedback = json.loads([m for m in inputs[-1]["messages"] if m["role"] == "tool"][-1]["content"])
    assert feedback["status"] == "coverage_incomplete" and feedback["side_effects"] is False
    assert feedback["missing_source_types"] == ["原文明确"]
    assert len(state["files"]) == 1 and not any(event.type == "error" for event in events)
    workbook = load_workbook(agent.store.path(agent.run_id) / state["files"][0]["filename"])
    try:
        assert list(workbook["交接事项"].values) == [("方法", "来源类型"), *map(tuple, rows)]
    finally:
        workbook.close()


@pytest.mark.anyio
async def test_workbook_followup_reuses_only_verified_row_sources_and_delivers_prose(
    tmp_path, monkeypatch
):
    import json
    from app.api import bounded_agent as api
    from app.application.orchestration.bounded_chat_agent import BoundedChatAgent
    from app.tests.test_bounded_chat_agent import Adapter, request, setup

    origin = request(attachment_refs=["attachment"])
    store, previous = setup(tmp_path, origin)
    previous_agent = BoundedChatAgent(
        store=store,
        run_id=previous,
        guard=lambda: [],
        query=None,
        read_sources=lambda: (),
        bind_sources=lambda _: None,
    )
    prior_draft = draft().model_dump(mode="json")
    prior_draft["claims"][0]["source_chunk_ids"] = ["inspection"]
    prior_draft["claims"][0]["record_set"]["rows"] = [["检测警报后登记", "原文明确"]]
    previous_agent.export(
        "analysis", "交接事项", ["方法", "来源类型"], [["检测警报后登记", "原文明确"]]
    )
    workbook = previous_agent.files_event(origin.session_id)
    store.update(
        previous,
        status="completed",
        analysis_draft=prior_draft,
        sources={
            "attachment": {
                "content_sha256": "a" * 64,
                "source_version": "1",
                "manifest_hash": "b" * 64,
                "read_chunks": {"inspection": "检测警报后登记。", "unselected": "其他段落。"},
                "read_locators": {
                    "inspection": {"source_span": "paragraph:1"},
                    "unselected": {"source_span": "paragraph:2"},
                },
            }
        },
    )
    chat = origin.model_copy(
        update={
            "message": "根据上面的表格写一段给值班员的交接提示。",
            "client_correlation_id": "prose-after-workbook",
        }
    )
    state, _ = store.bind("owner", chat, 300)
    run_id = state["run_id"]
    bindings, checked = [], []
    monkeypatch.setattr(
        api, "guard", lambda store, id, *args: (checked.append(id), store.read(id))[1]
    )
    monkeypatch.setattr(
        api,
        "get_identity_service",
        lambda settings: NS(
            authorization=NS(resolve=lambda _: NS(has_capability=lambda capability: False))
        ),
    )
    sources = NS(latest_generated_files=workbook, bind_agent_attachment=bindings.append)
    agent = api.build_agent(
        (store, run_id),
        chat,
        NS(),
        NS(data_query_rule_service=NS(list_rules=lambda **_: [])),
        NS(flags=NS(bounded_goal_selection_v1=False)),
        sources,
    )
    text = "值班交接：检测警报后登记。"
    adapter = Adapter(
        [
            ("read_generated_table", {"attachment_ref": "attachment"}),
            (
                "submit_attachment_analysis",
                {
                    "draft": {
                        "claims": [
                            {
                                "source_refs": ["attachment"],
                                "source_chunk_ids": ["inspection"],
                                "document": {"slot": "conclusion", "body": text},
                            }
                        ]
                    }
                },
            ),
        ]
    )

    async def legacy(*args, **kwargs):
        assert kwargs["attachment_analysis_draft"].claims[0].source_chunk_ids == ("inspection",)
        yield AnswerDeltaEvent(content=text)
        yield DoneEvent(request_id="test-request", latency_ms=1)

    events = [
        event
        async for event in agent.stream(
            chat,
            runtime=NS(resolve=lambda *args: adapter),
            sources=sources,
            legacy=legacy,
            request_id_override="test-request",
        )
    ]
    saved = store.read(run_id)
    reading = json.loads(
        next(m["content"] for m in adapter.inputs[1]["messages"] if m["role"] == "tool")
    )
    assert reading["generated_tables"][0]["rows"] == [
        {
            "row_number": 1,
            "values": ["检测警报后登记", "原文明确"],
            "source_chunk_ids": ["inspection"],
        }
    ]
    assert saved["sources"]["attachment"]["read_chunks"] == {"inspection": "检测警报后登记。"}
    assert saved["base_files"][0]["sha256"] == workbook.files[0].sha256 and previous in checked
    assert bindings == ["attachment", "attachment"] and not saved["files"]
    assert [e.content for e in events if e.type == "answer_delta"] == [text]
    assert not any(e.type == "error" for e in events)


@pytest.mark.anyio
async def test_limitations_without_verified_content_do_not_complete_task(tmp_path):
    from datetime import timedelta
    from app.application.delivery.attachment_full_text_delivery import (
        AttachmentFullTextDeliveryCoordinator,
    )
    from app.tests._evidence_ingress_fixtures import NOW
    from app.tests.test_attachment_full_text_delivery import _case

    evidence, artifact = _case(partial=True)
    delivered = AttachmentFullTextDeliveryCoordinator().deliver(
        evidence,
        artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )
    value = delivered.answer_view.model_dump(mode="json")
    value.update(
        status="partial", blocks=[b for b in value["blocks"] if b["kind"] == "limitations"]
    )
    limited = type(delivered.answer_view).create(**value)

    async def legacy(*args, **kwargs):
        kwargs["delivery_view_consumer"](limited)
        yield AnswerDeltaEvent(content="仍有内容未核对。")
        yield DoneEvent(request_id="test-request", latency_ms=1)

    state, _, events, _ = await run_agent(
        tmp_path,
        [
            ("read_attachment", {"attachment_ref": "attachment"}),
            (
                "submit_attachment_analysis",
                {
                    "draft": {
                        "claims": [
                            {
                                "source_refs": ["attachment"],
                                "document": {"slot": "conclusion", "body": "候选结论"},
                            }
                        ]
                    }
                },
            ),
        ],
        delegate=legacy,
        read=lambda: [
            NS(
                source_id="attachment",
                text="资料",
                content_sha256="a" * 64,
                text_sha256="b" * 64,
                source_version="1",
            )
        ],
    )
    assert [event.code for event in events if event.type == "error"] == [
        "AGENT_NO_VERIFIED_CONTENT"
    ]
    assert state["execution_progress"]["status"] == "failed" and not state["files"]
    assert any(event.type == "answer_delta" for event in events)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "revision",
    [
        "supported",
        "supported_after_format_error",
        "source_label",
        "accepted_row",
        "width",
        "duplicate",
        "declined",
        "unchanged",
    ],
)
async def test_rejected_table_row_uses_remaining_main_call_before_export(tmp_path, revision):
    from app.domain.agent_run.attachment_analysis_draft import AttachmentDraftReviewV1
    from app.domain.query_routing.hashing import canonical_sha256
    from openpyxl import load_workbook

    proposal = draft().model_dump(mode="json")
    proposal["claims"][0]["record_set"]["rows"].append(["每天必须完成十封信", "原文明确"])
    captured = []

    async def legacy(request, **kwargs):
        candidate = kwargs["attachment_analysis_draft"]
        captured.append(candidate)
        first = len(captured) == 1
        if first:
            kwargs["attachment_draft_review_consumer"](
                AttachmentDraftReviewV1(
                    request_id="test-request",
                    draft_hash=canonical_sha256(candidate),
                    rejected_documents=[],
                    rejected_records=[
                        {
                            "candidate_index": 0,
                            "row_index": 1,
                            "reason_code": "ATTACHMENT_SEMANTIC_NOT_ENTAILED",
                            "unsupported_summary": "原文只提出书写，没有每天十封的要求。",
                        }
                    ],
                )
            )
        else:
            assert candidate.claims[0].record_set.rows[0] == ("坚持书写", "原文明确")
            assert candidate.claims[0].source_refs == captured[0].claims[0].source_refs
        rows = [list(row) for row in candidate.claims[0].record_set.rows[: 1 if first else 2]]
        result = view(rows)
        result.status = "partial" if first else "ready"
        kwargs["delivery_view_consumer"](result)
        from app.schemas.events import TaskProgressEvent
        from app.domain.agent_run.task_progress_v2 import ExecutionTaskProgressV2

        yield TaskProgressEvent(
            progress=ExecutionTaskProgressV2(
                request_id="test-request",
                sequence=1,
                plan_revision=0,
                phase="delivery",
                status="limited" if first else "completed",
            )
        )
        yield AnswerDeltaEvent(content="部分清单" if first else "修正后清单")
        yield DoneEvent(request_id="test-request", latency_ms=1)

    replacement = ["给过去的自己写信", "原文明确"]
    if revision == "source_label":
        replacement[1] = "补充建议"
    if revision == "width":
        replacement.append("多一格")
    if revision == "unchanged":
        replacement = proposal["claims"][0]["record_set"]["rows"][1]
    target = {
        "candidate_index": 0,
        "row_index": 0 if revision == "accepted_row" else 1,
        "values": replacement,
    }
    corrections = [target, target] if revision == "duplicate" else [target]
    turns = [
        ("read_attachment", {"attachment_ref": "attachment"}),
        ("submit_attachment_analysis", {"draft": proposal, "sheet_name": "清单"}),
        (None, {})
        if revision == "declined"
        else ("revise_attachment_analysis", {"record_revisions": corrections}),
    ]
    if revision == "supported_after_format_error":
        # Real graph: invalid invocation (no read side effect), read, submit, then semantic repair.
        turns.insert(0, ("read_attachment", {}))
    elif revision in {"source_label", "accepted_row", "width", "duplicate"}:
        turns.append((None, {}))
    source = NS(
        source_id="attachment",
        text="坚持书写，给过去的自己写信。",
        content_sha256="a" * 64,
        text_sha256="b" * 64,
        source_version="1",
    )
    state, inputs, events, agent = await run_agent(
        tmp_path, turns, read=lambda: [source], delegate=legacy
    )
    supported = revision in {"supported", "supported_after_format_error"}
    expected_calls = (
        4
        if revision
        in {"supported_after_format_error", "source_label", "accepted_row", "width", "duplicate"}
        else 3
    )
    assert state["model_calls"] == len(inputs) == expected_calls
    repair_input = 3 if revision == "supported_after_format_error" else 2
    feedback = next(
        message["content"]
        for message in inputs[repair_input]["messages"]
        if message["role"] == "tool" and "revision_required" in message["content"]
    )
    assert "每天十封" in feedback and "rejected_records" in feedback
    if revision == "supported_after_format_error":
        import json

        diagnostic = next(
            json.loads(message["content"])
            for message in inputs[1]["messages"]
            if message["role"] == "tool" and "invalid_parameters" in message.get("content", "")
        )
        assert diagnostic["side_effects"] is False
        assert diagnostic["errors"][0]["loc"] == ["attachment_ref"]
        assert diagnostic["errors"][0]["type"] == "missing"
        assert sum(call["name"] == "read_attachment" for call in state["tool_calls"]) == 1
        assert [call["name"] for call in state["tool_calls"]][-2:] == [
            "submit_attachment_analysis",
            "revise_attachment_analysis",
        ]
    assert len(captured) == (2 if supported else 1)
    assert [event.content for event in events if event.type == "answer_delta"][0] == (
        "修正后清单" if supported else "部分清单"
    )
    assert not any(event.type == "error" for event in events)
    assert len(state["files"]) == 1
    book = load_workbook(agent.store.path(agent.run_id) / state["files"][0]["filename"])
    try:
        assert list(book["清单"].values) == [("方法", "来源类型"), ("坚持书写", "原文明确")] + (
            [tuple(replacement)] if supported else []
        )
    finally:
        book.close()
    assert state["execution_progress"]["status"] == ("completed" if supported else "limited")


@pytest.mark.anyio
@pytest.mark.parametrize("change_old", [False, True])
async def test_record_repair_of_generated_table_preserves_all_original_cells(tmp_path, change_old):
    from app.application.orchestration.bounded_agent_table_edit import build_generated_table_base
    from app.domain.agent_run.attachment_analysis_draft import AttachmentDraftReviewV1
    from app.domain.query_routing.hashing import canonical_sha256

    proposal = draft().model_dump(mode="json")
    proposal["claims"][0]["record_set"]["rows"].append(["给过去的自己写信", "原文明确"])
    base = build_generated_table_base(
        base_ref="generated-base",
        sheet_name="原表",
        columns=["方法", "来源类型"],
        rows=proposal["claims"][0]["record_set"]["rows"],
        analysis_draft=AttachmentAnalysisDraftV1.model_validate(proposal),
    )
    captured = []

    async def legacy(request, **kwargs):
        candidate = kwargs["attachment_analysis_draft"]
        captured.append(candidate)
        first = len(captured) == 1
        if first:
            kwargs["attachment_draft_review_consumer"](
                AttachmentDraftReviewV1(
                    request_id="test-request",
                    draft_hash=canonical_sha256(candidate),
                    rejected_documents=[],
                    rejected_records=[
                        {
                            "candidate_index": 0,
                            "row_index": 1,
                            "reason_code": "ATTACHMENT_SEMANTIC_NOT_ENTAILED",
                        }
                    ],
                )
            )
        rows = candidate.claims[0].record_set.rows[: 1 if first else 2]
        result = View(
            view_model_id="checked-edit",
            status="partial" if first else "ready",
            blocks=[
                NS(
                    kind="data_table",
                    data_view_id="checked-records",
                    row_count=len(rows),
                    columns=[
                        NS(column_id=f"c{i}", label=label)
                        for i, label in enumerate(candidate.claims[0].record_set.columns)
                    ],
                    rows=[
                        NS(
                            cells=[
                                NS(column_id=f"c{i}", value=value, status="supported")
                                for i, value in enumerate(cells)
                            ]
                        )
                        for cells in rows
                    ],
                )
            ],
        )
        kwargs["delivery_view_consumer"](result)
        yield DoneEvent(request_id="test-request", latency_ms=1)

    replacement = [
        "改写旧方法" if change_old else "给过去的自己写信",
        "原文明确",
        "补充建议：写一段话并回看是否清楚",
    ]
    source = NS(
        source_id="attachment",
        text="坚持书写",
        content_sha256="a" * 64,
        text_sha256="b" * 64,
        source_version="1",
    )
    turns = [
        ("read_attachment", {"attachment_ref": "attachment"}),
        (
            "revise_generated_table",
            {
                "edit": {
                    "base_ref": "generated-base",
                    "row_numbers": [1, 2],
                    "new_columns": ["完成标准"],
                    "new_values": [["回看一次"], ["写一封信并保证明天升职"]],
                    "new_column_kinds": ["supplementary"],
                }
            },
        ),
        (
            "revise_attachment_analysis",
            {"record_revisions": [{"candidate_index": 0, "row_index": 1, "values": replacement}]},
        ),
    ]
    if change_old:
        turns.append((None, {}))
    state, inputs, events, _ = await run_agent(
        tmp_path,
        turns,
        read=lambda: [source],
        read_generated_tables=lambda ref: (base,),
        delegate=legacy,
    )
    assert state["model_calls"] == len(inputs) == (4 if change_old else 3)
    assert len(captured) == (1 if change_old else 2)
    assert state["files"][0]["rows"][0][:2] == ["坚持书写", "原文明确"]
    assert len(state["files"][0]["rows"]) == (1 if change_old else 2)
    if not change_old:
        assert state["files"][0]["rows"][1] == replacement
    assert not any(event.type == "error" for event in events)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "interruption", ["before_checkpoint", "after_feedback", "after_submission"]
)
async def test_record_repair_resumes_same_checkpoint_and_restrictions(
    tmp_path, monkeypatch, interruption
):
    import app.application.orchestration.bounded_chat_agent as module
    from app.infrastructure.storage.bounded_agent_runs import AgentRunStore
    from app.tests.test_bounded_chat_agent import Adapter, request
    from app.domain.agent_run.attachment_analysis_draft import AttachmentDraftReviewV1
    from app.domain.query_routing.hashing import canonical_sha256

    proposal = draft().model_dump(mode="json")
    proposal["claims"][0]["record_set"]["rows"].append(["必须每天十封信", "原文明确"])
    correction = {
        "record_revisions": [
            {"candidate_index": 0, "row_index": 1, "values": ["给过去的自己写信", "原文明确"]}
        ]
    }
    captured = []

    async def legacy(request, **kwargs):
        candidate = kwargs["attachment_analysis_draft"]
        captured.append(candidate)
        first = len(captured) == 1
        if first:
            kwargs["attachment_draft_review_consumer"](
                AttachmentDraftReviewV1(
                    request_id="test-request",
                    draft_hash=canonical_sha256(candidate),
                    rejected_documents=[],
                    rejected_records=[
                        {
                            "candidate_index": 0,
                            "row_index": 1,
                            "reason_code": "ATTACHMENT_SEMANTIC_NOT_ENTAILED",
                        }
                    ],
                )
            )
        result = view(
            [list(row) for row in candidate.claims[0].record_set.rows[: 1 if first else 2]]
        )
        result.status = "partial" if first else "ready"
        kwargs["delivery_view_consumer"](result)
        yield DoneEvent(request_id=kwargs["request_id_override"], latency_ms=1)

    if interruption == "before_checkpoint":
        original = module.create_agent
        graphs = []

        def factory(*args, **kwargs):
            graph = original(*args, **kwargs)
            graphs.append(graph)
            if len(graphs) != 2:
                return graph

            class InterruptedGraph:
                async def ainvoke(self, *args, **kwargs):
                    raise RuntimeError("simulated interruption")

            return InterruptedGraph()

        monkeypatch.setattr(module, "create_agent", factory)
    elif interruption == "after_feedback":
        original = AgentRunStore.reserve_model
        interrupted = []

        def reserve(self, run_id):
            if self.read(run_id).get("draft_revision_attempted") and not interrupted:
                interrupted.append(True)
                raise RuntimeError("simulated interruption")
            return original(self, run_id)

        monkeypatch.setattr(AgentRunStore, "reserve_model", reserve)
    else:
        original = module.BoundedChatAgent.record_tool

        def record(self, name, args, outcome):
            if name == "revise_attachment_analysis":
                raise RuntimeError("simulated interruption")
            return original(self, name, args, outcome)

        monkeypatch.setattr(module.BoundedChatAgent, "record_tool", record)
    source = NS(
        source_id="attachment",
        text="坚持书写，给过去的自己写信。",
        content_sha256="a" * 64,
        text_sha256="b" * 64,
        source_version="1",
    )
    turns = [
        ("read_attachment", {"attachment_ref": "attachment"}),
        ("submit_attachment_analysis", {"draft": proposal, "sheet_name": "清单"}),
        ("revise_attachment_analysis", correction),
    ]
    state, _, events, old = await run_agent(tmp_path, turns, read=lambda: [source], delegate=legacy)
    assert any(event.type == "error" for event in events) and state["files"] == []
    monkeypatch.undo()
    old.store.update(old.run_id, resume=True, status="recovering", error=None)
    adapter = Adapter([("revise_attachment_analysis", correction)])
    agent = module.BoundedChatAgent(
        store=old.store,
        run_id=old.run_id,
        guard=lambda: [],
        query=None,
        read_sources=lambda: [source],
        bind_sources=lambda ref: None,
    )
    events = [
        event
        async for event in agent.stream(
            request(),
            runtime=NS(resolve=lambda *args: adapter),
            sources=None,
            legacy=legacy,
            request_id_override="resumed-request",
        )
    ]
    assert not any(event.type == "error" for event in events)
    assert agent.state()["model_calls"] == 3 and len(agent.state()["files"]) == 1
    assert len(captured) == 2 and captured[1].claims[0].record_set.rows[0] == (
        "坚持书写",
        "原文明确",
    )
    if interruption == "after_submission":
        assert adapter.inputs == []
    else:
        assert len(adapter.inputs) == 1
        assert any(
            tool["function"]["name"] == "revise_attachment_analysis"
            for tool in adapter.inputs[0]["tools"]
        )
        assert any(
            "revision_required" in message.get("content", "")
            for message in adapter.inputs[0]["messages"]
            if message["role"] == "tool"
        )


@pytest.mark.anyio
@pytest.mark.parametrize("failure", ["provider", "cancelled"])
async def test_record_reverification_failure_never_exports_a_late_or_unverified_file(
    tmp_path, failure
):
    from app.tests.test_bounded_chat_agent import setup
    from app.domain.agent_run.attachment_analysis_draft import AttachmentDraftReviewV1
    from app.domain.query_routing.hashing import canonical_sha256
    from app.schemas.events import ErrorEvent

    store, run = setup(tmp_path)
    captured = []

    async def legacy(request, **kwargs):
        candidate = kwargs["attachment_analysis_draft"]
        captured.append(candidate)
        if len(captured) == 1:
            kwargs["attachment_draft_review_consumer"](
                AttachmentDraftReviewV1(
                    request_id="test-request",
                    draft_hash=canonical_sha256(candidate),
                    rejected_documents=[],
                    rejected_records=[
                        {
                            "candidate_index": 0,
                            "row_index": 0,
                            "reason_code": "ATTACHMENT_SEMANTIC_NOT_ENTAILED",
                        }
                    ],
                )
            )
            result = view([])
            result.status = "partial"
            kwargs["delivery_view_consumer"](result)
        elif failure == "provider":
            yield ErrorEvent(code="MODEL_PROVIDER_REJECTED", message="核验未完成")
        else:
            store.update(run, status="cancelled")
        yield DoneEvent(request_id="test-request", latency_ms=1)

    source = NS(
        source_id="attachment",
        text="坚持书写，给过去的自己写信。",
        content_sha256="a" * 64,
        text_sha256="b" * 64,
        source_version="1",
    )
    state, inputs, events, _ = await run_agent(
        tmp_path,
        [
            ("read_attachment", {"attachment_ref": "attachment"}),
            (
                "submit_attachment_analysis",
                {"draft": draft().model_dump(mode="json"), "sheet_name": "清单"},
            ),
            (
                "revise_attachment_analysis",
                {
                    "record_revisions": [
                        {
                            "candidate_index": 0,
                            "row_index": 0,
                            "values": ["给过去的自己写信", "原文明确"],
                        }
                    ]
                },
            ),
        ],
        read=lambda: [source],
        delegate=legacy,
    )
    assert len(captured) == 2 and len(inputs) == state["model_calls"] == 3
    assert state["files"] == [] and not any(event.type == "agent_files" for event in events)
    assert any(event.type == "error" for event in events)


@pytest.mark.parametrize("rows", [[], [["编造内容", "原文明确"]]])
def test_export_refuses_missing_or_changed_verified_rows(rows):
    with pytest.raises(ValueError, match="VERIFICATION_INCOMPLETE"):
        verified_table_export(view(rows), draft())


def test_export_uses_verified_identity_and_preserves_cells():
    columns, rows, lineage = verified_table_export(view(), draft())
    assert columns == ["方法", "来源类型"]
    assert rows == [["坚持书写", "原文明确"]]
    assert lineage == [("verified-view", "verified-records", 1)]


def test_partial_export_keeps_only_verified_rows_in_submitted_order():
    partial = draft().model_dump(mode="json")
    partial["claims"][0]["record_set"]["rows"].append(["无依据断言", "原文明确"])
    columns, rows, lineage = verified_table_export(
        view(), AttachmentAnalysisDraftV1.model_validate(partial)
    )
    assert rows == [["坚持书写", "原文明确"]]
    assert lineage == [("verified-view", "verified-records", 1)]


@pytest.mark.anyio
async def test_export_retains_range_limitations_when_all_candidate_rows_pass(tmp_path):
    from openpyxl import load_workbook

    limitation = "仅核对已选择的原文范围，未覆盖其余部分。"
    result = view()
    result.status = "partial"
    result.blocks.append(NS(kind="limitations", items=[NS(message=limitation)]))

    async def legacy(request, **kwargs):
        kwargs["delivery_view_consumer"](result)
        yield AnswerDeltaEvent(content="已核验内容")
        yield DoneEvent(request_id="test-request", latency_ms=1)

    source = NS(
        source_id="attachment",
        text="坚持书写",
        content_sha256="a" * 64,
        text_sha256="b" * 64,
        source_version="1",
    )
    state, _, events, agent = await run_agent(
        tmp_path,
        [
            ("read_attachment", {"attachment_ref": "attachment"}),
            (
                "submit_attachment_analysis",
                {"draft": draft().model_dump(mode="json"), "sheet_name": "行动"},
            ),
        ],
        read=lambda: [source],
        delegate=legacy,
    )
    book = load_workbook(agent.store.path(agent.run_id) / state["files"][0]["filename"])
    try:
        assert book["交付说明"]["A2"].value == limitation
        assert book["行动"].max_row == 2
    finally:
        book.close()
    assert state["execution_progress"]["status"] == "limited"
    assert any(e.type == "warning" and e.message == limitation for e in events)


@pytest.mark.anyio
@pytest.mark.parametrize("supplementary", [False, True])
async def test_graph_projects_old_cells_and_verifies_appended_values(tmp_path, supplementary):
    from app.application.orchestration.bounded_agent_table_edit import build_generated_table_base

    base = build_generated_table_base(
        base_ref="generated-base",
        sheet_name="原表",
        columns=["方法", "来源类型"],
        rows=[["坚持书写", "原文明确"]],
        analysis_draft=draft(),
    )
    captured = []

    async def legacy(request, **kwargs):
        candidate = kwargs["attachment_analysis_draft"]
        captured.append(candidate)
        cells = list(candidate.claims[0].record_set.rows[0])
        result = View(
            view_model_id="verified-edit",
            blocks=[
                NS(
                    kind="data_table",
                    data_view_id="edited-records",
                    row_count=1,
                    columns=[
                        NS(column_id=f"c{i}", label=label)
                        for i, label in enumerate(candidate.claims[0].record_set.columns)
                    ],
                    rows=[
                        NS(
                            cells=[
                                NS(column_id=f"c{i}", value=value, status="supported")
                                for i, value in enumerate(cells)
                            ]
                        )
                    ],
                )
            ],
        )
        kwargs["delivery_view_consumer"](result)
        yield DoneEvent(request_id="test-request", latency_ms=1)

    source = NS(
        source_id="attachment",
        text="坚持书写",
        content_sha256="a" * 64,
        text_sha256="b" * 64,
        source_version="1",
    )
    addition = "完成一封信并回看是否表达清楚" if supplementary else "原文未给出完成标准"
    state, inputs, events, agent = await run_agent(
        tmp_path,
        [
            ("read_attachment", {"attachment_ref": "attachment"}),
            (
                "revise_generated_table",
                {
                    "edit": {
                        "base_ref": "generated-base",
                        "row_numbers": [1],
                        "new_columns": ["完成标准"],
                        "new_values": [[addition]],
                        "new_column_kinds": ["supplementary" if supplementary else "source_bound"],
                    }
                },
            ),
        ],
        read=lambda: [source],
        read_generated_tables=lambda ref: (base,),
        delegate=legacy,
    )
    assert len(captured) == 1 and len(inputs) == 2
    assert any(
        "generated_tables" in m.get("content", "")
        for m in inputs[1]["messages"]
        if m["role"] == "tool"
    )
    assert state["files"][0]["columns"] == ["方法", "来源类型", "完成标准"]
    assert state["files"][0]["rows"] == [
        ["坚持书写", "原文明确", ("补充建议：" if supplementary else "") + addition]
    ]
    assert captured[0].claims[0].record_set.supplementary_columns == ((2,) if supplementary else ())
    import json

    reading = next(json.loads(m["content"]) for m in inputs[1]["messages"] if m["role"] == "tool")
    assert reading["generated_tables"][0]["rows"] == [
        {"row_number": 1, "values": ["坚持书写", "原文明确"]}
    ]
    from openpyxl import load_workbook

    book = load_workbook(agent.store.path(agent.run_id) / state["files"][0]["filename"])
    try:
        assert book.sheetnames[0] == "原表"
        if supplementary:
            assert "来源类型列沿用原表" in book["交付说明"]["A2"].value
    finally:
        book.close()
    assert not any(e.type == "error" for e in events)


@pytest.mark.parametrize(
    "missing",
    [("statement_kind",), ("source_type_column",), ("statement_kind", "source_type_column")],
)
def test_record_parameter_feedback_names_only_missing_fields_and_preserves_zero_index(missing):
    import json
    from pydantic import ValidationError
    from app.application.orchestration.bounded_chat_agent import tool_validation_feedback
    from app.domain.agent_run.attachment_analysis_draft import AttachmentDraftClaimV1

    raw = {
        "source_refs": ["attachment"],
        "statement_kind": "fact",
        "source_type_column": 0,
        "record_set": {
            "title": "Inspection",
            "columns": ["Source", "Action"],
            "rows": [["原文明确", "private-candidate-content-never-echo"]],
        },
    }
    assert AttachmentDraftClaimV1.model_validate(raw).source_type_column == 0
    invalid = {**raw, **dict.fromkeys(missing)}
    with pytest.raises(ValidationError) as error:
        AttachmentDraftClaimV1.model_validate(invalid)
    encoded = tool_validation_feedback(error.value)
    feedback = json.loads(encoded)
    assert feedback["status"] == "invalid_parameters" and feedback["side_effects"] is False
    message, _, hint = feedback["errors"][0]["msg"].partition("; ")
    assert message == "Value error, record_set requires non-null " + ", ".join(missing)
    assert "zero-based index on this claim" in hint
    assert "private-candidate-content-never-echo" not in encoded
    assert all("input" not in item and "ctx" not in item for item in feedback["errors"])


@pytest.mark.anyio
@pytest.mark.parametrize("invalid_kind", [False, True, "prose"])
@pytest.mark.parametrize("partial", [False, True])
async def test_graph_submits_candidate_once_and_exports_only_verified_result(
    tmp_path, invalid_kind, partial
):
    calls = []

    async def legacy(request, **kwargs):
        calls.append(kwargs["attachment_analysis_draft"])
        assert kwargs["attachment_capability"] is True
        kwargs["delivery_view_consumer"](view())
        yield AnswerDeltaEvent(content="核验后的内容")
        yield DoneEvent(request_id="test-request", latency_ms=1)

    source = NS(
        source_id="attachment",
        text="坚持书写",
        content_sha256="a" * 64,
        text_sha256="b" * 64,
        source_version="1",
    )
    proposal = draft().model_dump(mode="json")
    if partial:
        proposal["claims"][0]["record_set"]["rows"].append(["无依据断言", "原文明确"])
    turns = [("read_attachment", {"attachment_ref": "attachment"})]
    if invalid_kind:
        invalid = draft().model_dump(mode="json")
        invalid["claims"][0]["statement_kind"] = None
        if invalid_kind == "prose":
            invalid = {
                "claims": [
                    {
                        "source_refs": ["attachment"],
                        "document": {"slot": "conclusion", "body": "坚持书写"},
                    }
                ]
            }
        turns.append(("submit_attachment_analysis", {"draft": invalid, "sheet_name": "行动"}))
    turns.append(("submit_attachment_analysis", {"draft": proposal, "sheet_name": "行动"}))
    state, inputs, events, agent = await run_agent(
        tmp_path, turns, read=lambda: [source], delegate=legacy
    )
    assert len(calls) == 1 and len(inputs) == 2 + bool(invalid_kind)
    if invalid_kind:
        expected_error = "record_set" if invalid_kind == "prose" else "statement_kind"
        assert any(
            expected_error in m["content"] for m in inputs[2]["messages"] if m["role"] == "tool"
        )
    assert state["files"][0]["rows"] == [["坚持书写", "原文明确"]]
    assert [event.type for event in events].count("done") == 1
    assert events[-1].type == "done"
    assert any(event.type == "agent_files" for event in events)
    assert not any(event.type == "error" for event in events)
    if partial:
        from openpyxl import load_workbook

        book = load_workbook(agent.store.path(agent.run_id) / state["files"][0]["filename"])
        try:
            assert "部分结果" in book["交付说明"]["A2"].value
            assert "另有 1 行" in book["交付说明"]["A2"].value
        finally:
            book.close()
        assert any(
            event.type == "warning" and event.code == "AGENT_TABLE_PARTIAL_VERIFIED"
            for event in events
        )
