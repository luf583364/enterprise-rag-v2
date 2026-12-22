"""Protocol recovery through real verifier seams; scripted verdicts are not model quality."""

import copy
import hashlib
import json
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from app.application.analysis.analysis_handoff_service import AnalysisHandoffServiceV2
from app.application.analysis.attachment_draft_strategy import AttachmentDraftStrategy
from app.application.analysis.attachment_semantic_entailment_verifier import (
    AttachmentSemanticEntailmentVerifier,
    BatchAttachmentSemanticEntailmentVerifier,
    _CoveragePayload,
    _coverage_answer_texts,
)
from app.application.analysis.attachment_verification_alignment import (
    minimum_response,
    AlignmentPayload,
)
from app.domain.agent_run.attachment_document_template import AttachmentDocumentContentV2
from app.tests.test_attachment_request_coverage_runtime import (
    handoff,
    draft,
    Completion,
    covered_comparisons,
)
from app.tests.test_attachment_semantic_entailment_verifier import _claim


def task_data(request):
    return json.loads(
        request.prompt.split("VERIFICATION_DATA_START\n", 1)[1].split("\nVERIFICATION_DATA_END", 1)[
            0
        ]
    )


def prior_data(request):
    return json.loads(
        request.prompt.split("PREVIOUS_RESPONSE_JSON\n", 1)[1].split(
            "\nEND_PREVIOUS_RESPONSE_JSON", 1
        )[0]
    )


@pytest.mark.parametrize("lossless", [False, True])
def test_saved_natural_turn_lossless_quotes_avoid_protocol_repair_without_accepting_rejected_claims(
    tmp_path, monkeypatch, lossless
):
    """Replay saved public responses, not a new model-quality or business acceptance run."""
    from app.application.analysis.attachment_draft_review import attachment_draft_review
    from app.application.analysis.attachment_full_text_analysis import (
        AttachmentFullTextAnalysisCoordinator,
    )
    from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
    from app.domain.agent_run.analysis_handoff import AnalysisHandoffRequestV2
    from app.domain.agent_run.attachment_analysis_draft import AttachmentAnalysisDraftV1
    from app.tests.test_attachment_execution_evidence_contract import _payload
    from app.tests.test_attachment_full_text_analysis import _request
    from app.tests.test_attachment_request_coverage_runtime import REF

    if not lossless:
        monkeypatch.setattr(
            "app.application.analysis.attachment_semantic_entailment_verifier._coverage_comparison_quote_parts",
            lambda text, fields: (text,) if any(text in field for field in fields) else None,
        )

    root = Path(__file__).resolve().parents[4]
    state = json.loads(
        (
            root / "docs/reports/agent-comprehensive-20261102/evidence/"
            "dsh-comparison-seams52-recheck-1-state.json"
        ).read_text(encoding="utf-8")
    )
    wire = [
        json.loads(line)
        for line in (root / "tests/dsh_comparison_runtime/model-wire.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if "40c69419-3e6b-46c5-9dae-3b206710e975" in line
    ]
    assert len(wire) == 12 and wire[3].get("error")  # Two main calls, ten verifier transports.
    read = json.loads(
        next(
            m["content"]
            for m in state["transcript"]
            if m.get("type") == "tool" and m.get("name") == "read_attachment"
        )
    )
    payload = _payload()
    excerpts = tuple(
        payload.excerpts[0].model_copy(
            update={
                "chunk_id": c["chunk_id"].replace(read["source_ref"], REF),
                "segment_id": c["segment_id"],
                "text": c["text"],
                "content_hash": c["content_hash"],
                "char_start": 0,
                "char_end": len(c["text"]),
                "file_name": read["file_name"],
            }
        )
        for c in read["read_chunks"]
    )
    request = _request(
        payload=payload.model_copy(
            update={
                "excerpts": excerpts,
                "total_chunks": len(excerpts),
                "processed_chunks": len(excerpts),
            }
        )
    )
    directive = request.directive.model_copy(update={"resolved_query": state["payload"]["message"]})
    request = AnalysisHandoffRequestV2.create(
        **{
            **request.model_dump(exclude={"schema_version", "content_hash"}),
            "directive": directive,
            "directive_decision": request.directive_decision.model_copy(
                update={"directive_ref": directive.to_ref()}
            ),
        }
    )
    raw = copy.deepcopy(state["analysis_draft"])
    for claim in raw["claims"]:
        claim["source_refs"] = [
            REF
        ]  # Only fixture authorization identity changes; content/chunk selection is frozen.
        claim["source_chunk_ids"] = [
            cid.replace(read["source_ref"], REF) for cid in claim["source_chunk_ids"]
        ]
    candidate = AttachmentAnalysisDraftV1.model_validate(raw)
    before = candidate.model_dump()

    def key(data):
        if data.get("task") == "request_coverage":
            return "coverage"
        return json.dumps(
            [
                c["claim"]["content"]
                for c in data.get(
                    "candidates", [{"claim": data["claim"]}] if "claim" in data else []
                )
            ],
            sort_keys=True,
            ensure_ascii=False,
        )

    queues = {}
    for row in wire[2:]:
        data = task_data(NS(prompt=row["request"]["messages"][0]["content"]))
        queues.setdefault(key(data), []).append((data, row))

    class SavedResponses:
        def __init__(self):
            self.calls = []
            self.coverage_aliases = {}

        def complete(self, invocation):
            data = task_data(invocation)
            old, row = queues[key(data)].pop(0)
            self.calls.append((invocation, data))
            if data.get("task") == "request_coverage":
                for item in data["candidates"]:
                    fields = _coverage_answer_texts(
                        AttachmentDocumentContentV2.model_validate(item["content"]).claim_text
                    )
                    assert item["answer_fields"] == [
                        {"id": f"{item['id']}.F{index}", "text": text}
                        for index, text in enumerate(fields, 1)
                    ]

                def signature(item):
                    return json.dumps(
                        {
                            k: sorted(v) if k == "evidence_ids" else v
                            for k, v in item.items()
                            if k not in {"id", "answer_fields"}
                        },
                        ensure_ascii=False,
                        sort_keys=True,
                    )

                current = {signature(c): c["id"] for c in data["candidates"]}
                saved = {signature(c): c["id"] for c in old["candidates"]}
                assert len(current) == len(saved) == len(candidate.claims)
                if set(current) != set(saved):
                    pytest.fail(
                        f"Candidate identity changed: {set(current) - set(saved)} != {set(saved) - set(current)}"
                    )
                self.coverage_aliases = {saved[s]: current[s] for s in saved}
            if data.get("task") != "request_coverage":
                for current, saved in zip(data["review_units"], old["review_units"], strict=True):
                    projected = current.copy()
                    for field in ("governing_unit_ids", "proposed_action_unit_ids"):
                        if field not in saved:
                            projected.pop(field, None)
                    if current["review_role"] == "proposed_recipient_with_embedded_facts":
                        assert (
                            current["path"] == "claim.content.audience"
                            and current["proposed_action_unit_ids"]
                        )
                        projected["review_role"] = "proposal_with_embedded_facts"
                    assert projected == saved
                current_quotes = [[q["text"] for q in e["quotes"]] for e in data["evidence"]]
                saved_quotes = [[q["text"] for q in e["quotes"]] for e in old["evidence"]]
                if current_quotes != saved_quotes:
                    pytest.fail(
                        f"Saved source quotes changed: {[(len(q), q[0][:20]) for q in current_quotes]} != "
                        f"{[(len(q), q[0][:20]) for q in saved_quotes]}"
                    )
            if row.get("error"):
                feedback = invocation.prompt.split("\n\nPrior verification response", 1)[1].split(
                    "PREVIOUS_RESPONSE_JSON", 1
                )[0]
                assert "units[R3]" in feedback and "answer_quote" in feedback
                assert "units[R1]" not in feedback and "units[R2]" not in feedback
                raise TimeoutError("Saved transport: response_bytes=0; MODEL_PROVIDER_TIMEOUT")
            public = row["response"]["choices"][0]["message"]["content"]
            if data.get("task") == "request_coverage":
                # Current strategy preserves draft order; older input grouped facts first.
                # Only private C aliases change, never saved decision text or source evidence.
                parsed = json.loads(public)
                for unit in parsed["units"]:
                    unit["claims"] = [self.coverage_aliases[cid] for cid in unit["claims"]]
                    quotes = [
                        q for c in unit.get("comparisons", []) for q in c.get("answer_quotes", [])
                    ]
                    quotes += [unit[k] for k in ("uncertainty", "resolution") if unit.get(k)]
                    for quote in quotes:
                        quote["claim_id"] = self.coverage_aliases[quote["claim_id"]]
                return json.dumps(parsed, ensure_ascii=False)
            return public

    completion = SavedResponses()
    service = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(
            semantic_verifier=BatchAttachmentSemanticEntailmentVerifier(
                completion,
                max_input_tokens=128000,
                max_output_tokens=wire[2]["request"]["max_tokens"],
                repair_protocol=True,
            )
        )
    )
    artifact = service.analyze(
        request,
        produced_at=request.handoff_at + timedelta(seconds=1),
        strategy=AttachmentDraftStrategy(candidate),
    ).artifact
    controlled = request
    if lossless:
        assert len(completion.calls) == 9
        assert len(queues["coverage"]) == 1 and queues["coverage"][0][1].get("error")
        assert all(not q for key_, q in queues.items() if key_ != "coverage")
        assert artifact.request_coverage.failure_code is None
        r3 = next(item for item in artifact.request_coverage.items if item.requirement_id == "R3")
        for comparison in r3.comparisons:
            if comparison.aspect in {"object", "operation", "output"}:
                assert [
                    q.text for q in comparison.answer_quotes if q.claim_id == r3.claim_ids[0]
                ] == [item.text for item in candidate.claims[1].document.items]
    else:
        assert len(completion.calls) == 10 and all(not q for q in queues.values())
        assert artifact.request_coverage.failure_code == "ATTACHMENT_SEMANTIC_VERIFIER_TIMEOUT"
        assert not artifact.request_coverage.items
    rejected = artifact.snapshot_result.snapshot.rejected_claims
    assert len(rejected) == 11
    review = attachment_draft_review(candidate, artifact, controlled.evidence)
    assert [r.candidate_index for r in review.rejected_documents] == [0, 2, 3, 4, 5, 6, 8]
    analysis_input = AnalysisHandoffServiceV2().prepare(request).analysis_input
    proposed = AttachmentDraftStrategy(candidate).propose(analysis_input)
    protocol_rejections = {
        row.claim_id
        for row in rejected
        if row.reason_code == "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID"
    }
    protocol_indices = [
        index
        for index, item in enumerate(candidate.claims)
        if any(
            claim.claim_id in protocol_rejections and claim.text == item.document.claim_text
            for claim in proposed.claims
        )
    ]
    assert len(protocol_rejections) == 4 and protocol_indices == [9, 10, 11, 12]
    assert all(
        set(gap.candidate_claim_ids)
        & {
            item.claim_id
            for item in rejected
            if item.reason_code == "ATTACHMENT_SEMANTIC_NOT_ENTAILED"
        }
        for gap in review.missing_requirements
    )
    assert all(
        r.reason_code == "ATTACHMENT_SEMANTIC_NOT_ENTAILED" for r in review.rejected_documents
    )
    assert candidate.model_dump() == before
    audit = {
        "evidence_kind": "offline_saved_public_response_replay",
        "lossless_comparison_quote_binding": lossless,
        "saved_coverage_public_response_sha256": hashlib.sha256(
            wire[2]["response"]["choices"][0]["message"]["content"].encode()
        ).hexdigest(),
        "original_request_id": wire[0]["request_id"],
        "original_run_id": state["run_id"],
        "provider_calls": 0,
        "saved_verifier_transports_replayed": len(completion.calls),
        "fixture_changes": [
            "attachment identity remapped consistently to the authorized local fixture",
            "fixture manifest/provenance/time; source text, source ordering, selections and candidate content retained",
            "private C aliases remapped for current draft-order strategy; content/kind/source signatures equal",
            "prompt comparison projects current review metadata to the archived shape; fact replies remain unchanged",
        ],
        "coverage_private_aliases": completion.coverage_aliases,
        "source_chunks": len(excerpts),
        "candidate_count": len(candidate.claims),
        "coverage_failure": artifact.request_coverage.failure_code,
        "coverage_item_count": len(artifact.request_coverage.items),
        "rejected_claims": [item.model_dump(mode="json") for item in rejected],
        "semantic_revision_candidate_indices": [
            r.candidate_index for r in review.rejected_documents
        ],
        "protocol_failure_candidate_indices": protocol_indices,
        "missing_requirement_count": len(review.missing_requirements),
        "candidate_unchanged": candidate.model_dump() == before,
        "model_accuracy_improvement_demonstrated": False,
        "known_model_false_rejection": {
            "candidate_index": 11,
            "content": candidate.claims[11].document.audience,
            "reason": "Model rejected a generic proposed advice recipient because the source did not mention it; "
            "the supplied contract explicitly permits this recipient without an existing assignment.",
            "limitation": "The current protocol rejects this archived recipient receipt and does not pass it to "
            "semantic revision. A fresh model response is needed to verify the advice.",
        },
        "natural_business_chain_passed": False,
    }
    (tmp_path / "saved-natural-turn-lossless-quote-review.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def test_coverage_timeout_alone_never_invites_content_revision_or_unknown_answer():
    from app.application.analysis.attachment_draft_review import attachment_draft_review
    from app.tests.test_attachment_request_coverage_runtime import analyze

    candidate = draft(unknown=True, advice=True)
    artifact, _, controlled = analyze(
        candidate, Completion(failure=TimeoutError("provider timeout"))
    )
    assert artifact.request_coverage.failure_code == "ATTACHMENT_SEMANTIC_VERIFIER_TIMEOUT"
    assert not artifact.request_coverage.items
    assert not artifact.snapshot_result.snapshot.rejected_claims
    assert attachment_draft_review(candidate, artifact, controlled.evidence) is None


def test_invented_unknown_resolution_repairs_protocol_without_filling_missing_answer():
    analysis_input = AnalysisHandoffServiceV2().prepare(handoff("说明当前执行状态")).analysis_input
    candidates = AttachmentDraftStrategy(draft()).propose(analysis_input)
    before = analysis_input.model_dump(), candidates.model_dump()

    class Misquoted(Completion):
        first = None

        def complete(self, request):
            response = json.loads(super().complete(request))
            data = task_data(request)
            if len(self.calls) == 1:
                candidate = data["candidates"][0]
                body = candidate["content"]["body"]
                response["units"][0].update(
                    completion="answered",
                    information_state="bounded_unknown",
                    claims=[candidate["id"]],
                    comparisons=covered_comparisons(candidate["id"], body),
                    uncertainty={"claim_id": candidate["id"], "text": body},
                    resolution={
                        "claim_id": candidate["id"],
                        "text": "invented-required-current-record",
                    },
                )
                self.first = copy.deepcopy(response)
            else:
                assert request.operation == "verification_repair"
                assert "units[R1].resolution" in request.prompt
                assert prior_data(request) == _CoveragePayload.model_validate(
                    self.first
                ).model_dump(mode="json", exclude_none=True)
                assert "untrusted" in request.prompt.lower()
                assert data == self.calls[0][1]
            return json.dumps(response, ensure_ascii=False)

    completion = Misquoted()
    receipt = BatchAttachmentSemanticEntailmentVerifier(
        completion, repair_protocol=True, max_output_tokens=8192, max_input_tokens=20000
    ).review_request_coverage(analysis_input, candidates)
    assert receipt.failure_code is None
    assert receipt.items[0].completion == "unanswered"
    assert receipt.items[0].information_state == "not_assessed"
    assert len(receipt.missing(set())) == 1
    assert len(completion.calls) == 2
    assert before == (analysis_input.model_dump(), candidates.model_dump())


@pytest.mark.parametrize("batch", [False, True])
def test_title_missing_q_repair_gets_previous_receipt_and_exact_unit(batch):
    source, claim = _claim(
        text=AttachmentDocumentContentV2(
            slot="finding", title="Inspection result", body="The pump was checked in May."
        ).claim_text,
        evidence_text="A May report records that the pump was inspected.",
    )
    before = claim.model_dump(), source.evidence.model_dump()

    class TitleRepair:
        def __init__(self):
            self.calls = []
            self.first = None

        def complete(self, request):
            self.calls.append(request)
            data = task_data(request)
            if batch:
                assert len(data["candidates"]) == 2
            response = json.loads(minimum_response(data["review_units"], "fact"))
            title = next(u for u in data["review_units"] if u["path"].endswith(".title"))
            if len(self.calls) == 1:
                next(u for u in response["units"] if u["id"] == title["id"])["evidence"] = []
                self.first = copy.deepcopy(response)
            else:
                assert request.operation == "verification_repair"
                assert prior_data(request) == AlignmentPayload.model_validate(
                    self.first
                ).model_dump(mode="json", exclude_none=True)
                assert data == task_data(self.calls[0])
            return json.dumps(response)

    completion = TitleRepair()
    verifier_type = (
        BatchAttachmentSemanticEntailmentVerifier if batch else AttachmentSemanticEntailmentVerifier
    )
    verifier = verifier_type(
        completion, repair_protocol=True, max_output_tokens=8192, max_input_tokens=20000
    )
    if batch:
        claims = (claim, claim.model_copy(update={"claim_id": "second-independent-candidate"}))
        results = verifier.verify_many(claims, source.evidence)
        assert len(results) == 2 and all(result.outcome == "supported" for result in results)
    else:
        assert verifier.verify(claim, source.evidence).outcome == "supported"
    assert len(completion.calls) == 2
    feedback = (
        completion.calls[1]
        .prompt[len(completion.calls[0].prompt) :]
        .split("PREVIOUS_RESPONSE_JSON", 1)[0]
    )
    assert "U1" in feedback and "evidence" in feedback
    assert before == (claim.model_dump(), source.evidence.model_dump())


@pytest.mark.parametrize("timeout", [False, True])
def test_semantic_rejection_or_provider_timeout_does_not_rewrite_or_protocol_retry(timeout):
    source, claim = _claim(
        text="The pump was checked in June.", evidence_text="The report records a May inspection."
    )
    before = claim.model_dump(), source.evidence.model_dump()

    class Rejected:
        calls = 0

        def complete(self, request):
            self.calls += 1
            if timeout:
                raise TimeoutError("fixture timeout")
            return json.dumps(
                {
                    "units": [
                        {
                            "id": u["id"],
                            "verdict": "unsupported",
                            "reason": "insufficient",
                            "evidence": [],
                            "gap": "June completion is not recorded.",
                        }
                        for u in task_data(request)["review_units"]
                    ]
                }
            )

    completion = Rejected()
    result = AttachmentSemanticEntailmentVerifier(
        completion, repair_protocol=True, max_output_tokens=8192
    ).verify(claim, source.evidence)
    assert result.reason_code == (
        "ATTACHMENT_SEMANTIC_VERIFIER_TIMEOUT" if timeout else "ATTACHMENT_SEMANTIC_NOT_ENTAILED"
    )
    assert completion.calls == 1
    assert before == (claim.model_dump(), source.evidence.model_dump())


@pytest.mark.anyio
@pytest.mark.parametrize("negative_at", ["part", "relation"])
@pytest.mark.parametrize("coverage_timeout", ["none", "first_pass", "persistent"])
async def test_local_negative_drives_real_revision_preserves_other_claims_and_delivers(
    tmp_path, negative_at, coverage_timeout
):
    from app.application.delivery.answer_view_projector_v1 import attachment_compatibility_text
    from app.application.analysis.attachment_draft_review import attachment_draft_review
    from app.application.delivery.attachment_full_text_delivery import (
        AttachmentFullTextDeliveryCoordinator,
    )
    from app.application.orchestration.bounded_chat_agent import BoundedChatAgent
    from app.schemas.events import AnswerDeltaEvent, DoneEvent
    from app.tests.test_attachment_request_coverage_runtime import (
        analyze,
        REF,
        SOURCE,
        UNKNOWN,
        ADVICE,
        NOW,
    )
    from app.tests.test_bounded_chat_agent import Adapter, request as chat_request, setup

    bad_body = "记录要求检查阀门。记录称已完成本期检查。"
    gap = "The admitted record does not establish completed inspection for this period."
    proposal = draft(unknown=True, advice=True)
    original_good = proposal.claims[2]
    changed = original_good.model_copy(
        update={"document": original_good.document.model_copy(update={"body": bad_body})}
    )
    proposal = proposal.model_copy(
        update={"claims": (*proposal.claims[:2], changed, *proposal.claims[3:])}
    )
    query = "说明当前执行状态；列出待确认资料；给出后续建议。"
    chat = chat_request(attachment_refs=[REF]).model_copy(update={"message": query})
    store, run_id = setup(tmp_path, chat)
    adapter = Adapter(
        [
            ("read_attachment", {"attachment_ref": REF}),
            ("submit_attachment_analysis", {"draft": proposal.model_dump(mode="json")}),
            (
                "revise_attachment_analysis",
                {
                    "revisions": [
                        {
                            "candidate_index": 2,
                            "document": original_good.document.model_dump(mode="json"),
                        }
                    ]
                },
            ),
        ]
    )

    class LocalNegative(Completion):
        def complete(self, request):
            response = json.loads(super().complete(request))
            data = task_data(request)
            if data.get("task") == "request_coverage":
                if (
                    coverage_timeout == "persistent"
                    or coverage_timeout == "first_pass"
                    and not seen
                ):
                    raise TimeoutError(
                        "A single provider invocation timed out; the agent deadline remains active."
                    )
                return json.dumps(response, ensure_ascii=False)
            candidates = data.get("candidates", [{"id": "single", "claim": data.get("claim")}])
            for candidate in candidates:
                if candidate["claim"]["content"].get("body") != bad_body:
                    continue
                unit = next(
                    u
                    for u in data["review_units"]
                    if u.get("candidate_id", "single") == candidate["id"]
                    and "已完成本期检查" in u["text"]
                )
                decision = next(u for u in response["units"] if u["id"] == unit["id"])
                local = (
                    decision["parts"][0]
                    if negative_at == "part"
                    else next(r for r in decision["relations"] if r["relation"] == "time_scope")
                )
                local.update(verdict="unsupported", reason="insufficient", evidence=[], gap=gap)
                assert (
                    decision["verdict"] == "supported"
                )  # Headline cannot override its local rejection.
            return json.dumps(response, ensure_ascii=False)

    seen, reviews, deliveries = [], [], []

    async def delegate(req, **kwargs):
        candidate = kwargs["attachment_analysis_draft"]
        artifact, completion, controlled = analyze(candidate, LocalNegative(), handoff(query))
        seen.append((candidate, artifact, completion))
        review = attachment_draft_review(candidate, artifact, controlled.evidence)
        if review is not None:
            reviews.append(review)
            kwargs["attachment_draft_review_consumer"](review)
        delivered = AttachmentFullTextDeliveryCoordinator().deliver(
            controlled.evidence,
            artifact,
            locale="zh-CN",
            timezone="Asia/Shanghai",
            observed_at=NOW + timedelta(seconds=4),
        )
        deliveries.append(delivered)
        kwargs["delivery_view_consumer"](delivered.answer_view)
        yield AnswerDeltaEvent(content=attachment_compatibility_text(delivered.answer_view))
        yield DoneEvent(request_id="req-1", latency_ms=1)

    source = NS(
        source_id=REF,
        text=SOURCE,
        content_sha256="b" * 64,
        text_sha256=hashlib.sha256(SOURCE.encode()).hexdigest(),
        source_version="1",
    )
    agent = BoundedChatAgent(
        store=store,
        run_id=run_id,
        guard=lambda: [],
        query=None,
        read_sources=lambda: [source],
        bind_sources=lambda _: None,
    )
    events = [
        event
        async for event in agent.stream(
            chat,
            runtime=NS(resolve=lambda *args: adapter),
            sources=None,
            legacy=delegate,
            request_id_override="req-1",
        )
    ]
    assert len(seen) == 2 and len(reviews) == 1
    assert len(reviews[0].rejected_documents) == 1
    assert (
        reviews[0].missing_requirements == ()
    )  # A timeout cannot manufacture a missing or unknown answer.
    assert reviews[0].rejected_documents[0].candidate_index == 2
    assert gap in reviews[0].rejected_documents[0].unsupported_summary
    feedback = json.loads(
        [m for m in adapter.inputs[-1]["messages"] if m["role"] == "tool"][-1]["content"]
    )
    assert gap in json.dumps(feedback)
    assert seen[1][0].claims[2] == original_good
    for index in (0, 1, 3, 4):
        assert seen[1][0].claims[index] == proposal.claims[index]
    assert any(
        c.reason_code == "ATTACHMENT_SEMANTIC_NOT_ENTAILED"
        for c in seen[0][1].snapshot_result.snapshot.rejected_claims
    )
    assert not seen[1][1].snapshot_result.snapshot.rejected_claims
    assert all(
        call.operation != "verification_repair"
        for _, _, completion in seen
        for call, _ in completion.calls
    )
    if coverage_timeout == "persistent":
        assert deliveries[-1].answer_view.status == "partial"
        assert seen[-1][1].request_coverage.failure_code == "ATTACHMENT_SEMANTIC_VERIFIER_TIMEOUT"
        assert not seen[-1][1].request_coverage.items
    else:
        assert deliveries[-1].answer_view.status == "ready"
    answer = "".join(e.content for e in events if e.type == "answer_delta")
    assert UNKNOWN in answer and ADVICE in answer and "已完成本期检查" not in answer
    assert not any(e.type == "error" for e in events)


@pytest.mark.parametrize("case", ["S02_added_period", "R46_actual_added_future"])
def test_saved_positive_without_parts_is_protocol_failure_not_semantic_fix(case):
    from app.tests.test_attachment_semantic_entailment_verifier import QueueCompletion

    run = Path(__file__).resolve().parents[4] / "tests/dsh_comparison_runtime/seams51-repair"
    records = [
        json.loads(x) for x in (run / (case + ".jsonl")).read_text(encoding="utf-8").splitlines()
    ]
    raw = next(r["raw_public_response"] for r in records if r["status"] == "call_returned")
    old = json.loads(raw)
    assert all(u["verdict"] == "supported" and "parts" not in u for u in old["units"])
    wire = next(
        json.loads(x)
        for x in (run / "model-wire.jsonl").read_text(encoding="utf-8").splitlines()
        if json.loads(x)["request_id"] == records[0]["request_id"]
    )
    payload = json.loads(
        wire["request"]["messages"][-1]["content"]
        .split("VERIFICATION_DATA_START\n", 1)[1]
        .split("\nVERIFICATION_DATA_END", 1)[0]
    )
    assert len(payload["evidence"]) == 1
    text = (
        json.dumps(
            payload["claim"]["content"], ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        if "content" in payload["claim"]
        else payload["claim"]["text"]
    )
    evidence = "".join(q["text"] for q in payload["evidence"][0]["quotes"])
    source, claim = _claim(text=text, evidence_text=evidence)
    claim = claim.model_copy(update={"statement_kind": payload["claim"]["statement_kind"]})
    completion = QueueCompletion(raw)
    result = AttachmentSemanticEntailmentVerifier(
        completion, max_input_tokens=20000, max_output_tokens=16384
    ).verify(claim, source.evidence)
    assert result.reason_code == "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID"
    assert result.outcome == "unsupported" and result.unsupported_summary is None
    assert len(completion.requests) == 1
    replayed = task_data(completion.requests[0])
    assert [(u["id"], u["path"], u["text"]) for u in replayed["review_units"]] == [
        (u["id"], u["path"], u["text"]) for u in payload["review_units"]
    ]
    assert "".join(q["text"] for q in replayed["evidence"][0]["quotes"]) == evidence
    assert completion.responses == []


@pytest.mark.parametrize("batch", [False, True])
def test_saved_s04_relation_object_gets_actual_schema_on_existing_repair(batch):
    run = Path(__file__).resolve().parents[4] / "tests/dsh_comparison_runtime/seams52-fixed"
    rows = [
        json.loads(x)
        for x in (run / "S04_explicit_new_proposal.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    original = json.loads(
        next(r["raw_public_response"] for r in rows if r["status"] == "call_returned")
    )
    wire = next(
        json.loads(x)
        for x in (run / "model-wire.jsonl").read_text(encoding="utf-8").splitlines()
        if json.loads(x)["request_id"] == rows[0]["request_id"]
    )
    frozen = json.loads(
        wire["request"]["messages"][-1]["content"]
        .split("VERIFICATION_DATA_START\n", 1)[1]
        .split("\nVERIFICATION_DATA_END", 1)[0]
    )
    source, claim = _claim(
        text=frozen["claim"]["text"],
        evidence_text="".join(q["text"] for q in frozen["evidence"][0]["quotes"]),
    )
    claim = claim.model_copy(
        update={
            "statement_kind": "recommendation",
            "verification_mode": "premise_bound_interpretation",
        }
    )
    before = claim.model_dump(), source.evidence.model_dump()

    class ShapeRepair:
        def __init__(self):
            self.calls = []
            self.first = None

        def complete(self, request):
            self.calls.append(request)
            data = task_data(request)
            if len(self.calls) == 1:
                response = copy.deepcopy(original)
                if batch:
                    assert len(data["candidates"]) == 2
                    response["units"] = [
                        {**copy.deepcopy(unit), "id": c["id"] + "." + unit["id"]}
                        for c in data["candidates"]
                        for unit in original["units"]
                    ]
                self.first = copy.deepcopy(response)
            else:
                assert request.operation == "verification_repair"
                assert (
                    prior_data(request) == self.first
                )  # Invalid public JSON is preserved, not normalized away.
                encoded = request.prompt.split("\nRESPONSE_SCHEMA_JSON\n", 1)[1].split(
                    "\nEND_RESPONSE_SCHEMA_JSON", 1
                )[0]
                schema = json.loads(encoded)
                expected_schema = AlignmentPayload.model_json_schema()
                expected_schema["properties"].pop("outcome")
                if not any(
                    u.get("review_role") == "proposed_recipient_with_embedded_facts"
                    for u in data["review_units"]
                ):
                    expected_schema["$defs"]["_PartDecision"]["properties"].pop("part_role")
                assert schema == expected_schema
                assert "outcome" not in schema["properties"]
                assert (
                    schema["$defs"]["_UnitDecision"]["properties"]["relations"]["type"] == "array"
                )
                assert set(
                    schema["$defs"]["_RelationDecision"]["properties"]["relation"]["enum"]
                ) == {"action_object", "time_scope", "polarity_condition"}
                assert task_data(self.calls[0]) == data
                response = json.loads(minimum_response(data["review_units"], "recommendation"))
            return json.dumps(response, ensure_ascii=False)

    completion = ShapeRepair()
    verifier_type = (
        BatchAttachmentSemanticEntailmentVerifier if batch else AttachmentSemanticEntailmentVerifier
    )
    verifier = verifier_type(
        completion, repair_protocol=True, max_input_tokens=30000, max_output_tokens=16384
    )
    if batch:
        results = verifier.verify_many(
            (claim, claim.model_copy(update={"claim_id": "second-advice"})), source.evidence
        )
        assert len(results) == 2 and all(r.outcome == "supported" for r in results)
    else:
        assert verifier.verify(claim, source.evidence).outcome == "supported"
    assert len(completion.calls) == 2
    assert before == (claim.model_dump(), source.evidence.model_dump())
