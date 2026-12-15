from types import SimpleNamespace as NS

import pytest

from app.domain.agent_run.attachment_analysis_draft import AttachmentAnalysisDraftV1
from app.tests.test_bounded_chat_agent import run_agent
from app.schemas.events import AnswerDeltaEvent, DoneEvent


@pytest.mark.anyio
@pytest.mark.parametrize(
    "revision",
    [
        "supported",
        "removed",
        "extra_index",
        "wrong_slot",
        "declined",
        "malformed",
        "syntax_changed",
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
            if revision == "removed":
                assert candidate.claims == (proposal.claims[0], proposal.claims[2])
            else:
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
    if revision == "removed":
        correction["document"] = None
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
    elif revision in {"malformed", "syntax_changed"}:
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
    if revision == "syntax_changed":
        turns.append(("revise_attachment_analysis", {"revisions": [correction]}))
        turns.append(("revise_attachment_analysis", {"revisions": [correction]}))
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
    accepted = revision in {"supported", "removed", "extra_index", "syntax_changed"}
    expected_calls = (
        5
        if revision == "syntax_changed"
        else 4
        if revision in {"wrong_slot", "malformed", "extra_index", "cycle"}
        else 3
    )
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
    assert any(
        "Retain supported facts, qualifications and the existing structure"
        in message.get("content", "")
        for message in inputs[2]["messages"]
        if message["role"] == "system"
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
    if revision == "denied":
        denied_step = next(
            op
            for op in state["execution_progress"]["operations"]
            if op.get("reason_code") == "egress_source_denied"
        )
        assert denied_step["status"] == "blocked" and "外发许可" in denied_step["detail"]
    if revision == "syntax_changed":
        assert any(
            "discarded without execution" in m.get("content", "") for m in inputs[-1]["messages"]
        )
        assert any(
            m.get("role") == "tool" and "revision_required" in m.get("content", "")
            for m in inputs[-1]["messages"]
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
async def test_real_analysis_protocol_recovery_semantic_revision_and_chat_delivery(
    tmp_path, needs_second_revision, interrupt, decline
):
    """Real graph/Evidence/Analysis/Delivery; only model decisions are scripted."""
    import hashlib
    import json
    from datetime import timedelta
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

    chat = request(attachment_refs=[source_ref]).model_copy(
        update={"message": "请核对操作要求，用聊天表格展示。"}
    )
    store, run_id = setup(tmp_path, chat)
    adapter = Adapter(
        [
            ("read_attachment", {"attachment_ref": source_ref}),
            ("submit_attachment_analysis", {"draft": proposal.model_dump(mode="json")}),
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
    assert not state["files"] and sum(event.type == "done" for event in events) == 1
    assert not any(event.type == "error" for event in events)
    if decline:
        assert views[-1].status == "partial"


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
