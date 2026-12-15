"""Actual request/Evidence/Analysis/recovery/Delivery seams; model verdicts are scripted."""

import hashlib
import json
from datetime import timedelta
from types import SimpleNamespace as NS

import pytest

from app.tests.retained_replay import retained_replay_text
from app.application.analysis.analysis_handoff_service import AnalysisHandoffServiceV2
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
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.domain.agent_run.analysis_handoff import AnalysisHandoffRequestV2
from app.domain.agent_run.attachment_analysis_draft import AttachmentAnalysisDraftV1
from app.domain.agent_run.attachment_request_coverage import request_coverage_units
from app.domain.network_policy.errors import EgressPolicyDenied
from app.tests.test_attachment_execution_evidence_contract import _payload
from app.tests.test_attachment_full_text_analysis import _request, NOW

REF = "att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
SOURCE = "记录要求检查阀门。记录未记载本期检查结果。"
UNKNOWN = "按已读记录无法确认本期是否检查，需要补充本期检查记录。"
ADVICE = "建议核对本期检查记录。"


def covered_comparisons(claim_id, text, *, unknown=False):
    """Scripted wire decisions only; no assertion about a real model's accuracy."""
    return [
        {
            "aspect": aspect,
            "outcome": ("unknown" if unknown else "matched")
            if aspect == "operation"
            else "not_applicable",
            "answer_quotes": [{"claim_id": claim_id, "text": text}]
            if aspect == "operation"
            else [],
            "reason": "受控回包：对应候选实际内容。"
            if aspect == "operation"
            else "本例未单独限定此项。",
        }
        for aspect in ("object", "operation", "time", "output", "condition")
    ]


def handoff(query="说明当前执行状态；列出待确认资料；给出后续建议。", *, source=SOURCE):
    payload = _payload()
    excerpt = payload.excerpts[0].model_copy(
        update={
            "text": source,
            "char_end": len(source),
            "content_hash": hashlib.sha256(source.encode()).hexdigest(),
        }
    )
    base = _request(payload=payload.model_copy(update={"excerpts": (excerpt,)}))
    directive = base.directive.model_copy(update={"resolved_query": query})
    return AnalysisHandoffRequestV2.create(
        **{
            **base.model_dump(exclude={"schema_version", "content_hash"}),
            "directive": directive,
            "directive_decision": base.directive_decision.model_copy(
                update={"directive_ref": directive.to_ref()}
            ),
        }
    )


def draft(*, unknown=False, advice=False):
    docs = [
        {"slot": "conclusion", "body": "资料描述检查安排。"},
        {"slot": "overview", "body": "资料包括检查要求。"},
        {"slot": "finding", "title": "检查要求", "body": "记录要求检查阀门。"},
    ]
    if unknown:
        docs.append({"slot": "finding", "title": "待确认", "body": UNKNOWN})
    if advice:
        docs.append({"slot": "recommendation", "audience": "读者", "body": ADVICE})
    return AttachmentAnalysisDraftV1.model_validate(
        {"claims": [{"source_refs": [REF], "document": doc} for doc in docs]}
    )


class Completion:
    def __init__(self, *, reject_advice=False, failure=None, misleading_positive=False):
        self.calls = []
        self.reject_advice = reject_advice
        self.failure = failure
        self.misleading_positive = misleading_positive

    def complete(self, request):
        data = json.loads(
            request.prompt.split("VERIFICATION_DATA_START\n")[1].split("\nVERIFICATION_DATA_END")[0]
        )
        self.calls.append((request, data))
        if data.get("task") == "request_coverage":
            assert "json" in request.prompt.lower(), (
                "Provider JSON mode requires an explicit JSON instruction."
            )
            if self.failure:
                if isinstance(self.failure, Exception):
                    raise self.failure
                return self.failure
            by_body = {c["content"].get("body"): c["id"] for c in data["candidates"]}
            units = []
            for unit in data["request_units"]:
                body = ADVICE if "建议" in unit["text"] else UNKNOWN
                present = body in by_body
                units.append(
                    {
                        "id": unit["id"],
                        "completion": "answered" if present else "unanswered",
                        "information_state": (
                            "determinate" if body == ADVICE else "bounded_unknown"
                        )
                        if present
                        else "not_assessed",
                        "claims": [by_body[body]] if present else [],
                        "explanation": "已明确未知和需要补充的检查记录。"
                        if present
                        else "未提供该要求对应的实质内容。",
                    }
                )
                if present:
                    units[-1]["comparisons"] = covered_comparisons(
                        by_body[body], body, unknown=body == UNKNOWN
                    )
                    if body == UNKNOWN:
                        units[-1].update(
                            uncertainty={
                                "claim_id": by_body[body],
                                "text": "按已读记录无法确认本期是否检查",
                            },
                            resolution={"claim_id": by_body[body], "text": "需要补充本期检查记录"},
                        )
                elif self.misleading_positive:
                    comparisons = covered_comparisons(
                        data["candidates"][0]["id"], data["candidates"][0]["content"]["body"]
                    )
                    comparisons[1].update(
                        outcome="missing",
                        reason="已读证据可支持有依据的未知，但候选没有回答状态及所需记录。",
                    )
                    units[-1].update(
                        completion="answered",
                        information_state="determinate",
                        claims=[data["candidates"][0]["id"]],
                        comparisons=comparisons,
                    )
            return json.dumps({"units": units}, ensure_ascii=False)
        candidates = data.get("candidates", [{"id": "single", "claim": data.get("claim")}])
        values = []
        for candidate in candidates:
            cid = candidate["id"]
            local = [u for u in data["review_units"] if u.get("candidate_id", "single") == cid]
            receipt = json.loads(minimum_response(local, candidate["claim"]["statement_kind"]))[
                "units"
            ]
            if self.reject_advice and candidate["claim"]["content"].get("body") == ADVICE:
                receipt[0].update(
                    verdict="unsupported",
                    reason="irrelevant_proposal",
                    gap="该建议与本次要求不相关。",
                )
            values.extend(receipt)
        return json.dumps({"units": values}, ensure_ascii=False)


@pytest.mark.parametrize(
    "source,query,answer",
    [
        (
            "上季度北区校舍完成检测。资料没有本季度记录。",
            "说明本季度北区校舍的检测状态",
            "上季度北区校舍已完成检测。",
        ),
        (
            "2024年仓库甲完成盘点。本记录截止2024年。",
            "说明2025年仓库甲的盘点状态",
            "2024年仓库甲完成了盘点。",
        ),
    ],
)
def test_partial_scope_match_overrides_overall_positive_and_drives_existing_revision(
    source, query, answer
):
    proposal = draft().model_copy(
        update={
            "claims": tuple(
                c.model_copy(update={"document": c.document.model_copy(update={"body": answer})})
                for c in draft().claims
            )
        }
    )

    class Partial(Completion):
        def complete(self, invocation):
            data = json.loads(
                invocation.prompt.split("VERIFICATION_DATA_START\n")[1].split(
                    "\nVERIFICATION_DATA_END"
                )[0]
            )
            if data.get("task") != "request_coverage":
                return super().complete(invocation)
            cid = data["candidates"][0]["id"]
            comparisons = covered_comparisons(cid, answer)
            comparisons[2].update(
                outcome="missing",
                reason="候选只提供历史记录，未回答要求时段的状态；应补充有依据的未知和所需资料。",
            )
            return json.dumps(
                {
                    "units": [
                        {
                            "id": "R1",
                            "completion": "answered",
                            "information_state": "determinate",
                            "claims": [cid],
                            "comparisons": comparisons,
                        }
                    ]
                },
                ensure_ascii=False,
            )

    artifact, _, request = analyze(proposal, Partial(), handoff(query, source=source))
    assert artifact.request_coverage.items[0].completion == "partial"
    assert artifact.request_coverage.failure_code is None
    review = attachment_draft_review(proposal, artifact, request.evidence)
    assert review.missing_requirements[0].requirement == query
    assert len(review.coverage_document_indices) == 1
    covered_claim_id = artifact.request_coverage.items[0].claim_ids[0]
    covered_claim = next(
        c
        for c in artifact.snapshot_result.snapshot.verified_claims
        if c.claim_id == covered_claim_id
    )
    editable = proposal.claims[review.coverage_document_indices[0]]
    assert editable.document.claim_text == covered_claim.text
    assert (
        editable.document.slot == "conclusion"
    )  # Current candidates retain the original draft order.
    assert (
        not review.rejected_documents
    )  # True history is preserved; it did not answer this request.


def test_historical_raw_positive_receipt_is_not_a_v2_completion_or_semantic_rejection():
    from pathlib import Path

    wire = json.loads(
        retained_replay_text(
            Path(__file__).resolve().parents[4]
            / "tests/dsh_comparison_runtime/controlled-high-fixed/model-wire.jsonl"
        ).splitlines()[0]
    )
    raw = wire["response"]["choices"][0]["message"]["content"]
    data = json.loads(
        wire["request"]["messages"][0]["content"]
        .split("VERIFICATION_DATA_START\n")[1]
        .split("\nVERIFICATION_DATA_END")[0]
    )
    proposal = AttachmentAnalysisDraftV1.model_validate(
        {"claims": [{"source_refs": [REF], "document": c["content"]} for c in data["candidates"]]}
    )
    artifact, _, request = analyze(
        proposal,
        Completion(failure=raw),
        handoff(data["request"], source=data["evidence"][0]["text"]),
    )
    assert artifact.request_coverage.failure_code == "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID"
    assert not artifact.request_coverage.items
    assert attachment_draft_review(proposal, artifact, request.evidence) is None


@pytest.mark.parametrize("historical", [False, True], ids=["synthetic", "replay"])
def test_frozen_checker_records_model_headline_separately_from_program_decision(
    tmp_path, monkeypatch, historical
):
    from pathlib import Path

    root = Path(__file__).resolve().parents[4]
    monkeypatch.syspath_prepend(str(root / "tests/agent_acceptance"))
    from controlled_high_case_check import check_case

    case_id = "C01_missing_status_and_needed_information"
    if historical:
        original = retained_replay_text(
            root / f"tests/dsh_comparison_runtime/controlled-high-fixed/{case_id}.jsonl"
        )
    else:
        monkeypatch.setattr("controlled_high_case_check.FIXTURES", tmp_path)
        expected = {"id": case_id, "required_answered": ["R1"], "required_unfulfilled": ["R2"]}
        (tmp_path / "coverage-expected.json").write_text(
            json.dumps({"cases": [expected]}), encoding="utf-8"
        )
        units = [{"id": key, "status": "answered"} for key in ("R1", "R2")]
        items = [{"requirement_id": unit["id"], "status": unit["status"]} for unit in units]
        original = "\n".join(
            json.dumps(row)
            for row in [
                {"status": "call_returned", "raw_public_response": json.dumps({"units": units})},
                {"status": "completed", "decision": {"items": items}},
            ]
        )
    path = tmp_path / (case_id + ".jsonl")
    path.write_text(original, encoding="utf-8")
    assert check_case(tmp_path, case_id)[0] is False
    records = [json.loads(line) for line in original.splitlines()]
    # This is a controlled projection test, not a changed real-run record or frozen expected answer.
    records[-1]["decision"]["items"][1]["status"] = "unfulfilled"
    path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in records), encoding="utf-8"
    )
    passed, _, _, actual = check_case(tmp_path, case_id)
    assert passed
    assert actual["program_statuses"]["R2"] == "unfulfilled"
    assert actual["model_statuses"]["R2"] == "answered"


@pytest.mark.parametrize("call_index", [0, 1])
def test_controlled_v3_projection_of_seams49_preserves_missing_and_blank_optional_explanation(
    call_index,
):
    from pathlib import Path

    root = Path(__file__).resolve().parents[4]
    wire = [
        json.loads(line)
        for line in retained_replay_text(
            root / "tests/dsh_comparison_runtime/seams49-fixed/model-wire.jsonl"
        ).splitlines()
    ][call_index]
    data = json.loads(
        wire["request"]["messages"][0]["content"]
        .split("VERIFICATION_DATA_START\n")[1]
        .split("\nVERIFICATION_DATA_END")[0]
    )
    raw = json.loads(wire["response"]["choices"][0]["message"]["content"])
    # Explicit protocol projection for local regression, not a new model verdict or original replay.
    for unit in raw["units"]:
        status = unit.pop("status")
        assert status in {"answered", "unfulfilled"}
        unit.update(
            completion="answered" if status == "answered" else "unanswered",
            information_state="determinate" if status == "answered" else "not_assessed",
        )
    raw = json.dumps(raw, ensure_ascii=False)
    proposal = AttachmentAnalysisDraftV1.model_validate(
        {"claims": [{"source_refs": [REF], "document": c["content"]} for c in data["candidates"]]}
    )

    artifact, _, req = analyze(
        proposal,
        Completion(failure=raw),
        handoff(data["request"], source=data["evidence"][0]["text"]),
    )
    coverage = artifact.request_coverage
    assert coverage.failure_code is None
    assert {i.requirement_id: (i.completion, i.information_state) for i in coverage.items} == {
        "R1": ("answered", "determinate"),
        "R2": ("unanswered", "not_assessed"),
        "R3": ("unanswered", "not_assessed"),
        "R4": ("answered", "determinate"),
    }
    review = attachment_draft_review(proposal, artifact, req.evidence)
    assert {i.requirement_id for i in review.missing_requirements} == {"R2", "R3"}
    assert not review.rejected_documents


@pytest.mark.parametrize(
    "completion,information_state",
    [("answered", "bounded_unknown"), ("unanswered", "not_assessed"), ("context", "not_assessed")],
)
def test_empty_required_explanation_remains_invalid_with_specific_repair_feedback(
    completion, information_state
):
    request = handoff("说明当前状态")
    analysis_input = AnalysisHandoffServiceV2().prepare(request).analysis_input
    candidates = AttachmentDraftStrategy(draft()).propose(analysis_input)
    calls = []

    class Invalid:
        def complete(self, invocation):
            calls.append(invocation)
            return json.dumps(
                {
                    "units": [
                        {
                            "id": "R1",
                            "completion": completion,
                            "information_state": information_state,
                            "explanation": "",
                        }
                    ]
                }
            )

    receipt = BatchAttachmentSemanticEntailmentVerifier(
        Invalid(), repair_protocol=True, max_output_tokens=4096
    ).review_request_coverage(analysis_input, candidates)
    assert receipt.failure_code == "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID"
    assert len(calls) == 2 and "units.0.explanation: string_too_short" in calls[1].prompt


def test_quote_repair_locates_both_missing_anchors_without_echoing_invented_content():
    request = handoff("说明当前状态")
    analysis_input = AnalysisHandoffServiceV2().prepare(request).analysis_input
    candidates = AttachmentDraftStrategy(draft(unknown=True)).propose(analysis_input)

    class Misquoted(Completion):
        def complete(self, invocation):
            response = json.loads(super().complete(invocation))
            if len(self.calls) == 1:
                response["units"][0]["uncertainty"]["text"] = "invented-boundary-do-not-echo"
                response["units"][0]["resolution"]["text"] = "invented-resolution-do-not-echo"
            return json.dumps(response, ensure_ascii=False)

    completion = Misquoted()
    receipt = BatchAttachmentSemanticEntailmentVerifier(
        completion, repair_protocol=True, max_output_tokens=4096
    ).review_request_coverage(analysis_input, candidates)
    assert receipt.failure_code is None
    assert receipt.items[0].completion == "answered"
    assert receipt.items[0].information_state == "bounded_unknown"
    assert len(completion.calls) == 2
    feedback = (
        completion.calls[1][0]
        .prompt[len(completion.calls[0][0].prompt) :]
        .split("PREVIOUS_RESPONSE_JSON", 1)[0]
    )
    assert "units[R1].uncertainty" in feedback and "units[R1].resolution" in feedback
    assert "invented-boundary" not in feedback and "invented-resolution" not in feedback
    assert completion.calls[0][1] == completion.calls[1][1]


def test_real_seams51_invalid_quotes_remain_rejected_and_get_located_repair_feedback():
    from pathlib import Path

    root = Path(__file__).resolve().parents[4]
    records = [
        json.loads(line)
        for line in retained_replay_text(
            root
            / "tests/dsh_comparison_runtime/seams51-fixed/C01_missing_status_and_needed_information.jsonl"
        ).splitlines()
    ]
    replies = [row["raw_public_response"] for row in records if row["status"] == "call_returned"]
    wire = next(
        json.loads(line)
        for line in retained_replay_text(
            root / "tests/dsh_comparison_runtime/seams51-fixed/model-wire.jsonl"
        ).splitlines()
        if json.loads(line)["request_id"] == records[0]["request_id"]
    )
    data = json.loads(
        wire["request"]["messages"][0]["content"]
        .split("VERIFICATION_DATA_START\n")[1]
        .split("\nVERIFICATION_DATA_END")[0]
    )
    request = handoff(data["request"], source=data["evidence"][0]["text"])
    analysis_input = AnalysisHandoffServiceV2().prepare(request).analysis_input
    proposal = AttachmentAnalysisDraftV1.model_validate(
        {"claims": [{"source_refs": [REF], "document": c["content"]} for c in data["candidates"]]}
    )
    candidates = AttachmentDraftStrategy(proposal).propose(analysis_input)
    calls = []

    class Recorded:
        def complete(self, invocation):
            calls.append(invocation)
            return replies[len(calls) - 1]

    receipt = BatchAttachmentSemanticEntailmentVerifier(
        Recorded(), repair_protocol=True, max_output_tokens=8192
    ).review_request_coverage(analysis_input, candidates)
    assert receipt.failure_code == "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID"
    assert not receipt.items and len(calls) == 2
    assert "units[R2].uncertainty" in calls[1].prompt
    assert "units[R2].resolution" in calls[1].prompt


@pytest.mark.parametrize("bad_quote", ["heading_only", "invented_unknown"])
def test_completion_cannot_be_witnessed_by_heading_or_reviewer_invention(bad_quote):
    proposal = draft(unknown=True, advice=True)

    class Invented(Completion):
        def complete(self, invocation):
            raw = super().complete(invocation)
            if '"task":"request_coverage"' not in invocation.prompt:
                return raw
            value = json.loads(raw)
            unit = value["units"][0]
            if bad_quote == "heading_only":
                unit["comparisons"][1]["answer_quotes"][0]["text"] = "待确认"
            else:
                unit["uncertainty"]["text"] = "来源已穷尽且本期没有发生检查。"
            return json.dumps(value, ensure_ascii=False)

    artifact, _, request = analyze(proposal, Invented())
    assert artifact.request_coverage.failure_code == "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID"
    assert attachment_draft_review(proposal, artifact, request.evidence) is None


def test_existing_directive_constraints_and_read_boundary_reach_coverage_request():
    req = handoff()
    directive = req.directive.model_copy(
        update={"time_scope": "2025-Q3", "requested_output_shapes": ("table",)}
    )
    req = AnalysisHandoffRequestV2.create(
        **{
            **req.model_dump(exclude={"schema_version", "content_hash"}),
            "directive": directive,
            "directive_decision": req.directive_decision.model_copy(
                update={"directive_ref": directive.to_ref()}
            ),
        }
    )
    _, completion, _ = analyze(draft(unknown=True, advice=True), request=req)
    (data,) = [data for _, data in completion.calls if data.get("task") == "request_coverage"]
    assert data["request_context"]["time_scope"] == "2025-Q3"
    assert data["request_context"]["requested_output_shapes"] == ["table"]
    assert data["coverage"][0]["reported_execution_coverage"] == ["complete"]
    assert data["coverage"][0]["reported_source_truncated"] is False


def test_delivery_detects_lost_answer_text_even_if_all_claim_ids_remain():
    from app.application.delivery.answer_view_projector_v1 import DeterministicAnswerViewProjectorV1

    artifact, _, req = analyze(draft(unknown=True, advice=True))

    class LostText:
        def project(self, *args):
            view = DeterministicAnswerViewProjectorV1().project(*args)
            blocks = []
            for block in view.blocks:
                if block.kind == "summary":
                    block = block.model_copy(update={"body": "仅保留标题。"})
                if block.kind == "key_findings":
                    block = block.model_copy(
                        update={
                            "items": tuple(
                                item.model_copy(update={"text": "仅保留标题。"})
                                for item in block.items
                            )
                        }
                    )
                blocks.append(block)
            return view.model_copy(update={"blocks": tuple(blocks)})

    result = AttachmentFullTextDeliveryCoordinator(projector=LostText()).deliver(
        req.evidence,
        artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )
    assert result.failure_code == "ATTACHMENT_DELIVERY_REQUIREMENT_NOT_PRESENTED"
    assert result.answer_view is None


def test_delivery_cannot_borrow_text_from_a_different_finding_with_stale_block_bindings():
    from app.application.delivery.answer_view_projector_v1 import DeterministicAnswerViewProjectorV1

    artifact, _, req = analyze(draft(unknown=True, advice=True))

    class MisboundText:
        def project(self, *args):
            view = DeterministicAnswerViewProjectorV1().project(*args)
            blocks = []
            for block in view.blocks:
                if block.kind == "key_findings":
                    foreign = next(
                        c.claim_id
                        for c in artifact.snapshot_result.snapshot.verified_claims
                        if c.claim_id not in block.binding.claim_ids
                    )
                    block = block.model_copy(
                        update={
                            "items": tuple(
                                item.model_copy(update={"claim_id": foreign})
                                for item in block.items
                            )
                        }
                    )
                blocks.append(block)
            return view.model_copy(update={"blocks": tuple(blocks)})

    result = AttachmentFullTextDeliveryCoordinator(projector=MisboundText()).deliver(
        req.evidence,
        artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )
    assert result.failure_code == "ATTACHMENT_DELIVERY_REQUIREMENT_NOT_PRESENTED"


def analyze(proposal, completion=None, request=None, *, repair_protocol=False):
    request = request or handoff()
    completion = completion or Completion()
    service = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(
            semantic_verifier=BatchAttachmentSemanticEntailmentVerifier(
                completion, max_output_tokens=4096, repair_protocol=repair_protocol
            )
        )
    )
    result = service.analyze(
        request, produced_at=NOW + timedelta(seconds=3), strategy=AttachmentDraftStrategy(proposal)
    )
    assert result.artifact is not None
    return result.artifact, completion, request


@pytest.mark.parametrize("variant", ["missing", "bound", "misbound"])
def test_distributed_record_request_needs_operation_coverage_for_each_row(variant):
    addressed = variant != "missing"
    coverage_calls = []
    claims = [
        {
            "source_refs": [REF],
            "statement_kind": "fact",
            "source_type_column": 2,
            "record_set": {
                "title": "批次登记",
                "columns": ["批次", "登记状态", "来源性质"],
                "rows": [["T-A", "已验收", "原文明确"], ["T-B", "待补单", "原文明确"]],
            },
        }
    ]
    unknown = "T-A的登记仅反映验收，无法确认当前待办，需要补充本期记录。"
    if addressed:
        claims.append({"source_refs": [REF], "document": {"slot": "finding", "body": unknown}})
    proposal = AttachmentAnalysisDraftV1.model_validate({"claims": claims})
    request = handoff(
        "逐批说明当前待处理事项", source="T-A已验收，记录未覆盖其本期待办。T-B待补单。"
    )

    class RowCoverage(Completion):
        def complete(self, invocation):
            data = json.loads(
                invocation.prompt.split("VERIFICATION_DATA_START\n")[1].split(
                    "\nVERIFICATION_DATA_END"
                )[0]
            )
            if data.get("task") != "request_coverage":
                return super().complete(invocation)
            coverage_calls.append(invocation.prompt)
            rows = {
                c["content"]["rows"][0][0]: c["id"]
                for c in data["candidates"]
                if "rows" in c["content"]
            }
            comparisons = covered_comparisons(rows["T-B"], "待补单")
            comparisons[0].update(
                outcome="matched",
                answer_quotes=[{"claim_id": key, "text": name} for name, key in rows.items()],
            )
            unit = {
                "id": "R1",
                "completion": "answered",
                "information_state": "determinate",
                "comparisons": comparisons,
            }
            if addressed:
                key = next(
                    c["id"] for c in data["candidates"] if c["content"].get("body") == unknown
                )
                quote = {"claim_id": key, "text": unknown}
                if variant == "misbound" and len(coverage_calls) == 1:
                    comparisons[3].update(outcome="matched", answer_quotes=[quote])
                else:
                    comparisons[1]["answer_quotes"].append(quote)
                unit.update(
                    information_state="bounded_unknown",
                    explanation="T-A待办未知。",
                    uncertainty={"claim_id": key, "text": "无法确认当前待办"},
                    resolution={"claim_id": key, "text": "需要补充本期记录"},
                )
            return json.dumps({"units": [unit]}, ensure_ascii=False)

    artifact, _, _ = analyze(
        proposal, RowCoverage(), request, repair_protocol=variant == "misbound"
    )
    review = attachment_draft_review(proposal, artifact, request.evidence)
    assert artifact.request_coverage.items[0].completion == ("answered" if addressed else "partial")
    if addressed:
        assert review is None
        if variant == "misbound":
            assert len(coverage_calls) == 2 and "units[R1].operation" in coverage_calls[-1]
    else:
        assert not review.rejected_records
        assert review.coverage_record_coordinates == ((0, 0),)
        assert "T-A" in review.missing_requirements[0].reason
        assert "T-B" not in review.missing_requirements[0].reason


@pytest.mark.parametrize("placement", ["first_row", "every_row", "shared_passage"])
def test_common_condition_feedback_reaches_only_affected_rows_or_accepts_shared_prose(placement):
    condition = "接收前须书面确认，错过窗口重新预约。"
    claims = [
        {
            "source_refs": [REF],
            "statement_kind": "fact",
            "source_type_column": 2,
            "record_set": {
                "title": "交接条件",
                "columns": ["类型", "要求", "来源性质"],
                "rows": [
                    [
                        name,
                        condition if placement == "every_row" or name == "类型一" else "按预约接收",
                        "原文明确",
                    ]
                    for name in ("类型一", "类型二", "类型三")
                ],
            },
        }
    ]
    if placement == "shared_passage":
        claims.append(
            {
                "source_refs": [REF],
                "document": {
                    "slot": "finding",
                    "body": "类型一、类型二、类型三共同适用：" + condition,
                },
            }
        )
    proposal = AttachmentAnalysisDraftV1.model_validate({"claims": claims})
    request = handoff(
        "比较三类的交接条件",
        source="类型一、类型二、类型三均按预约接收。三类共同要求：" + condition,
    )

    class Conditions(Completion):
        def complete(self, invocation):
            data = json.loads(
                invocation.prompt.split("VERIFICATION_DATA_START\n")[1].split(
                    "\nVERIFICATION_DATA_END"
                )[0]
            )
            if data.get("task") != "request_coverage":
                return super().complete(invocation)
            assert "do not assume the first row qualifies the rest" in invocation.prompt
            rows = {
                c["content"]["rows"][0][0]: c["id"]
                for c in data["candidates"]
                if "rows" in c["content"]
            }
            comparisons = covered_comparisons(rows["类型一"], condition)
            missing = placement == "first_row"
            quotes = [
                {"claim_id": key, "text": name}
                for name, key in rows.items()
                if not missing or name != "类型一"
            ]
            if placement == "shared_passage":
                passage = next(c for c in data["candidates"] if c["content"].get("body"))
                quotes = [{"claim_id": passage["id"], "text": passage["content"]["body"]}]
            comparisons[-1].update(
                outcome="missing" if missing else "matched",
                answer_quotes=quotes,
                reason="类型二、类型三未明确保留书面确认与重新预约的共同条件。"
                if missing
                else "共同条件适用范围完整。",
            )
            return json.dumps(
                {
                    "units": [
                        {
                            "id": "R1",
                            "completion": "answered",
                            "information_state": "determinate",
                            "comparisons": comparisons,
                        }
                    ]
                },
                ensure_ascii=False,
            )

    artifact, _, _ = analyze(proposal, Conditions(), request)
    review = attachment_draft_review(proposal, artifact, request.evidence)
    if placement == "first_row":
        assert review.coverage_record_coordinates == ((0, 1), (0, 2))
        assert not review.rejected_records
        assert artifact.request_coverage.items[0].completion == "partial"
    else:
        assert review is None
    # Controlled semantic receipt proves wiring and retention, not real model accuracy.


@pytest.mark.parametrize(
    "has_answer, unread, expected",
    [(True, False, "ready"), (False, False, "partial"), (True, True, "not_ready")],
)
def test_citation_subset_grades_the_answer_and_source_coverage(has_answer, unread, expected):
    payload = _payload()
    first = payload.excerpts[0]
    second = first.model_copy(
        update={
            "chunk_id": "other-chunk",
            "segment_id": "other-segment",
            "text": "附录。",
            "content_hash": hashlib.sha256("附录。".encode()).hexdigest(),
        }
    )
    request = _request(
        payload=payload.model_copy(
            update={
                "excerpts": (first, second),
                "processed_chunks": 2,
                "total_chunks": 2 + int(unread),
                "unprocessed_chunks": int(unread),
            }
        )
    )
    proposal = draft(unknown=has_answer)
    proposal = proposal.model_copy(
        update={
            "claims": tuple(
                c.model_copy(update={"source_chunk_ids": (first.chunk_id,)})
                for c in proposal.claims
            )
        }
    )
    if unread:
        analysis = AttachmentFullTextAnalysisCoordinator().analyze(
            request,
            produced_at=NOW + timedelta(seconds=3),
            strategy=AttachmentDraftStrategy(proposal),
        )
        assert analysis.outcome == expected and analysis.artifact is None
        return
    artifact, _, _ = analyze(proposal, request=request)
    result = AttachmentFullTextDeliveryCoordinator().deliver(
        request.evidence,
        artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )
    assert result.answer_view is not None, result.reason_codes
    assert result.answer_view.status == expected
    assert result.answer_view.citations
    if expected == "ready":
        assert result.outcome == "delivered"
        assert any(
            b.kind == "limitations" and b.label == "引用说明" for b in result.answer_view.blocks
        )
        notes = [
            item for b in result.answer_view.blocks if b.kind == "limitations" for item in b.items
        ]
        assert any(
            item.code == "ATTACHMENT_CITATION_SCOPE_INFO" and item.severity == "info"
            for item in notes
        )


def test_missing_requests_are_reported_even_with_advice_slot_and_verified_facts():
    proposal = draft(advice=True)
    artifact, completion, request = analyze(proposal)
    verified = {c.claim_id for c in artifact.snapshot_result.snapshot.verified_claims}
    gaps = artifact.request_coverage.missing(verified)
    assert [gap.requirement_id for gap in gaps] == ["R1", "R2"]
    review = attachment_draft_review(proposal, artifact, request.evidence)
    assert len(review.missing_requirements) == 2 and not review.rejected_documents
    assert review.allowed_source_refs == (REF,)
    assert artifact.analysis_output.outcome == "deliverable_with_limitations"
    assert sum(call[1].get("task") == "request_coverage" for call in completion.calls) == 1
    (coverage_input,) = [
        data for _, data in completion.calls if data.get("task") == "request_coverage"
    ]
    assert all(c["content"].get("body") != SOURCE for c in coverage_input["candidates"])
    assert coverage_input["evidence"][0]["text"] == SOURCE
    assert all(c["evidence_ids"] for c in coverage_input["candidates"])


def test_grounded_unknown_with_specific_information_needed_can_cover_request():
    proposal = draft(unknown=True, advice=True)
    artifact, _, request = analyze(proposal)
    assert not artifact.request_coverage.missing(
        {c.claim_id for c in artifact.snapshot_result.snapshot.verified_claims}
    )
    assert attachment_draft_review(proposal, artifact, request.evidence) is None
    delivered = AttachmentFullTextDeliveryCoordinator().deliver(
        request.evidence,
        artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )
    assert delivered.answer_view is not None
    assert UNKNOWN in delivered.answer_view.model_dump_json()


def test_answered_unknown_does_not_become_determinate_when_constraints_match():
    class MatchedUnknown(Completion):
        def complete(self, invocation):
            raw = super().complete(invocation)
            if '"task":"request_coverage"' not in invocation.prompt:
                return raw
            value = json.loads(raw)
            for unit in value["units"]:
                for comparison in unit.get("comparisons", []):
                    if comparison["outcome"] == "unknown":
                        comparison["outcome"] = "matched"
            return json.dumps(value, ensure_ascii=False)

    artifact, _, req = analyze(draft(unknown=True, advice=True), MatchedUnknown())
    item = artifact.request_coverage.items[0]
    assert (item.completion, item.information_state) == ("answered", "bounded_unknown")
    assert item.uncertainty.text in UNKNOWN and item.resolution.text in UNKNOWN
    assert not artifact.request_coverage.missing(
        {c.claim_id for c in artifact.snapshot_result.snapshot.verified_claims}
    )
    delivered = AttachmentFullTextDeliveryCoordinator().deliver(
        req.evidence,
        artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )
    assert UNKNOWN in delivered.answer_view.model_dump_json()


@pytest.mark.anyio
async def test_removed_claim_reopens_coverage_and_delivers_scoped_unknown(tmp_path):
    from app.application.delivery.answer_view_projector_v1 import attachment_compatibility_text
    from app.schemas.events import AnswerDeltaEvent, DoneEvent
    from app.tests.test_bounded_chat_agent import request as chat_request, run_agent

    question = "说明当前执行状态。"
    rejected = "本期已完成检查。"
    initial = draft()
    extra = {
        "source_refs": [REF],
        "document": {"slot": "finding", "title": "本期检查", "body": rejected},
    }
    initial = AttachmentAnalysisDraftV1.model_validate(
        {"claims": [*(claim.model_dump(mode="json") for claim in initial.claims), extra]}
    )
    source_request = handoff(question)

    class StatusCompletion(Completion):
        def complete(self, invocation):
            prompt = json.loads(
                invocation.prompt.split("VERIFICATION_DATA_START\n")[1].split(
                    "\nVERIFICATION_DATA_END"
                )[0]
            )
            response = json.loads(super().complete(invocation))
            if prompt.get("task") == "request_coverage":
                for item in prompt["candidates"]:
                    if item["content"].get("body") == rejected:
                        response["units"][0].update(
                            completion="answered",
                            information_state="determinate",
                            claims=[item["id"]],
                            comparisons=covered_comparisons(item["id"], rejected),
                        )
            else:
                candidates = prompt.get(
                    "candidates", [{"id": "single", "claim": prompt.get("claim")}]
                )
                bad_ids = {
                    item["id"]
                    for item in candidates
                    if item["claim"]["content"].get("body") == rejected
                }
                for unit, decision in zip(prompt["review_units"], response["units"], strict=True):
                    if unit.get("candidate_id", "single") in bad_ids:
                        decision.update(
                            verdict="unsupported", reason="insufficient", gap="缺少本期记录。"
                        )
                        decision.pop("parts", None)
                        decision.pop("relations", None)
            return json.dumps(response, ensure_ascii=False)

    reviews, artifacts = [], []

    async def delegate(req, **kwargs):
        candidate = kwargs["attachment_analysis_draft"]
        artifact, _, controlled = analyze(candidate, StatusCompletion(), source_request)
        artifacts.append(artifact)
        review = attachment_draft_review(candidate, artifact, controlled.evidence)
        if review is not None:
            reviews.append(review)
            kwargs["attachment_draft_review_consumer"](review)
        view = (
            AttachmentFullTextDeliveryCoordinator()
            .deliver(
                controlled.evidence,
                artifact,
                locale="zh-CN",
                timezone="Asia/Shanghai",
                observed_at=NOW + timedelta(seconds=4),
            )
            .answer_view
        )
        kwargs["delivery_view_consumer"](view)
        yield AnswerDeltaEvent(content=attachment_compatibility_text(view))
        yield DoneEvent(request_id="req-1", latency_ms=1)

    src = NS(
        source_id=REF,
        text=SOURCE,
        content_sha256="b" * 64,
        text_sha256=hashlib.sha256(SOURCE.encode()).hexdigest(),
        source_version="1",
    )
    extra["document"]["body"] = UNKNOWN
    state, _, events, _ = await run_agent(
        tmp_path,
        [
            ("read_attachment", {"attachment_ref": REF}),
            ("submit_attachment_analysis", {"draft": initial.model_dump(mode="json")}),
            (
                "revise_attachment_analysis",
                {"revisions": [{"candidate_index": 3, "document": None}]},
            ),
            ("revise_attachment_analysis", {"additions": [extra]}),
        ],
        read=lambda: [src],
        delegate=delegate,
        request_id_override="req-1",
        chat_request=chat_request(attachment_refs=[REF]).model_copy(update={"message": question}),
    )
    assert state["error"] is None and state["execution_progress"]["status"] == "completed"
    assert len(reviews) == 2 and reviews[0].rejected_documents[0].candidate_index == 3
    assert (
        not reviews[1].rejected_documents
        and reviews[1].missing_requirements[0].requirement_id == "R1"
    )
    assert reviews[1].requirements[0].candidate_completion == "unanswered"
    assert artifacts[-1].request_coverage.items[0].information_state == "bounded_unknown"
    answer = "\n".join(e.content for e in events if e.type == "answer_delta")
    assert UNKNOWN in answer and "记录要求检查阀门" in answer and rejected not in answer


def test_saved_c02_status_only_response_cannot_silently_supply_v3_certainty():
    from pathlib import Path

    root = Path(__file__).resolve().parents[4]
    records = [
        json.loads(line)
        for line in retained_replay_text(
            root / "tests/dsh_comparison_runtime/seams50-fixed/model-wire.jsonl"
        ).splitlines()
    ]
    wire = records[1]
    data = json.loads(
        wire["request"]["messages"][0]["content"]
        .split("VERIFICATION_DATA_START\n")[1]
        .split("\nVERIFICATION_DATA_END")[0]
    )
    raw = wire["response"]["choices"][0]["message"]["content"]
    assert json.loads(raw)["units"][1]["status"] == "answered"
    proposal = AttachmentAnalysisDraftV1.model_validate(
        {"claims": [{"source_refs": [REF], "document": c["content"]} for c in data["candidates"]]}
    )

    class QuotedCompletion(Completion):
        def complete(self, invocation):
            response = super().complete(invocation)
            payload = self.calls[-1][1]
            if payload.get("task") == "request_coverage":
                return response
            units = {unit["id"] for unit in payload["review_units"] if "材料未记载" in unit["text"]}
            if not units:
                return response
            quote_id = next(
                quote["id"]
                for entry in payload["evidence"]
                for quote in entry["quotes"]
                if "材料未记载6月及以后的安排或执行情况" in quote["text"]
            )
            receipt = json.loads(response)
            for unit in receipt["units"]:
                if unit["id"] in units:
                    for assessment in (unit, *unit["parts"], *unit["relations"]):
                        assessment["evidence"] = [quote_id]
            return json.dumps(receipt, ensure_ascii=False)

    artifact, _, req = analyze(
        proposal,
        QuotedCompletion(failure=raw),
        handoff(data["request"], source=data["evidence"][0]["text"]),
    )
    assert artifact.request_coverage.failure_code == "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID"
    assert not artifact.request_coverage.items
    assert attachment_draft_review(proposal, artifact, req.evidence) is None


def test_removing_unknown_during_fact_verification_reopens_completion():
    class RejectUnknown(Completion):
        def complete(self, invocation):
            raw = super().complete(invocation)
            data = self.calls[-1][1]
            if data.get("task") == "request_coverage":
                return raw
            value = json.loads(raw)
            for candidate in data.get("candidates", []):
                if candidate["claim"]["content"].get("body") != UNKNOWN:
                    continue
                ids = {
                    u["id"]
                    for u in data["review_units"]
                    if u.get("candidate_id") == candidate["id"]
                }
                for unit in value["units"]:
                    if unit["id"] in ids:
                        unit.update(
                            verdict="unsupported",
                            reason="insufficient",
                            gap="受控证据不支持该未知的范围。",
                        )
            return json.dumps(value, ensure_ascii=False)

    proposal = draft(unknown=True, advice=True)
    artifact, _, req = analyze(proposal, RejectUnknown())
    available = {c.claim_id for c in artifact.snapshot_result.snapshot.verified_claims}
    assert artifact.request_coverage.items[0].completion == "answered"
    assert artifact.request_coverage.items[0].effective_completion(available) == "unanswered"
    assert {g.requirement_id for g in artifact.request_coverage.missing(available)} == {"R1", "R2"}
    assert attachment_draft_review(proposal, artifact, req.evidence).missing_requirements
    delivered = AttachmentFullTextDeliveryCoordinator().deliver(
        req.evidence,
        artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )
    assert UNKNOWN not in delivered.answer_view.model_dump_json()
    assert "未完成请求" in delivered.answer_view.model_dump_json()


def test_requirement_is_lost_when_its_advice_is_removed_by_semantic_verification():
    proposal = draft(unknown=True, advice=True)
    artifact, _, request = analyze(proposal, Completion(reject_advice=True))
    coverage = artifact.request_coverage
    assert all(item.completion == "answered" for item in coverage.items)
    gaps = coverage.missing({c.claim_id for c in artifact.snapshot_result.snapshot.verified_claims})
    assert [gap.requirement_id for gap in gaps] == ["R3"]
    review = attachment_draft_review(proposal, artifact, request.evidence)
    assert len(review.rejected_documents) == 1 and len(review.missing_requirements) == 1
    delivered = AttachmentFullTextDeliveryCoordinator().deliver(
        request.evidence,
        artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )
    assert delivered.answer_view.status == "partial"
    assert "未完成请求" in delivered.answer_view.model_dump_json()


@pytest.mark.parametrize(
    "failure,reason",
    [
        ('{"units":[]}', "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID"),
        (
            '{"units":[{"id":"R1","completion":"answered","information_state":"determinate","claims":["foreign"]}]}',
            "ATTACHMENT_SEMANTIC_VERIFIER_SCOPE_MISMATCH",
        ),
        (TimeoutError("provider timeout"), "ATTACHMENT_SEMANTIC_VERIFIER_TIMEOUT"),
        (RuntimeError("MODEL_PROVIDER_REJECTED"), "ATTACHMENT_SEMANTIC_VERIFIER_PROVIDER_REJECTED"),
    ],
)
def test_coverage_failure_is_technical_not_a_false_missing_content_judgment(failure, reason):
    request = handoff("说明当前执行状态")
    proposal = draft(unknown=True, advice=True)
    artifact, _, _ = analyze(proposal, Completion(failure=failure), request)
    assert artifact.request_coverage.failure_code == reason
    assert not artifact.request_coverage.items
    assert attachment_draft_review(proposal, artifact, request.evidence) is None
    assert (
        "ATTACHMENT_REQUEST_COVERAGE_UNAVAILABLE" in artifact.snapshot_result.snapshot.limitations
    )


def test_coverage_output_budget_fails_before_provider_and_keeps_request_units():
    request = handoff()
    analysis_input = AnalysisHandoffServiceV2().prepare(request).analysis_input
    candidates = AttachmentDraftStrategy(draft()).propose(analysis_input)
    completion = Completion()
    verifier = BatchAttachmentSemanticEntailmentVerifier(completion, max_output_tokens=16)
    receipt = verifier.review_request_coverage(analysis_input, candidates)
    assert receipt.failure_code == "ATTACHMENT_SEMANTIC_VERIFIER_OUTPUT_BUDGET_EXCEEDED"
    assert not completion.calls
    assert (
        "".join(text for _, text in request_coverage_units(request.directive))
        == request.directive.resolved_query
    )


@pytest.mark.parametrize("recovers", [True, False])
def test_coverage_protocol_repair_receives_trusted_detail_and_preserves_missing_content(recovers):
    request = handoff("说明当前执行状态；列出待确认资料。")
    analysis_input = AnalysisHandoffServiceV2().prepare(request).analysis_input
    candidates = AttachmentDraftStrategy(draft()).propose(analysis_input)
    calls = []

    class IncompleteReceipt:
        def complete(self, invocation):
            calls.append(invocation)
            data = json.loads(
                invocation.prompt.split("VERIFICATION_DATA_START\n")[1].split(
                    "\nVERIFICATION_DATA_END"
                )[0]
            )
            units = (
                data["request_units"] if recovers and len(calls) == 2 else data["request_units"][:1]
            )
            return json.dumps(
                {
                    "units": [
                        {
                            "id": unit["id"],
                            "completion": "unanswered",
                            "information_state": "not_assessed",
                            "claims": [],
                            "explanation": "缺少该要求的实质内容。",
                        }
                        for unit in units
                    ]
                },
                ensure_ascii=False,
            )

    result = BatchAttachmentSemanticEntailmentVerifier(
        IncompleteReceipt(), repair_protocol=True, max_output_tokens=2048
    ).review_request_coverage(analysis_input, candidates)
    assert [call.operation for call in calls] == ["verification_reduce", "verification_repair"]
    assert "coverage must assess every request unit exactly once" in calls[1].prompt
    assert "json" in calls[0].prompt.lower()
    assert calls[1].prompt.startswith(calls[0].prompt + "\n\nPrior verification response")
    if recovers:
        assert result.failure_code is None
        assert len(result.missing(set())) == 2  # Protocol repair does not fill business content.
    else:
        assert result.failure_code == "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID"
        assert not result.items


@pytest.mark.parametrize("selector", ["registered_default", "shared_available"])
def test_unresolved_required_dimension_selector_cannot_silently_pass_coverage(selector):
    from app.domain.query_routing.analysis_directive import AnalysisDimensionRequirement

    request = handoff()
    analysis_input = AnalysisHandoffServiceV2().prepare(request).analysis_input
    requirement = AnalysisDimensionRequirement(
        requirement_id="required-dimensions",
        selector=selector,
        template_ref="registered-template" if selector == "registered_default" else None,
    )
    directive = analysis_input.directive.model_copy(
        update={"dimension_requirements": (requirement,)}
    )
    analysis_input = analysis_input.model_copy(update={"directive": directive})
    candidates = AttachmentDraftStrategy(draft()).propose(analysis_input)
    completion = Completion()
    receipt = BatchAttachmentSemanticEntailmentVerifier(completion).review_request_coverage(
        analysis_input, candidates
    )
    assert receipt.failure_code == "ATTACHMENT_REQUEST_COVERAGE_REQUIREMENTS_UNRESOLVED"
    assert not receipt.items and not completion.calls


@pytest.mark.parametrize(
    "failure",
    [
        TimeoutError("provider timeout"),
        RuntimeError("MODEL_PROVIDER_REJECTED"),
        '{"units":[{"id":"R1","completion":"answered","information_state":"determinate","claims":["foreign"]}]}',
    ],
)
def test_coverage_failure_keeps_fatal_boundaries_and_local_timeout_edit_scope(failure):
    proposal = draft(unknown=True, advice=True)
    artifact, _, request = analyze(
        proposal, Completion(failure=failure, reject_advice=True), handoff("给出建议")
    )
    assert artifact.request_coverage.failure_code in {
        "ATTACHMENT_SEMANTIC_VERIFIER_TIMEOUT",
        "ATTACHMENT_SEMANTIC_VERIFIER_SCOPE_MISMATCH",
        "ATTACHMENT_SEMANTIC_VERIFIER_PROVIDER_REJECTED",
    }
    assert any(
        item.reason_code == "ATTACHMENT_SEMANTIC_NOT_ENTAILED"
        for item in artifact.snapshot_result.snapshot.rejected_claims
    )
    review = attachment_draft_review(proposal, artifact, request.evidence)
    if isinstance(failure, TimeoutError):
        # Only the independent semantic rejection authorizes an edit. The
        # missing coverage verdict remains technical, never unknown or complete.
        assert [item.candidate_index for item in review.rejected_documents] == [4]
        assert review.missing_requirements == () and review.coverage_document_indices == ()
        assert not artifact.request_coverage.items
    else:
        assert review is None


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["complete", "decline", "foreign_source"])
async def test_real_loop_fills_missing_content_and_delivers_actual_unknown_and_advice(
    tmp_path, mode
):
    from app.application.delivery.answer_view_projector_v1 import attachment_compatibility_text
    from app.application.orchestration.bounded_chat_agent import BoundedChatAgent
    from app.schemas.events import AnswerDeltaEvent, DoneEvent
    from app.tests.test_bounded_chat_agent import Adapter, request as chat_request, setup

    query = "说明当前执行状态；列出待确认资料；给出后续建议。"
    chat = chat_request(attachment_refs=[REF]).model_copy(update={"message": query})
    store, run_id = setup(tmp_path, chat)
    proposal = draft(advice=True)
    complete = draft(unknown=True, advice=True)
    extra = complete.claims[3].model_dump(mode="json")
    if mode == "foreign_source":
        extra["source_refs"] = ["outside-source"]
    repair = (
        (None, {"content": "无法完成"})
        if mode == "decline"
        else ("revise_attachment_analysis", {"additions": [extra]})
    )
    adapter = Adapter(
        [
            ("read_attachment", {"attachment_ref": REF}),
            ("submit_attachment_analysis", {"draft": proposal.model_dump(mode="json")}),
            repair,
        ]
    )
    seen = []

    async def delegate(req, **kwargs):
        candidate = kwargs["attachment_analysis_draft"]
        artifact, _, controlled_request = analyze(
            candidate, Completion(misleading_positive=True), request=handoff(query)
        )
        seen.append(artifact)
        review = attachment_draft_review(candidate, artifact, controlled_request.evidence)
        if review is not None:
            kwargs["attachment_draft_review_consumer"](review)
        delivered = AttachmentFullTextDeliveryCoordinator().deliver(
            controlled_request.evidence,
            artifact,
            locale="zh-CN",
            timezone="Asia/Shanghai",
            observed_at=NOW + timedelta(seconds=4),
        )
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
    state = store.read(run_id)
    assert len(adapter.inputs) == 3
    feedback = json.loads(
        [m for m in adapter.inputs[-1]["messages"] if m["role"] == "tool"][-1]["content"]
    )
    assert len(feedback["missing_requirements"]) == 2
    assert feedback["allowed_source_refs"] == [REF]
    answer = "".join(event.content for event in events if event.type == "answer_delta")
    if mode == "complete":
        assert len(seen) == 2 and UNKNOWN in answer and ADVICE in answer
        assert "未完成请求" not in answer and state["execution_progress"]["status"] == "completed"
        assert not any(event.type == "error" for event in events)
        assert (
            state["analysis_draft"]["claims"][:3] == proposal.model_dump(mode="json")["claims"][:3]
        )
    elif mode == "decline":
        assert len(seen) == 1 and state["execution_progress"]["status"] == "limited"
        assert "未完成请求" in answer and UNKNOWN not in answer
    else:
        assert len(seen) == 1 and state["error"] == "AGENT_ATTACHMENT_OUT_OF_SCOPE"
        assert any(event.type == "error" for event in events)


@pytest.mark.anyio
@pytest.mark.parametrize("expanded_request", [False, True])
@pytest.mark.parametrize(
    "fact,conclusion,suggestion",
    [
        ("记录要求检查阀门。", "本材料记载阀门检查要求。", "建议保存本次检查记录。"),
        ("课程记录包含朗读练习。", "本材料记载朗读训练内容。", "建议记录每次练习的困难。"),
    ],
)
async def test_optional_slots_still_complete_explicit_request_through_existing_revision(
    tmp_path, expanded_request, fact, conclusion, suggestion
):
    """Optional slots do not mean optional user requirements; model decisions are scripted."""
    from app.application.delivery.answer_view_projector_v1 import attachment_compatibility_text
    from app.application.orchestration.bounded_chat_agent import BoundedChatAgent
    from app.schemas.events import AnswerDeltaEvent, DoneEvent
    from app.tests.test_bounded_chat_agent import Adapter, request as chat_request, setup

    query = "说明核心发现；给出结论；给出补充建议。" if expanded_request else "只说明核心发现。"
    expected = [fact, conclusion, suggestion] if expanded_request else [fact]
    finding = {
        "source_refs": [REF],
        "document": {"slot": "finding", "title": "材料记录", "body": fact},
    }
    additions = [
        {"source_refs": [REF], "document": {"slot": "conclusion", "body": conclusion}},
        {
            "source_refs": [REF],
            "document": {"slot": "recommendation", "audience": "读者", "body": suggestion},
        },
    ]
    proposal = AttachmentAnalysisDraftV1.model_validate({"claims": [finding]})

    class RequestCoverage(Completion):
        def complete(self, invocation):
            data = json.loads(
                invocation.prompt.split("VERIFICATION_DATA_START\n")[1].split(
                    "\nVERIFICATION_DATA_END"
                )[0]
            )
            if data.get("task") != "request_coverage":
                return super().complete(invocation)
            self.calls.append((invocation, data))
            bodies = {c["content"].get("body"): c["id"] for c in data["candidates"]}
            assert len(data["request_units"]) == len(expected)
            units = []
            for unit, text in zip(data["request_units"], expected, strict=True):
                cid = bodies.get(text)
                units.append(
                    {
                        "id": unit["id"],
                        "completion": "answered" if cid else "unanswered",
                        "information_state": "determinate" if cid else "not_assessed",
                        "claims": [cid] if cid else [],
                        "comparisons": covered_comparisons(cid, text) if cid else [],
                        "explanation": "受控核验：实际候选已包含所需内容。"
                        if cid
                        else "候选没有回答这项明确要求。",
                    }
                )
            return json.dumps({"units": units}, ensure_ascii=False)

    chat = chat_request(attachment_refs=[REF]).model_copy(update={"message": query})
    store, run_id = setup(tmp_path, chat)
    turns = [
        ("read_attachment", {"attachment_ref": REF}),
        ("submit_attachment_analysis", {"draft": proposal.model_dump(mode="json")}),
    ]
    if expanded_request:
        turns.append(("revise_attachment_analysis", {"additions": additions}))
    adapter = Adapter(turns)
    reviews, artifacts, views = [], [], []

    async def delegate(req, **kwargs):
        candidate = kwargs["attachment_analysis_draft"]
        artifact, _, controlled = analyze(candidate, RequestCoverage(), handoff(query, source=fact))
        artifacts.append(artifact)
        review = attachment_draft_review(candidate, artifact, controlled.evidence)
        reviews.append(review)
        if review is not None:
            kwargs["attachment_draft_review_consumer"](review)
        delivered = AttachmentFullTextDeliveryCoordinator().deliver(
            controlled.evidence,
            artifact,
            locale="zh-CN",
            timezone="Asia/Shanghai",
            observed_at=NOW + timedelta(seconds=4),
        )
        assert delivered.answer_view is not None
        views.append(delivered.answer_view)
        kwargs["delivery_view_consumer"](delivered.answer_view)
        yield AnswerDeltaEvent(content=attachment_compatibility_text(delivered.answer_view))
        yield DoneEvent(request_id="req-1", latency_ms=1)

    source = NS(
        source_id=REF,
        text=fact,
        content_sha256="b" * 64,
        text_sha256=hashlib.sha256(fact.encode()).hexdigest(),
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
    assert not any(event.type == "error" for event in events)
    answer = "".join(event.content for event in events if event.type == "answer_delta")
    assert all(text in answer for text in expected)
    assert "未完成请求" not in answer
    assert views[-1].status == "ready" and reviews[-1] is None
    assert len(adapter.inputs) == (3 if expanded_request else 2)
    if expanded_request:
        assert {gap.requirement_id for gap in reviews[0].missing_requirements} == {"R2", "R3"}
        assert views[0].status == "partial"
        feedback = json.loads(
            [m for m in adapter.inputs[-1]["messages"] if m["role"] == "tool"][-1]["content"]
        )
        assert feedback["status"] == "revision_required"
        assert not feedback["rejected_documents"]
        assert len(feedback["missing_requirements"]) == 2
        assert (
            store.read(run_id)["analysis_draft"]["claims"][0]
            == proposal.model_dump(mode="json")["claims"][0]
        )
    else:
        assert conclusion not in answer and suggestion not in answer
        assert not store.read(run_id).get("draft_revision_attempted")
    # The same actual Analysis/Delivery path permits a focused finding-only answer;
    # it requires substantive additions only when the current request calls for them.
