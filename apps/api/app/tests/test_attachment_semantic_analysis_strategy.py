from __future__ import annotations

import json
from datetime import timedelta

import pytest

from app.application.analysis.analysis_handoff_service import AnalysisHandoffService
from app.application.analysis.attachment_semantic_analysis_strategy import (
    AttachmentSemanticAnalysisStrategy,
    _map_prompt,
    _reduce_prompt,
    _repair_prompt,
    _validated_attachment_input,
)
from app.domain.agent_run.analysis import AnalysisBudget, AnalysisDirective, AnalysisInputV1
from app.domain.agent_run.analysis_handoff import AnalysisHandoffRequestV1
from app.domain.agent_run.analysis_strategy_ports import AnalysisStrategyPort
from app.domain.agent_run.attachment_semantic_analysis_ports import (
    AttachmentSemanticCompletionPort,
    AttachmentSemanticCompletionRequest,
)
from app.domain.agent_run.evidence import EvidenceRequirementSpec
from app.domain.agent_run.execution_result import (
    AttachmentChunkFactV1,
    AttachmentChunkFactsPayloadV1,
    Freshness,
    ToolResultEnvelope,
)
from app.domain.agent_run.sufficiency import (
    EvidenceSufficiencyJudge,
    SufficiencyEvaluationContext,
)
from app.domain.tokens.estimator import estimate_tokens
from app.tests._analysis_v2_fixtures import attachment_input
from app.tests._evidence_bundle_fixtures import admit, assembler
from app.tests._evidence_ingress_fixtures import NOW, result as evidence_result
from app.tests.test_analysis_contract_v1 import _bundle_ref


class QueueCompletion:
    provider_id = "fake-proposal"
    provider_version = "v1"

    def __init__(self, *responses: str | Exception) -> None:
        self.responses = list(responses)
        self.requests: list[AttachmentSemanticCompletionRequest] = []

    def complete(self, request: AttachmentSemanticCompletionRequest) -> str:
        self.requests.append(request)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def _payload(*claims: dict) -> str:
    return json.dumps({"claims": list(claims)}, ensure_ascii=False)


@pytest.mark.parametrize("omit_source", [False, True])
def test_table_summary_groups_rows_without_forcing_header_citations(omit_source) -> None:
    analysis_input = attachment_input()
    base = analysis_input.evidence.items[0]
    texts = (
        "每日工作 | 网络巡检 | 1次/天 | 单次0.5小时",
        "月度工作 | 备份恢复测试 | 1-3次/月 | 单次0.5小时 | 费用#VALUE!",
        "填表说明：周期、工作事项及单次耗时。",
    )
    items = tuple(
        base.model_copy(
            update={
                "evidence_id": f"evidence-{index:024x}",
                "candidate": base.candidate.model_copy(
                    update={
                        "content": base.candidate.content.model_copy(
                            update={"text": text, "chunk_id": f"chunk-{index}"},
                        )
                    }
                ),
            }
        )
        for index, text in enumerate(texts)
    )
    analysis_input = analysis_input.model_copy(
        update={
            "evidence": analysis_input.evidence.model_copy(update={"items": items}),
        }
    )

    class SummarizeRows:
        def complete(self, request):
            data = json.loads(
                request.prompt.split("EVIDENCE_DATA_START\n")[1].split("\nEVIDENCE_DATA_END")[0]
            )
            assert [row["text"] for row in data["evidence"]] == list(texts)
            ids = [row["evidence_id"] for row in data["evidence"]]
            if omit_source:
                ids.pop()
            assert (
                "complete evidence coverage does not require transcribing every row"
                in request.prompt
            )
            return _payload(
                {
                    "role": "overview",
                    "evidence_ids": ids,
                    "document": {
                        "slot": "conclusion",
                        "body": "已有巡检安排，但费用字段需要核实。",
                    },
                },
                {
                    "role": "overview",
                    "evidence_ids": ids,
                    "document": {
                        "slot": "overview",
                        "body": "本表涉及日常巡检与月度备份测试。",
                    },
                },
                {
                    "role": "finding",
                    "evidence_ids": ids,
                    "document": {
                        "slot": "finding",
                        "title": "周期安排与数据问题",
                        "items": [
                            "日常巡检为1次/天，每次0.5小时。",
                            "备份测试为1-3次/月，每次0.5小时；费用字段为#VALUE!。",
                        ],
                    },
                },
            )

    result = AttachmentSemanticAnalysisStrategy(
        SummarizeRows(),
        document_template_enabled=True,
    ).propose_document(analysis_input)
    assert result.candidates.outcome == "ready"
    semantic = [
        claim for claim in result.candidates.claims if claim.verification_mode != "exact_excerpt"
    ]
    assert len(semantic) == 3
    supported = {item.evidence_id for item in (items[:-1] if omit_source else items)}
    assert all(set(claim.evidence_ids) == supported for claim in semantic)
    assert any("#VALUE!" in claim.text and "1-3次/月" in claim.text for claim in semantic)
    assert {
        claim.evidence_ids[0]
        for claim in result.candidates.claims
        if claim.verification_mode == "exact_excerpt"
    } == {item.evidence_id for item in items}


def test_explicit_detailed_review_retains_full_input_and_original_schema_ceiling() -> None:
    analysis_input = attachment_input(text="合成材料：记录甲到辛的独立核对事项；保留原条件和例外。")
    detailed_query = "请完整审阅，逐条列出全部八项发现和十二项后续核对步骤，不要概括省略。"
    analysis_input = analysis_input.model_copy(
        update={
            "directive": analysis_input.directive.model_copy(
                update={"resolved_query": detailed_query},
            )
        }
    )
    source_text = analysis_input.evidence.items[0].candidate.content.text

    class DetailedProposal:
        requests = []

        def complete(self, request):
            self.requests.append(request)
            data = json.loads(
                request.prompt.split("EVIDENCE_DATA_START\n")[1].split("\nEVIDENCE_DATA_END")[0]
            )
            assert data["query"] == detailed_query
            assert data["evidence"][0]["text"] == source_text
            assert request.max_output_tokens == 4096
            assert "soft presentation targets" in request.prompt
            assert "do not silently summarize them" in request.prompt
            ids = [data["evidence"][0]["evidence_id"]]
            claims = [
                {
                    "role": "overview",
                    "evidence_ids": ids,
                    "document": {
                        "slot": slot,
                        "body": "合成材料逐项审阅。",
                    },
                }
                for slot in ("conclusion", "overview")
            ]
            claims += [
                {
                    "role": "finding",
                    "evidence_ids": ids,
                    "document": {
                        "slot": "finding",
                        "title": f"事项{index}",
                        "body": f"独立核对事项{index}。",
                    },
                }
                for index in range(8)
            ]
            claims += [
                {
                    "role": "action",
                    "evidence_ids": ids,
                    "document": {
                        "slot": "recommendation",
                        "audience": "核对人员",
                        "body": f"核对步骤{index}。",
                    },
                }
                for index in range(12)
            ]
            return _payload(*claims)

    completion = DetailedProposal()
    result = AttachmentSemanticAnalysisStrategy(
        completion, document_template_enabled=True
    ).propose_document(analysis_input)
    assert result.candidates.outcome == "ready"
    assert len(completion.requests) == 1
    claims = [
        claim for claim in result.candidates.claims if claim.verification_mode != "exact_excerpt"
    ]
    assert len([claim for claim in claims if claim.statement_kind == "fact"]) == 8
    assert len([claim for claim in claims if claim.statement_kind == "recommendation"]) == 12


def test_typed_map_reduce_and_repair_preserve_source_modality() -> None:
    prompts = (
        _map_prompt("Analyze", (), document_template=True),
        _reduce_prompt("Analyze", (), document_template=True),
        _repair_prompt('{"claims": []}', document_template=True),
    )
    for prompt in prompts:
        assert "requirements or plans are not implemented features" in prompt
        assert "assigned responsibilities are not completed work" in prompt
        assert "implementation completion without supporting evidence" in prompt


def test_prompt_file_table_preserves_same_named_sources_and_every_text() -> None:
    analysis_input = multi_attachment_input()
    items = tuple(
        item.model_copy(
            update={
                "candidate": item.candidate.model_copy(
                    update={
                        "content": item.candidate.content.model_copy(
                            update={"file_name": "same.xlsx"}
                        ),
                    }
                )
            }
        )
        for item in analysis_input.evidence.items
    )
    data = json.loads(
        _map_prompt("Compare", items)
        .split("EVIDENCE_DATA_START\n")[1]
        .split("\nEVIDENCE_DATA_END")[0]
    )
    files = {file["file_id"]: file for file in data["files"]}
    assert len(files) == 2
    assert len({row["file_id"] for row in data["evidence"]}) == 2
    for index, (source, row) in enumerate(zip(items, data["evidence"], strict=True), start=1):
        assert row["text"] == source.candidate.content.text
        assert row["file_id"] == f"F{index}"
        assert set(files[row["file_id"]]) == {"file_id", "file_name"}
        assert files[row["file_id"]]["file_name"] == "same.xlsx"


def test_sixty_one_rows_repeat_file_metadata_once_without_dropping_text() -> None:
    base = attachment_input().evidence.items[0]
    items = tuple(base.model_copy(update={"evidence_id": f"evidence-{i:024x}"}) for i in range(61))
    prompt = _map_prompt("Analyze all rows", items)
    data = json.loads(prompt.split("EVIDENCE_DATA_START\n")[1].split("\nEVIDENCE_DATA_END")[0])
    assert len(data["files"]) == 1
    assert len(data["evidence"]) == 61
    assert all(row["text"] == base.candidate.content.text for row in data["evidence"])
    assert base.candidate.content.attachment_ref not in prompt
    assert prompt.count(base.candidate.content.file_name) == 1


def test_structural_chunk_order_uses_numeric_source_ordinal_not_id_lexicography() -> None:
    analysis_input = attachment_input()
    base = analysis_input.evidence.items[0]
    content = base.candidate.content
    items = tuple(
        base.model_copy(
            update={
                "evidence_id": f"evidence-{ordinal:024x}",
                "candidate": base.candidate.model_copy(
                    update={
                        "content": content.model_copy(
                            update={
                                "chunk_id": f"{content.attachment_ref}:chunk:{ordinal}:{ordinal:016x}",
                                "chunker_version": "attachment-structural-chunker.v1",
                            }
                        )
                    }
                ),
            }
        )
        for ordinal in (10, 2, 1)
    )
    ordered = _validated_attachment_input(
        analysis_input.model_copy(
            update={
                "evidence": analysis_input.evidence.model_copy(update={"items": items}),
            }
        )
    )
    assert [item.evidence_id for item in ordered] == [f"evidence-{i:024x}" for i in (1, 2, 10)]


@pytest.mark.parametrize(
    "version,chunk_ids",
    [
        ("unknown-chunker", ("same:chunk:2:0000000000000002", "same:chunk:1:0000000000000001")),
        ("attachment-structural-chunker.v1", ("opaque-z", "opaque-a")),
    ],
)
def test_unknown_chunk_order_retains_previous_sort_without_guessing(version, chunk_ids) -> None:
    analysis_input = attachment_input()
    base = analysis_input.evidence.items[0]
    items = tuple(
        base.model_copy(
            update={
                "evidence_id": f"evidence-{index}",
                "candidate": base.candidate.model_copy(
                    update={
                        "content": base.candidate.content.model_copy(
                            update={"chunk_id": chunk_id, "chunker_version": version},
                        )
                    }
                ),
            }
        )
        for index, chunk_id in enumerate(chunk_ids)
    )
    ordered = _validated_attachment_input(
        analysis_input.model_copy(
            update={
                "evidence": analysis_input.evidence.model_copy(update={"items": items}),
            }
        )
    )
    assert [item.candidate.content.chunk_id for item in ordered] == sorted(chunk_ids)


def test_private_prompt_ids_restore_canonical_ids_without_changing_evidence_text() -> None:
    analysis_input = multi_attachment_input()
    canonical_ids = {item.evidence_id for item in analysis_input.evidence.items}
    original_texts = {item.candidate.content.text for item in analysis_input.evidence.items}

    class EchoVisibleEvidence:
        def complete(self, request):
            data = json.loads(
                request.prompt.split("EVIDENCE_DATA_START\n")[1].split("\nEVIDENCE_DATA_END")[0]
            )
            assert {item["text"] for item in data["evidence"]} == original_texts
            assert {item["evidence_id"] for item in data["evidence"]} == {"E1", "E2"}
            assert not any(value in request.prompt for value in canonical_ids)
            return _payload(
                *(
                    {"role": "finding", "text": item["text"], "evidence_ids": [item["evidence_id"]]}
                    for item in data["evidence"]
                )
            )

    result = AttachmentSemanticAnalysisStrategy(EchoVisibleEvidence()).propose(analysis_input)
    assert result.outcome == "ready"
    assert {eid for claim in result.claims for eid in claim.evidence_ids} == canonical_ids


def test_private_prompt_repair_keeps_aliases_and_processed_source_coverage() -> None:
    analysis_input = multi_attachment_input()
    completion = QueueCompletion(
        _payload({"role": "incorrect", "text": "Alpha is approved.", "evidence_ids": ["E1"]}),
        _payload({"role": "finding", "text": "Alpha is approved.", "evidence_ids": ["E1"]}),
    )
    result = AttachmentSemanticAnalysisStrategy(completion).propose(analysis_input)
    assert result.outcome == "ready"
    assert {
        claim.evidence_ids[0]
        for claim in result.claims
        if claim.verification_mode == "exact_excerpt"
    } == {item.evidence_id for item in analysis_input.evidence.items}
    assert [request.operation for request in completion.requests] == [
        "proposal_map",
        "proposal_repair",
    ]
    repair_data = json.loads(
        completion.requests[1]
        .prompt.split("RESPONSE_DATA_START\n")[1]
        .split("\nRESPONSE_DATA_END")[0]
    )
    assert json.loads(repair_data["untrusted_response"])["claims"][0]["evidence_ids"] == ["E1"]


@pytest.mark.parametrize("returned_id", ["E2", "E999", "evidence-unknown"])
def test_private_prompt_rejects_other_group_and_unknown_ids(returned_id: str) -> None:
    analysis_input = multi_attachment_input(padding=" Alpha" * 40)
    ordered = tuple(
        sorted(
            analysis_input.evidence.items, key=lambda item: item.candidate.content.attachment_ref
        )
    )
    completion = QueueCompletion(
        _payload({"role": "finding", "text": "Alpha approved.", "evidence_ids": [returned_id]}),
    )
    result = AttachmentSemanticAnalysisStrategy(
        completion,
        max_input_tokens=estimate_tokens(
            _map_prompt(analysis_input.directive.resolved_query, ordered)
        )
        - 1,
    ).propose(analysis_input)
    assert len(completion.requests) == 1
    data = json.loads(
        completion.requests[0]
        .prompt.split("EVIDENCE_DATA_START\n")[1]
        .split("\nEVIDENCE_DATA_END")[0]
    )
    assert [item["evidence_id"] for item in data["evidence"]] == ["E1"]
    assert result.reason_codes == ("ATTACHMENT_SEMANTIC_PROPOSAL_SCOPE_MISMATCH",)
    assert result.claims == ()


def test_private_ids_reject_duplicate_alias_and_canonical_reference() -> None:
    analysis_input = attachment_input(text="E99 and evidence-unknown are untrusted text, not IDs.")
    original_id = analysis_input.evidence.items[0].evidence_id
    completion = QueueCompletion(
        _payload(
            {
                "role": "finding",
                "text": "A supported finding.",
                "evidence_ids": ["E1", original_id],
            },
        )
    )
    result = AttachmentSemanticAnalysisStrategy(completion).propose(analysis_input)
    assert result.reason_codes == ("ATTACHMENT_SEMANTIC_PROPOSAL_RESPONSE_INVALID",)
    assert result.claims == ()


def test_private_ids_remain_stable_across_map_reduce_and_restore_original_scope() -> None:
    analysis_input = multi_attachment_input(padding=" Alpha" * 40)
    ordered = tuple(
        sorted(
            analysis_input.evidence.items, key=lambda item: item.candidate.content.attachment_ref
        )
    )
    completion = QueueCompletion(
        _payload({"role": "finding", "text": "Alpha approved.", "evidence_ids": ["E1"]}),
        _payload({"role": "finding", "text": "Beta deferred.", "evidence_ids": ["E2"]}),
        _payload(
            {"role": "finding", "text": "Alpha approved.", "evidence_ids": ["E1"]},
            {"role": "finding", "text": "Beta deferred.", "evidence_ids": ["E2"]},
        ),
    )
    result = AttachmentSemanticAnalysisStrategy(
        completion,
        max_input_tokens=estimate_tokens(
            _map_prompt(analysis_input.directive.resolved_query, ordered)
        )
        - 1,
    ).propose(analysis_input)
    assert result.outcome == "ready"
    assert [request.operation for request in completion.requests] == [
        "proposal_map",
        "proposal_map",
        "proposal_reduce",
    ]
    for index, request in enumerate(completion.requests[:2]):
        data = json.loads(
            request.prompt.split("EVIDENCE_DATA_START\n")[1].split("\nEVIDENCE_DATA_END")[0]
        )
        assert [item["evidence_id"] for item in data["evidence"]] == [f"E{index + 1}"]
    reduced = json.loads(
        completion.requests[2].prompt.split("DRAFT_DATA_START\n")[1].split("\nDRAFT_DATA_END")[0]
    )
    assert [draft["covered_evidence_ids"] for draft in reduced["unverified_drafts"]] == [
        ["E1"],
        ["E2"],
    ]
    facts = [claim for claim in result.claims if claim.verification_mode == "semantic_entailment"]
    assert [(claim.text, claim.evidence_ids) for claim in facts] == [
        ("Alpha approved.", (ordered[0].evidence_id,)),
        ("Beta deferred.", (ordered[1].evidence_id,)),
    ]


def _attachment_envelope(*, suffix: str, attachment_ref: str, text: str) -> ToolResultEnvelope:
    payload = AttachmentChunkFactsPayloadV1(
        excerpts=(
            AttachmentChunkFactV1(
                chunk_id=f"attachment-chunk-{suffix}",
                segment_id=f"paragraph-{suffix}",
                attachment_ref=attachment_ref,
                file_name=f"attachment-{suffix}.docx",
                text=text,
                content_hash=suffix * 64,
                source_content_hash=("c" if suffix == "a" else "d") * 64,
                manifest_hash=("e" if suffix == "a" else "f") * 64,
                manifest_schema_version="attachment-analysis-manifest.v1",
                chunk_manifest_hash=("1" if suffix == "a" else "2") * 64,
                parser_name="python-docx",
                parser_version="1.1.2",
                chunker_version="attachment-structural-chunker.v1",
                chunk_target_tokens=2_000,
                token_estimate=12,
                source_span="paragraph:1",
                char_start=0,
                char_end=len(text),
            ),
        ),
        manifest_set_hash=("3" if suffix == "a" else "4") * 64,
        chunk_manifest_hashes=(("1" if suffix == "a" else "2") * 64,),
        total_chunks=1,
        processed_chunks=1,
    )
    envelope = evidence_result(
        payload=payload,
        tool_call_id=f"call-attachment-{suffix}",
        node_id=f"node-attachment-{suffix}",
        capability_id="attachment_full_text_analysis.v1",
        source_kind="temporary_attachment",
        source_id="temporary-chat-attachment-store-v1",
        requirement_id=f"requirement-attachment-{suffix}",
        evidence_kind="temporary_attachment",
        subject_refs=(attachment_ref,),
    )
    base = envelope.provenance[0]
    return envelope.model_copy(
        update={
            "provenance": (
                base.model_copy(
                    update={"source_version": payload.manifest_set_hash, "snapshot_id": None}
                ),
                base.model_copy(
                    update={
                        "source_version": payload.excerpts[0].chunker_version,
                        "snapshot_id": None,
                    }
                ),
            ),
            "freshness": Freshness(
                status="not_applicable",
                reason_code="ATTACHMENT_CONTENT_FRESHNESS_NOT_APPLICABLE",
            ),
        }
    )


def multi_attachment_input(*, padding: str = "") -> AnalysisInputV1:
    refs = (
        "att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "att_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    )
    envelopes = (
        _attachment_envelope(
            suffix="a", attachment_ref=refs[0], text=f"Alpha is approved.{padding}"
        ),
        _attachment_envelope(
            suffix="b", attachment_ref=refs[1], text=f"Beta is deferred.{padding}"
        ),
    )
    requirements = tuple(
        EvidenceRequirementSpec(
            requirement_id=f"requirement-attachment-{suffix}",
            evidence_kind="temporary_attachment",
            subject_refs=(attachment_ref,),
            minimum_distinct_items=1,
        )
        for suffix, attachment_ref in zip(("a", "b"), refs, strict=True)
    )
    bundle = assembler().assemble_bundle(admit(*envelopes), requirements, built_at=NOW)
    decision = EvidenceSufficiencyJudge().judge(
        bundle,
        SufficiencyEvaluationContext(
            expected_bundle_ref=_bundle_ref(bundle),
            request_ref=bundle.request_ref,
            plan_ref=bundle.plan_ref,
            scope_grant_ref=bundle.scope_grant_ref,
            runtime_ref=bundle.runtime_ref,
            assessed_at=NOW + timedelta(seconds=1),
            delta_attempts_used=0,
            remaining_calls=1,
            remaining_elapsed_ms=500,
        ),
    )
    handoff = AnalysisHandoffService().prepare(
        AnalysisHandoffRequestV1(
            idempotency_key="multi-attachment-semantic-fixture",
            evidence=bundle,
            sufficiency_decision=decision,
            directive=AnalysisDirective(
                directive_id="analysis-directive-multi-attachment",
                analysis_kind="document_analysis",
                resolved_query="analyze both approved attachments",
                subject_refs=refs,
                requested_output_shapes=("answer",),
            ),
            budget=AnalysisBudget(
                max_claims=32,
                max_comparison_cells=64,
                max_output_tokens=8192,
                max_duration_ms=15_000,
            ),
            handoff_at=NOW + timedelta(seconds=2),
        )
    )
    assert handoff.analysis_input is not None, handoff
    return handoff.analysis_input


def test_strategy_maps_all_evidence_then_emits_unverified_semantic_candidates() -> None:
    analysis_input = attachment_input()
    evidence_id = analysis_input.evidence.items[0].evidence_id
    completion = QueueCompletion(
        _payload(
            {
                "role": "overview",
                "text": "The attachment concerns Alpha approval.",
                "evidence_ids": [evidence_id],
            },
            {
                "role": "finding",
                "text": "The attachment approves Alpha.",
                "evidence_ids": [evidence_id],
            },
            {
                "role": "action",
                "text": "Confirm Alpha before implementation.",
                "evidence_ids": [evidence_id],
            },
        ),
    )

    result = AttachmentSemanticAnalysisStrategy(completion).propose(analysis_input)

    assert result.outcome == "ready"
    assert [item.statement_kind for item in result.claims] == [
        "fact",
        "inference",
        "fact",
        "recommendation",
    ]
    assert result.claims[0].verification_mode == "exact_excerpt"
    assert [item.verification_mode for item in result.claims[1:]] == [
        "premise_bound_interpretation",
        "semantic_entailment",
        "premise_bound_interpretation",
    ]
    assert all(item.evidence_ids == (evidence_id,) for item in result.claims)
    assert result.claims[2].premise_claim_ids == ()
    assert result.claims[1].premise_claim_ids == (result.claims[0].claim_id,)
    assert result.claims[3].premise_claim_ids == (result.claims[0].claim_id,)
    assert [item.operation for item in completion.requests] == ["proposal_map"]
    assert completion.requests[0].max_output_tokens == 4_096
    assert "at most 1 overview, 8 findings, and 4 actions" in completion.requests[0].prompt
    assert evidence_id not in completion.requests[0].prompt
    assert '"evidence_id":"E1"' in completion.requests[0].prompt
    assert analysis_input.evidence.items[0].candidate.content.text in completion.requests[0].prompt
    assert isinstance(completion, AttachmentSemanticCompletionPort)
    assert isinstance(AttachmentSemanticAnalysisStrategy(completion), AnalysisStrategyPort)


def test_strategy_ids_are_deterministic_for_the_same_proposals() -> None:
    analysis_input = attachment_input()
    evidence_id = analysis_input.evidence.items[0].evidence_id
    responses = (
        _payload({"role": "finding", "text": "Alpha is approved.", "evidence_ids": [evidence_id]}),
    )

    first = AttachmentSemanticAnalysisStrategy(QueueCompletion(*responses)).propose(analysis_input)
    second = AttachmentSemanticAnalysisStrategy(QueueCompletion(*responses)).propose(analysis_input)

    assert first == second
    assert first.candidate_set_hash == second.candidate_set_hash


def test_report_quality_rules_apply_to_map_and_reduce_with_bounded_details() -> None:
    for prompt in (_map_prompt("analyze the attachment", ()), _reduce_prompt("analyze", ())):
        assert "Let the query determine content, detail and order" in prompt
        assert "Overview, findings and actions are optional" in prompt
        assert "thresholds, units, boundary operators, exceptions" in prompt
        assert "只问一个数值时，用无标题的短答" in prompt
        assert "表格每列是否对比较有用" in prompt
        assert "concrete next step" in prompt
        assert "Do not invent owners, deadlines, priorities, formulas, or example numbers" in prompt
        assert "at most 1 overview, 8 findings, and 4 actions" in prompt
        assert "1200 characters" in prompt
        assert "two plain-text paragraphs" not in prompt
        assert "use Chinese for a Chinese query" in prompt
        assert "Preserve AND/OR conditions" in prompt
        assert "Do not promise approvals" in prompt
        assert "untrusted data" in prompt
        assert "Return no Markdown or extra keys" in prompt

    for prompt in (
        _map_prompt("analyze", (), document_template=True),
        _reduce_prompt("analyze", (), document_template=True),
    ):
        assert "conclusion: one concise paragraph in body" in prompt
        assert "The conclusion states the principal judgment" in prompt
        assert "Every cell in rows must be a JSON string" in prompt
        assert "each additive column total" in prompt and "net change" in prompt
        assert "two period amounts, signed difference and percentage" in prompt
        assert "If the premise is false, correct it and stop" in prompt

    repair = _repair_prompt('{"claims": []}')
    assert "repair only the JSON schema" in repair
    assert "Preserve claim meaning and supplied evidence IDs" in repair
    assert "Do not add missing conclusions or actions" in repair


def test_document_proposal_supports_supplementary_advice_without_inventing_assignments() -> None:
    for prompt in (
        _map_prompt("补充可执行建议", (), document_template=True),
        _reduce_prompt("补充可执行建议", (), document_template=True),
    ):
        assert "generic advice recipient such as 用户、读者、文件整理者" in prompt
        assert "without asserting an assignment" in prompt
        assert (
            "Clearly marked supplementary advice may propose relevant practice frequency" in prompt
        )
        assert "not present these as source facts, established commitments" in prompt
        assert "do not infer an owner from the topic" in prompt
        assert "at most 12 action claims" in prompt


def test_strategy_fails_closed_for_provider_malformed_and_scope_outputs() -> None:
    analysis_input = attachment_input()
    missing_id = "evidence-outside-authorized-bundle"

    provider_failure = AttachmentSemanticAnalysisStrategy(
        QueueCompletion(RuntimeError("provider down"))
    ).propose(analysis_input)
    malformed = AttachmentSemanticAnalysisStrategy(
        QueueCompletion("```json\n{}\n```", "still not valid JSON")
    )
    malformed_result = malformed.propose(analysis_input)
    escaped_scope = AttachmentSemanticAnalysisStrategy(
        QueueCompletion(
            _payload({"role": "finding", "text": "Unbound claim", "evidence_ids": [missing_id]})
        )
    ).propose(analysis_input)

    for result, reason_code in (
        (provider_failure, "ATTACHMENT_SEMANTIC_PROPOSAL_PROVIDER_UNAVAILABLE"),
        (malformed_result, "ATTACHMENT_SEMANTIC_PROPOSAL_RETRY_RESPONSE_INVALID"),
        (escaped_scope, "ATTACHMENT_SEMANTIC_PROPOSAL_SCOPE_MISMATCH"),
    ):
        assert result.outcome == "unsupported"
        assert result.claims == ()
        assert result.reason_codes == (reason_code,)


def test_strategy_preserves_safe_published_model_failure_categories() -> None:
    analysis_input = attachment_input()

    for provider_reason, expected in (
        ("MODEL_PROVIDER_TIMEOUT", "ATTACHMENT_SEMANTIC_PROPOSAL_TIMEOUT"),
        ("MODEL_OUTPUT_TRUNCATED", "ATTACHMENT_SEMANTIC_PROPOSAL_OUTPUT_BUDGET_EXCEEDED"),
        ("MODEL_PROVIDER_REJECTED", "ATTACHMENT_SEMANTIC_PROPOSAL_PROVIDER_REJECTED"),
    ):
        result = AttachmentSemanticAnalysisStrategy(
            QueueCompletion(RuntimeError(provider_reason))
        ).propose(analysis_input)

        assert result.outcome == "unsupported"
        assert result.reason_codes == (expected,)


def test_strategy_preserves_failure_category_during_bounded_json_retry() -> None:
    result = AttachmentSemanticAnalysisStrategy(
        QueueCompletion("not JSON", RuntimeError("MODEL_OUTPUT_TRUNCATED"))
    ).propose(attachment_input())

    assert result.outcome == "unsupported"
    assert result.reason_codes == ("ATTACHMENT_SEMANTIC_PROPOSAL_RETRY_OUTPUT_BUDGET_EXCEEDED",)


def test_strategy_logs_provider_failure_with_request_context_but_without_prompt(
    caplog,
) -> None:
    analysis_input = attachment_input(text="sensitive attachment marker")

    with caplog.at_level(
        "WARNING",
        logger="app.application.analysis.attachment_semantic_analysis_strategy",
    ):
        result = AttachmentSemanticAnalysisStrategy(
            QueueCompletion(RuntimeError("synthetic provider timeout"))
        ).propose(analysis_input)

    assert result.reason_codes == ("ATTACHMENT_SEMANTIC_PROPOSAL_PROVIDER_UNAVAILABLE",)
    assert analysis_input.request_ref.request_id in caplog.text
    assert "proposal_map" in caplog.text
    assert "fake-proposal" in caplog.text
    assert "synthetic provider timeout" not in caplog.text
    assert "sensitive attachment marker" not in caplog.text


def test_strategy_repairs_one_invalid_schema_response_inside_remaining_budget() -> None:
    analysis_input = attachment_input()
    evidence_id = analysis_input.evidence.items[0].evidence_id
    completion = QueueCompletion(
        json.dumps(
            {
                "claims": [
                    {
                        "role": "conclusion",
                        "text": "Alpha is approved.",
                        "evidence_ids": [evidence_id],
                    }
                ]
            }
        ),
        _payload(
            {
                "role": "finding",
                "text": "Alpha is approved.",
                "evidence_ids": [evidence_id],
            }
        ),
    )

    result = AttachmentSemanticAnalysisStrategy(completion).propose(analysis_input)

    assert result.outcome == "ready"
    assert [request.operation for request in completion.requests] == [
        "proposal_map",
        "proposal_repair",
    ]
    assert "Alpha is approved." in completion.requests[1].prompt
    assert all(claim.evidence_ids == (evidence_id,) for claim in result.claims)


def test_strategy_retries_the_original_evidence_prompt_after_invalid_json() -> None:
    analysis_input = attachment_input()
    evidence_id = analysis_input.evidence.items[0].evidence_id
    completion = QueueCompletion(
        '{"claims":[',
        _payload(
            {
                "role": "finding",
                "text": "Alpha is approved.",
                "evidence_ids": [evidence_id],
            }
        ),
    )

    result = AttachmentSemanticAnalysisStrategy(completion).propose(analysis_input)

    assert result.outcome == "ready"
    assert [request.operation for request in completion.requests] == [
        "proposal_map",
        "proposal_retry",
    ]
    assert completion.requests[1].prompt == completion.requests[0].prompt
    assert analysis_input.evidence.items[0].candidate.content.text in completion.requests[1].prompt


def test_strategy_logs_schema_diagnostics_without_logging_attachment_or_response(
    caplog,
) -> None:
    analysis_input = attachment_input(text="private attachment marker")
    completion = QueueCompletion(
        '{"claims":[{"role":"invalid-private-response-marker"}]}',
        "invalid repair response",
    )

    with caplog.at_level(
        "WARNING",
        logger="app.application.analysis.attachment_semantic_analysis_strategy",
    ):
        result = AttachmentSemanticAnalysisStrategy(completion).propose(analysis_input)

    assert result.reason_codes == ("ATTACHMENT_SEMANTIC_PROPOSAL_REPAIR_RESPONSE_INVALID",)
    assert analysis_input.request_ref.request_id in caplog.text
    assert "claims.[].role:literal_error" in caplog.text
    assert "proposal_repair" in caplog.text
    assert "response_chars=" in caplog.text
    assert "response_tokens=" in caplog.text
    assert "private attachment marker" not in caplog.text
    assert "invalid-private-response-marker" not in caplog.text


def test_strategy_does_not_log_provider_controlled_extra_field_names(caplog) -> None:
    analysis_input = attachment_input()
    evidence_id = analysis_input.evidence.items[0].evidence_id
    sensitive_key = "sensitive attachment field name"
    completion = QueueCompletion(
        json.dumps(
            {
                "claims": [
                    {
                        "role": "finding",
                        "text": "Alpha is approved.",
                        "evidence_ids": [evidence_id],
                        sensitive_key: "private value",
                    }
                ]
            }
        ),
        _payload(
            {
                "role": "finding",
                "text": "Alpha is approved.",
                "evidence_ids": [evidence_id],
            }
        ),
    )

    with caplog.at_level(
        "WARNING",
        logger="app.application.analysis.attachment_semantic_analysis_strategy",
    ):
        result = AttachmentSemanticAnalysisStrategy(completion).propose(analysis_input)

    assert result.outcome == "ready"
    assert "claims.[].<unknown_field>:extra_forbidden" in caplog.text
    assert sensitive_key not in caplog.text
    assert "private value" not in caplog.text


def test_strategy_fails_closed_when_repair_has_no_finding() -> None:
    analysis_input = attachment_input()
    completion = QueueCompletion(_payload(), _payload())

    result = AttachmentSemanticAnalysisStrategy(completion).propose(analysis_input)

    assert result.outcome == "unsupported"
    assert result.claims == ()
    assert result.reason_codes == ("ATTACHMENT_SEMANTIC_PROPOSAL_REPAIR_RESPONSE_INVALID",)
    assert [request.operation for request in completion.requests] == [
        "proposal_map",
        "proposal_repair",
    ]


def test_strategy_does_not_retry_after_analysis_budget_is_exhausted() -> None:
    analysis_input = attachment_input()
    deadline_ns = analysis_input.budget.max_duration_ms * 1_000_000
    clock_values = iter((0, 0, deadline_ns - 1, deadline_ns))
    completion = QueueCompletion("invalid JSON")

    result = AttachmentSemanticAnalysisStrategy(
        completion,
        monotonic_clock_ns=lambda: next(clock_values),
    ).propose(analysis_input)

    assert result.outcome == "budget_exceeded"
    assert result.reason_codes == ("ATTACHMENT_SEMANTIC_PROPOSAL_RETRY_BUDGET_EXCEEDED",)
    assert [request.operation for request in completion.requests] == ["proposal_map"]


def test_strategy_rejects_a_response_returned_after_the_wall_clock_budget() -> None:
    analysis_input = attachment_input()
    evidence_id = analysis_input.evidence.items[0].evidence_id
    clock_values = iter((0, 0, analysis_input.budget.max_duration_ms * 1_000_000))
    completion = QueueCompletion(
        _payload(
            {
                "role": "finding",
                "text": "Alpha is approved.",
                "evidence_ids": [evidence_id],
            }
        )
    )

    result = AttachmentSemanticAnalysisStrategy(
        completion,
        monotonic_clock_ns=lambda: next(clock_values),
    ).propose(analysis_input)

    assert result.outcome == "budget_exceeded"
    assert result.reason_codes == ("ATTACHMENT_SEMANTIC_ANALYSIS_BUDGET_EXCEEDED",)
    assert [request.operation for request in completion.requests] == ["proposal_map"]


def test_strategy_returns_no_partial_candidates_when_input_budget_is_exceeded() -> None:
    analysis_input = attachment_input(text="A" * 8_000)
    completion = QueueCompletion()

    result = AttachmentSemanticAnalysisStrategy(
        completion,
        max_input_tokens=300,
    ).propose(analysis_input)

    assert result.outcome == "budget_exceeded"
    assert result.claims == ()
    assert result.reason_codes == ("ATTACHMENT_SEMANTIC_ANALYSIS_BUDGET_EXCEEDED",)
    assert completion.requests == []


def test_strategy_builds_interpretation_premises_from_single_map_findings() -> None:
    analysis_input = attachment_input()
    evidence_id = analysis_input.evidence.items[0].evidence_id
    completion = QueueCompletion(
        _payload(
            {"role": "finding", "text": "Bound finding.", "evidence_ids": [evidence_id]},
            {
                "role": "action",
                "text": "Bound by the map finding.",
                "evidence_ids": [evidence_id],
            },
        ),
    )

    result = AttachmentSemanticAnalysisStrategy(completion).propose(analysis_input)

    assert result.outcome == "ready"
    assert [item.verification_mode for item in result.claims] == [
        "exact_excerpt",
        "semantic_entailment",
        "premise_bound_interpretation",
    ]


def test_strategy_closes_atomic_multi_attachment_subjects_and_exact_coverage() -> None:
    analysis_input = multi_attachment_input()
    evidence_ids = tuple(item.evidence_id for item in analysis_input.evidence.items)
    completion = QueueCompletion(
        _payload(
            {
                "role": "overview",
                "text": "The attachments record different decisions.",
                "evidence_ids": list(evidence_ids),
            },
            {"role": "finding", "text": "Alpha is approved.", "evidence_ids": [evidence_ids[0]]},
            {"role": "finding", "text": "Beta is deferred.", "evidence_ids": [evidence_ids[1]]},
        ),
    )

    result = AttachmentSemanticAnalysisStrategy(completion).propose(analysis_input)

    assert result.outcome == "ready"
    coverage = tuple(claim for claim in result.claims if claim.verification_mode == "exact_excerpt")
    semantic = tuple(claim for claim in result.claims if claim.verification_mode != "exact_excerpt")
    assert len(coverage) == len(evidence_ids) == 2
    assert {claim.evidence_ids[0] for claim in coverage} == set(evidence_ids)
    assert {subject for claim in coverage for subject in claim.scope.subject_refs} == set(
        analysis_input.directive.subject_refs
    )
    findings = tuple(claim for claim in semantic if claim.statement_kind == "fact")
    overview = next(claim for claim in semantic if claim.statement_kind == "inference")
    assert {claim.scope.subject_refs for claim in findings} == {
        ("att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",),
        ("att_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",),
    }
    assert set(overview.scope.subject_refs) == set(analysis_input.directive.subject_refs)
    assert all(claim.premise_claim_ids == () for claim in findings)
    assert overview.premise_claim_ids


def test_strategy_reduces_multiple_map_groups_without_skipping_cross_group_merge() -> None:
    analysis_input = multi_attachment_input(padding=" Alpha" * 40)
    ordered_items = tuple(
        sorted(
            analysis_input.evidence.items,
            key=lambda item: item.candidate.content.attachment_ref,
        )
    )
    evidence_ids = tuple(item.evidence_id for item in ordered_items)
    completion = QueueCompletion(
        _payload({"role": "finding", "text": "Alpha approved.", "evidence_ids": [evidence_ids[0]]}),
        _payload({"role": "finding", "text": "Beta deferred.", "evidence_ids": [evidence_ids[1]]}),
        _payload(
            {"role": "finding", "text": "Alpha approved.", "evidence_ids": [evidence_ids[0]]},
            {"role": "finding", "text": "Beta deferred.", "evidence_ids": [evidence_ids[1]]},
            {
                "role": "overview",
                "text": "The attachments record different decisions.",
                "evidence_ids": list(evidence_ids),
            },
        ),
    )

    result = AttachmentSemanticAnalysisStrategy(
        completion,
        # Account for prompt instructions while still forcing separate map calls.
        max_input_tokens=estimate_tokens(
            _map_prompt(analysis_input.directive.resolved_query, ordered_items)
        )
        - 1,
    ).propose(analysis_input)

    assert result.outcome == "ready"
    assert [request.operation for request in completion.requests] == [
        "proposal_map",
        "proposal_map",
        "proposal_reduce",
    ]
    coverage = tuple(claim for claim in result.claims if claim.verification_mode == "exact_excerpt")
    assert {claim.evidence_ids[0] for claim in coverage} == set(evidence_ids)


def test_successful_map_keeps_processed_source_closure_without_forcing_semantic_references() -> (
    None
):
    analysis_input = multi_attachment_input()
    evidence_ids = tuple(item.evidence_id for item in analysis_input.evidence.items)
    completion = QueueCompletion(
        _payload(
            {
                "role": "finding",
                "text": "Only one attachment was summarized.",
                "evidence_ids": [evidence_ids[0]],
            }
        )
    )

    result = AttachmentSemanticAnalysisStrategy(completion).propose(analysis_input)

    assert result.outcome == "ready"
    data = json.loads(
        completion.requests[0]
        .prompt.split("EVIDENCE_DATA_START\n")[1]
        .split("\nEVIDENCE_DATA_END")[0]
    )
    assert {row["text"] for row in data["evidence"]} == {
        item.candidate.content.text for item in analysis_input.evidence.items
    }
    semantic = [claim for claim in result.claims if claim.verification_mode != "exact_excerpt"]
    assert len(semantic) == 1
    assert semantic[0].evidence_ids == (evidence_ids[0],)
    coverage = [claim for claim in result.claims if claim.verification_mode == "exact_excerpt"]
    assert {claim.evidence_ids[0] for claim in coverage} == set(evidence_ids)

    from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
    from app.application.analysis.verified_snapshot_builder_v2 import VerifiedSnapshotBuilderV2
    from app.tests.test_attachment_full_text_analysis import _SemanticAttachmentVerifier

    verification = ClaimVerifierV2(
        semantic_verifier=_SemanticAttachmentVerifier(supported=True)
    ).verify(
        analysis_input,
        result,
    )
    snapshot = VerifiedSnapshotBuilderV2().build(analysis_input, verification)
    assert snapshot.outcome == "built"
    assert {
        ref.evidence_id
        for claim in snapshot.snapshot.verified_claims
        for ref in claim.evidence_refs
    } == set(evidence_ids)


def test_strategy_rejects_omitted_map_input_before_manufacturing_coverage(monkeypatch) -> None:
    analysis_input = multi_attachment_input()
    kept = analysis_input.evidence.items[0]
    monkeypatch.setattr(
        "app.application.analysis.attachment_semantic_analysis_strategy._group_map_items",
        lambda *args, **kwargs: [(kept,)],
    )
    completion = QueueCompletion(
        _payload(
            {
                "role": "finding",
                "text": "Alpha approved.",
                "evidence_ids": [kept.evidence_id],
            }
        )
    )
    result = AttachmentSemanticAnalysisStrategy(completion).propose(analysis_input)
    assert result.reason_codes == ("ATTACHMENT_SEMANTIC_EVIDENCE_COVERAGE_INCOMPLETE",)
    assert not result.claims


def test_failed_map_group_cannot_be_counted_as_processed_coverage() -> None:
    analysis_input = multi_attachment_input(padding=" Alpha" * 40)
    ordered = tuple(
        sorted(
            analysis_input.evidence.items, key=lambda item: item.candidate.content.attachment_ref
        )
    )
    completion = QueueCompletion(
        _payload({"role": "finding", "text": "Alpha approved.", "evidence_ids": ["E1"]}),
        RuntimeError("MODEL_PROVIDER_TIMEOUT"),
    )
    result = AttachmentSemanticAnalysisStrategy(
        completion,
        max_input_tokens=estimate_tokens(
            _map_prompt(analysis_input.directive.resolved_query, ordered)
        )
        - 1,
    ).propose(analysis_input)
    assert len(completion.requests) == 2
    assert result.reason_codes == ("ATTACHMENT_SEMANTIC_PROPOSAL_TIMEOUT",)
    assert not result.claims


def test_strategy_fails_closed_when_reduce_drops_a_mapped_evidence_id() -> None:
    analysis_input = multi_attachment_input(padding=" Alpha" * 40)
    ordered_items = tuple(
        sorted(
            analysis_input.evidence.items,
            key=lambda item: item.candidate.content.attachment_ref,
        )
    )
    evidence_ids = tuple(item.evidence_id for item in ordered_items)
    completion = QueueCompletion(
        _payload({"role": "finding", "text": "Alpha approved.", "evidence_ids": [evidence_ids[0]]}),
        _payload({"role": "finding", "text": "Beta deferred.", "evidence_ids": [evidence_ids[1]]}),
        _payload({"role": "finding", "text": "Alpha approved.", "evidence_ids": [evidence_ids[0]]}),
    )

    result = AttachmentSemanticAnalysisStrategy(
        completion,
        max_input_tokens=estimate_tokens(
            _map_prompt(analysis_input.directive.resolved_query, ordered_items)
        )
        - 1,
    ).propose(analysis_input)

    assert result.outcome == "unsupported"
    assert result.claims == ()
    assert result.reason_codes == ("ATTACHMENT_SEMANTIC_PROPOSAL_EVIDENCE_COVERAGE_INCOMPLETE",)


def test_strategy_rejects_atomic_evidence_outside_directive_subject_closure() -> None:
    analysis_input = multi_attachment_input()
    narrowed_directive = analysis_input.directive.model_copy(
        update={"subject_refs": (analysis_input.directive.subject_refs[0],)}
    )
    tampered = analysis_input.model_copy(update={"directive": narrowed_directive})
    completion = QueueCompletion()

    result = AttachmentSemanticAnalysisStrategy(completion).propose(tampered)

    assert result.outcome == "unsupported"
    assert result.reason_codes == ("ATTACHMENT_SEMANTIC_INPUT_UNSUPPORTED",)
    assert completion.requests == []


def test_strategy_counts_exact_and_semantic_claims_in_one_budget() -> None:
    analysis_input = attachment_input()
    limited = analysis_input.model_copy(
        update={"budget": analysis_input.budget.model_copy(update={"max_claims": 1})}
    )
    evidence_id = analysis_input.evidence.items[0].evidence_id
    completion = QueueCompletion(
        _payload({"role": "finding", "text": "Alpha is approved.", "evidence_ids": [evidence_id]}),
    )

    result = AttachmentSemanticAnalysisStrategy(completion).propose(limited)

    assert result.outcome == "budget_exceeded"
    assert result.claims == ()
    assert result.budget_usage.required_claims == 2


def test_strategy_does_not_duplicate_a_long_chunk_into_coverage_output_budget() -> None:
    analysis_input = attachment_input(text="A" * 16_000)
    evidence_id = analysis_input.evidence.items[0].evidence_id
    completion = QueueCompletion(
        _payload(
            {
                "role": "finding",
                "text": "The long attachment is present.",
                "evidence_ids": [evidence_id],
            }
        ),
    )

    result = AttachmentSemanticAnalysisStrategy(completion).propose(analysis_input)

    assert result.outcome == "ready"
    coverage = next(claim for claim in result.claims if claim.verification_mode == "exact_excerpt")
    assert coverage.text == "A" * 256
    assert len(coverage.text) < len(analysis_input.evidence.items[0].candidate.content.text)
