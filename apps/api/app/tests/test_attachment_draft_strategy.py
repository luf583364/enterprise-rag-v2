from datetime import timedelta

import pytest
from app.tests.test_attachment_semantic_entailment_verifier import checklist_response, _quote_text
from pydantic import ValidationError

from app.application.analysis.attachment_draft_strategy import AttachmentDraftStrategy
from app.application.analysis.attachment_full_text_analysis import (
    AttachmentFullTextAnalysisCoordinator,
)
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.domain.agent_run.attachment_analysis_draft import (
    AttachmentAnalysisDraftV1,
    AttachmentDraftClaimV1,
)
from app.domain.agent_run.attachment_document_template import document_content
from app.domain.agent_run.attachment_document_proposal import verified_attachment_record_views
from app.tests._analysis_v2_fixtures import attachment_input
from app.tests._evidence_ingress_fixtures import NOW
from app.tests.test_attachment_full_text_analysis import _request, _SemanticAttachmentVerifier


REF = "att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"


def draft(ref=REF):
    return AttachmentAnalysisDraftV1.model_validate(
        {
            "claims": [
                {
                    "source_refs": [ref],
                    "document": {"slot": "conclusion", "body": "材料介绍表达练习。"},
                },
                {
                    "source_refs": [ref],
                    "document": {"slot": "overview", "body": "材料包含复述与书写。"},
                },
                {
                    "source_refs": [ref],
                    "document": {
                        "slot": "finding",
                        "title": "原文方法",
                        "body": "原文明确要求坚持书写。",
                    },
                },
                {
                    "source_refs": [ref],
                    "document": {
                        "slot": "recommendation",
                        "audience": "读者",
                        "body": "建议记录练习后的感受。",
                    },
                },
            ]
        }
    )


def test_draft_binds_only_current_evidence_and_preserves_statement_kinds():
    source = attachment_input()
    result = AttachmentDraftStrategy(draft()).propose(source)
    assert all(
        set(claim.evidence_ids) <= {item.evidence_id for item in source.evidence.items}
        for claim in result.claims
    )
    visible = {document_content(c.text).slot: c for c in result.claims if document_content(c.text)}
    assert visible["finding"].statement_kind == "fact"
    assert visible["recommendation"].statement_kind == "recommendation"
    assert visible["recommendation"].verification_mode == "premise_bound_interpretation"
    assert visible["recommendation"].premise_claim_ids
    assert result.analysis_input_hash == source.analysis_input_hash


def test_draft_rejects_foreign_sources_and_model_supplied_evidence_ids():
    with pytest.raises(ValueError, match="SOURCE_OUT_OF_SCOPE"):
        AttachmentDraftStrategy(draft("att_" + "b" * 32)).propose(attachment_input())
    value = draft().model_dump(mode="json")
    value["claims"][0]["evidence_ids"] = ["forged"]
    with pytest.raises(ValidationError):
        AttachmentAnalysisDraftV1.model_validate(value)


def test_draft_respects_existing_analysis_budget():
    source = attachment_input()
    source = source.model_copy(
        update={"budget": source.budget.model_copy(update={"max_claims": 1})}
    )
    with pytest.raises(ValueError, match="BUDGET_EXCEEDED"):
        AttachmentDraftStrategy(draft()).propose(source)


@pytest.mark.parametrize("supported", [True, False])
def test_request_local_draft_still_runs_verifier_and_does_not_replace_default(supported):
    verifier = _SemanticAttachmentVerifier(supported=supported)
    coordinator = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(semantic_verifier=verifier)
    )
    request = _request()
    result = coordinator.analyze(
        request, produced_at=NOW + timedelta(seconds=3), strategy=AttachmentDraftStrategy(draft())
    )
    assert verifier.calls
    if supported:
        assert result.outcome == "verified"
        assert result.artifact is not None
    else:
        # Exact source-coverage sentinels may remain, but rejected narrative cannot be delivered.
        assert not any(
            document_content(claim.text)
            for claim in result.artifact.snapshot_result.snapshot.verified_claims
        )
    baseline = coordinator.analyze(request, produced_at=NOW + timedelta(seconds=3))
    assert baseline.artifact is not None
    assert len(baseline.artifact.snapshot_result.snapshot.verified_claims) == 1


def test_document_waits_for_complete_verified_layout_instead_of_streaming_unordered_findings():
    from app.application.delivery.attachment_full_text_delivery import (
        AttachmentFullTextDeliveryCoordinator,
    )
    from app.tests.test_attachment_document_template import Verifier
    from app.application.delivery.delivery_incremental_stream_v1 import delivery_chunks

    consumer_requests = []
    request = _request()
    value = draft()
    now = NOW + timedelta(seconds=3)
    coordinator = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(semantic_verifier=Verifier()),
        section_consumer_factory=lambda source: consumer_requests.append(source),
    )
    analysis = coordinator.analyze(
        request, produced_at=now, strategy=AttachmentDraftStrategy(value)
    )
    assert not consumer_requests
    assert analysis.artifact is not None
    delivered = AttachmentFullTextDeliveryCoordinator().deliver(
        request.evidence,
        analysis.artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=now,
    )
    view = delivered.answer_view
    chunks = tuple(delivery_chunks(view))
    assert chunks
    body = str([block.model_dump() for block in view.blocks])
    assert body.index("材料介绍表达练习。") < body.index("原文明确要求坚持书写。")


def record(kind, text):
    return {
        "source_refs": [REF],
        "statement_kind": kind,
        "source_type_column": 3,
        "record_set": {
            "title": "行动清单",
            "columns": ["主题", "行动建议", "具体做法", "来源类型"],
            "rows": [["表达", text, "书写练习", "原文明确" if kind == "fact" else "补充建议"]],
        },
    }


def test_record_provenance_position_reaches_actual_verification_without_exempting_cells():
    from app.application.analysis.attachment_verification_alignment import review_units
    from app.domain.agent_run.attachment_document_proposal import AttachmentRecordSetV1

    draft = AttachmentAnalysisDraftV1.model_validate({"claims": [record("fact", "source-method")]})
    proposal = AttachmentDraftStrategy(draft).propose_document(attachment_input())
    candidate = proposal.records[0]
    content = AttachmentRecordSetV1.model_validate_json(candidate.record_set.claim_text)
    units = review_units(content, content.claim_text, "fact")
    assert content.source_type_column == 3
    assert "source_type_column" not in AttachmentRecordSetV1.model_json_schema()["properties"]
    assert [u["path"] for u in units if u["review_role"] == "row_provenance"] == [
        "claim.content.columns[3]",
        "claim.content.rows[0][3]",
    ]
    assert (
        next(u for u in units if u["path"] == "claim.content.rows[0][1]")["review_role"]
        == "source_fact"
    )
    assert all(not u.get("neutral_label") for u in units)


def test_conflicting_provenance_position_is_rejected_before_analysis():
    import pytest

    value = record("fact", "source-method")
    value["record_set"]["source_type_column"] = 1
    with pytest.raises(ValueError, match="conflicts"):
        AttachmentAnalysisDraftV1.model_validate({"claims": [value]})


def test_record_draft_merges_verified_rows_in_order_and_omits_rejected_row():
    value = AttachmentAnalysisDraftV1.model_validate(
        {
            "claims": [
                record("fact", "source-method"),
                record("recommendation", "proposed-practice"),
                record("recommendation", "unsupported-row"),
            ]
        }
    )
    source = attachment_input()
    proposal = AttachmentDraftStrategy(value).propose_document(source)

    class Verifier(_SemanticAttachmentVerifier):
        def verify(self, claim, evidence, *, timeout_ms=None):
            self._supported = "unsupported-row" not in claim.text
            decision = super().verify(claim, evidence, timeout_ms=timeout_ms)
            return decision.model_copy(
                update={
                    "reason_code": "ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED"
                    if self._supported
                    else "ATTACHMENT_SEMANTIC_NOT_ENTAILED"
                }
            )

    result = ClaimVerifierV2(semantic_verifier=Verifier(supported=True)).verify(
        source, proposal.candidates
    )
    views = verified_attachment_record_views(proposal, result)
    assert len(views) == 1
    view = views[0]
    assert [c.label_key for c in view.columns] == ["主题", "行动建议", "具体做法", "来源类型"]
    assert [r.cells[1].value for r in view.rows] == ["source-method", "proposed-practice"]
    assert [r.cells[3].value for r in view.rows] == ["原文明确", "补充建议"]
    assert [r.row_id for r in view.rows] == ["row-0", "row-1"]
    assert all(cell.evidence_ids for row in view.rows for cell in row.cells)


def test_large_table_preserves_verified_rows_across_delivery_pages():
    from app.application.delivery.attachment_full_text_delivery import (
        AttachmentFullTextDeliveryCoordinator,
    )
    from app.tests.test_attachment_document_template import Verifier

    raw = record("fact", "same occurrence")
    rows = raw["record_set"]["rows"] * 34 + [["末段", "最后一行", "说明", "原文明确"]]
    raw["record_set"]["rows"] = rows
    value = AttachmentAnalysisDraftV1.model_validate({"claims": [raw]})
    handoff = _request()
    handoff = type(handoff).create(
        **{**handoff.model_dump(), "budget": handoff.budget.model_copy(update={"max_claims": 64})}
    )
    now = NOW + timedelta(seconds=3)
    analysis = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(semantic_verifier=Verifier())
    ).analyze(handoff, produced_at=now, strategy=AttachmentDraftStrategy(value))
    delivered = AttachmentFullTextDeliveryCoordinator().deliver(
        handoff.evidence,
        analysis.artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=now,
    )
    view = delivered.answer_view
    assert [block.row_count for block in view.blocks if block.kind == "data_table"] == [32, 3]
    delivered_rows = [
        row for block in view.blocks if block.kind == "data_table" for row in block.rows
    ]
    assert [[cell.value for cell in row.cells] for row in delivered_rows] == rows
    assert all(cell.citation_ids for row in delivered_rows for cell in row.cells)


def test_record_draft_rejects_mislabeled_recommendations():
    value = record("recommendation", "extra practice")
    value["record_set"]["rows"][0][3] = "原文明确"
    with pytest.raises(ValidationError, match="source labels"):
        AttachmentAnalysisDraftV1.model_validate({"claims": [value]})


@pytest.mark.parametrize(
    "slot,kind",
    [
        ("finding", "fact"),
        ("recommendation", "recommendation"),
        ("conclusion", "fact"),
        ("overview", "fact"),
        ("conclusion", "inference"),
    ],
)
def test_document_draft_normalizes_consistent_redundant_kind(slot, kind):
    document = {"slot": slot, "title": "练习表达", "body": "坚持书写并记录练习后的变化。"}
    if slot == "recommendation":
        document["audience"] = "读者"
    candidate = AttachmentDraftClaimV1.model_validate(
        {"source_refs": [REF], "document": document, "statement_kind": kind}
    )
    assert candidate.statement_kind is None


@pytest.mark.parametrize(
    "slot,kind",
    [("finding", "recommendation"), ("recommendation", "fact"), ("overview", "recommendation")],
)
def test_document_draft_rejects_conflicting_redundant_kind(slot, kind):
    with pytest.raises(ValidationError, match="conflicts with its slot"):
        AttachmentDraftClaimV1.model_validate(
            {
                "source_refs": [REF],
                "statement_kind": kind,
                "document": {"slot": slot, "title": "主题", "body": "内容", "audience": "读者"},
            }
        )


@pytest.mark.parametrize("slot", ["conclusion", "recommendation"])
def test_document_draft_keeps_optional_title_in_content_to_be_verified(slot):
    # Presentation shape captured from final-1's second submit: recommendations
    # had a title as well as body/audience. No claim content may be silently lost.
    document = {
        "slot": slot,
        "title": "补充建议一：把第三视角复述做成每周固定练习",
        "body": "以下为我在原文观点之外补充的执行设计：针对文中“永远用第三视角讲述自己的经历”，建议固定为每周一次的个人练习——任选一段当周经历，用旁观者视角口述并录音回听，检查是否讲清了起因、判断与他人立场。频次与检查点为建议值，原文未提出任何训练频率或验收要求。",
    }
    if slot == "recommendation":
        document["audience"] = "培训负责人"
    candidate = AttachmentDraftClaimV1.model_validate({"source_refs": [REF], "document": document})
    assert candidate.document.title == ""
    assert candidate.document.body == document["title"] + "：" + document["body"]
    assert document["title"] in candidate.document.claim_text
    assert document["body"] in candidate.document.claim_text
    # Normalization does not mutate the model's raw candidate or bypass bounds.
    assert document["title"]
    with pytest.raises(ValidationError):
        AttachmentDraftClaimV1.model_validate(
            {"source_refs": [REF], "document": {**document, "body": "x" * 1200}}
        )


def test_draft_expands_recommendations_without_losing_shared_or_item_text():
    raw = draft().model_dump(mode="json")
    raw["claims"][0]["document"].update(
        title="结论标题",
        body="第一行\n第二行",
        items=[{"text": "结论条目", "children": ["子项"]}],
        note="结论限定",
    )
    raw["claims"][-1]["document"].update(
        title="补充建议",
        body="以下频率仅为建议",
        note="共同限定",
        items=[
            {"title": "练习一", "text": "复述经历", "children": ["先讲事实"], "note": "不保证效果"},
            {"text": "记录练习感受"},
        ],
    )
    normalized = AttachmentAnalysisDraftV1.model_validate(raw)
    assert normalized.claims[0].document.body == "结论标题：第一行 第二行；结论条目；子项；结论限定"
    steps = [claim for claim in normalized.claims if claim.document.slot == "recommendation"]
    assert len(steps) == 2
    assert (
        steps[0].document.body
        == "补充建议：以下频率仅为建议；练习一：复述经历；先讲事实；不保证效果；共同限定"
    )
    assert steps[1].document.body == "补充建议：以下频率仅为建议；记录练习感受；共同限定"
    assert all(claim.source_refs == (REF,) and claim.document.audience == "读者" for claim in steps)
    assert raw["claims"][-1]["document"]["items"][0]["title"] == "练习一"
    raw["claims"][-1]["document"]["items"] = ["一项建议"] * 13
    with pytest.raises(ValidationError, match="claim limits"):
        AttachmentAnalysisDraftV1.model_validate(raw)


def test_integrated_model_candidates_replay_layout_without_granting_source_trust():
    import json
    from pathlib import Path

    candidates = json.loads(
        (
            Path(__file__).parent / "fixtures" / "attachment_draft_integrated_candidates.json"
        ).read_text(encoding="utf-8")
    )
    for raw in candidates:
        value = AttachmentAnalysisDraftV1.model_validate(raw)
        assert len(value.claims) == 13
        assert sum(claim.document.slot == "recommendation" for claim in value.claims) == 6
        assert all(claim.statement_kind is None for claim in value.claims)
        for original in raw["claims"]:
            document = original["document"]
            results = [
                claim.document.claim_text
                for claim in value.claims
                if claim.document.slot == document["slot"]
            ]
            for key in ("title", "body", "note"):
                if document.get(key):
                    assert any(document[key] in result for result in results)
            for item in document.get("items", []):
                assert any(item["text"] in result for result in results)
        # The captured source reference is not in this request's governed evidence.
        with pytest.raises(ValueError):
            AttachmentDraftStrategy(value).propose_document(attachment_input())


@pytest.mark.parametrize("reject", [False, True])
def test_real_short_answer_still_requires_verification_and_has_no_empty_template(reject):
    import json
    from pathlib import Path
    from app.application.delivery.attachment_full_text_delivery import (
        AttachmentFullTextDeliveryCoordinator,
    )
    from app.application.delivery.answer_view_projector_v1 import (
        DeterministicAnswerViewProjectorV1,
        attachment_compatibility_text,
    )
    from app.tests.test_attachment_document_template import Verifier

    text = json.loads(
        (Path(__file__).parent / "fixtures" / "attachment_missing_short_answer.json").read_text(
            encoding="utf-8"
        )
    )["text"]
    value = AttachmentAnalysisDraftV1.model_validate(
        {"claims": [{"source_refs": [REF], "document": {"slot": "conclusion", "body": text}}]}
    )
    semantic = Verifier(reject_step="2025" if reject else None)
    request = _request(partial=True)
    # Controlled verdicts test the real coordinator/Delivery seam, not the truth
    # of this historical answer against the synthetic evidence fixture.
    result = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(semantic_verifier=semantic)
    ).analyze(
        request, produced_at=NOW + timedelta(seconds=3), strategy=AttachmentDraftStrategy(value)
    )
    assert len(semantic.claims) == 1
    assert text.replace("\n", " ") in semantic.claims[0]
    delivery = AttachmentFullTextDeliveryCoordinator(
        projector=DeterministicAnswerViewProjectorV1(attachment_document_template_enabled=True)
    ).deliver(
        request.evidence,
        result.artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )
    assert delivery.answer_view is not None, delivery.reason_codes
    rendered = attachment_compatibility_text(delivery.answer_view)
    if reject:
        assert "不能确认" not in rendered
        assert not any(
            document_content(claim.text)
            for claim in result.artifact.snapshot_result.snapshot.verified_claims
        )
    else:
        assert text.replace("\n", " ") in rendered
        assert [
            block.label for block in delivery.answer_view.blocks if block.kind == "summary"
        ] == [None]
        assert any(block.kind == "limitations" for block in delivery.answer_view.blocks)
        assert not any(label in rendered for label in ("文件概览", "核心发现", "行动建议"))
        conclusion = next(
            claim
            for claim in result.artifact.snapshot_result.snapshot.verified_claims
            if document_content(claim.text)
        )
        assert conclusion.statement_kind == "inference" and conclusion.premise_claim_ids


def test_rejected_full_document_is_not_reclassified_as_short_answer():
    from app.application.delivery.attachment_full_text_delivery import (
        AttachmentFullTextDeliveryCoordinator,
    )
    from app.tests.test_attachment_document_template import Verifier

    request = _request()
    value = draft()

    class OnlyConclusion(Verifier):
        def verify(self, claim, evidence, *, timeout_ms=None):
            self.reject_step = (
                None if document_content(claim.text).slot == "conclusion" else claim.text
            )
            return super().verify(claim, evidence, timeout_ms=timeout_ms)

    result = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(semantic_verifier=OnlyConclusion())
    ).analyze(
        request, produced_at=NOW + timedelta(seconds=3), strategy=AttachmentDraftStrategy(value)
    )
    delivery = AttachmentFullTextDeliveryCoordinator().deliver(
        request.evidence,
        result.artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )
    assert result.artifact.snapshot_result.snapshot.rejected_claims
    assert [block.label for block in delivery.answer_view.blocks if block.kind == "summary"] == [
        None
    ]
    assert delivery.answer_view.status == "partial"


@pytest.mark.parametrize("slot", ["overview", "finding", "recommendation"])
def test_each_valid_slot_can_stand_alone_without_forcing_other_columns(slot):
    document = {"slot": slot, "title": "主题", "body": "内容"}
    if slot == "recommendation":
        document["audience"] = "读者"
    assert (
        len(
            AttachmentAnalysisDraftV1.model_validate(
                {"claims": [{"source_refs": [REF], "document": document}]}
            ).claims
        )
        == 1
    )


def test_record_only_long_source_keeps_complete_premise_without_counting_input_as_output():
    source = attachment_input(text="Practice writing and review the outcome. " * 100)
    strategy = AttachmentDraftStrategy(
        AttachmentAnalysisDraftV1.model_validate(
            {"claims": [record("recommendation", "proposed-practice")]}
        )
    )
    proposal = strategy.propose_document(source)
    fact, action = proposal.candidates.claims
    assert fact.verification_mode == "exact_excerpt"
    assert fact.text == source.evidence.items[0].candidate.content.text
    assert action.premise_claim_ids == (fact.claim_id,)
    limited = source.model_copy(
        update={"budget": source.budget.model_copy(update={"max_output_tokens": 256})}
    )
    assert [claim.text for claim in strategy.propose_document(limited).candidates.claims] == [
        claim.text for claim in proposal.candidates.claims
    ]
    generated = AttachmentAnalysisDraftV1.model_validate(
        {
            "claims": [
                {
                    "source_refs": [REF],
                    "document": {"slot": "conclusion", "body": "新生成候选内容。" * 100},
                }
            ]
        }
    )
    with pytest.raises(ValueError, match="BUDGET_EXCEEDED"):
        AttachmentDraftStrategy(generated).propose_document(limited)


@pytest.mark.parametrize(
    "verification_path", ["controlled_verdict", "whole_input", "selected_input"]
)
def test_long_document_brief_separates_output_budget_from_verifier_input_limit(verification_path):
    import json
    from app.application.delivery.attachment_full_text_delivery import (
        AttachmentFullTextDeliveryCoordinator,
    )
    from app.application.analysis.attachment_semantic_entailment_verifier import (
        AttachmentSemanticEntailmentVerifier,
    )
    from app.tests.test_attachment_document_template import Verifier
    from app.tests.test_attachment_execution_evidence_contract import _payload
    from app.domain.tokens.estimator import estimate_tokens

    payload = _payload()
    chunks = []
    for index in range(6):
        text = f"第{index}段。" + "本段只描述记录方式，不提供任何年度实际数值。" * 90
        chunks.append(
            payload.excerpts[0].model_copy(
                update={
                    "chunk_id": f"att-a:chunk:{index}:long",
                    "segment_id": f"paragraph:{index}",
                    "text": text,
                    "source_span": f"paragraph:{index}",
                    "char_start": 0,
                    "char_end": len(text),
                    "token_estimate": estimate_tokens(text),
                }
            )
        )
    request = _request(
        payload=payload.model_copy(
            update={
                "excerpts": tuple(chunks),
                "total_chunks": len(chunks),
                "processed_chunks": len(chunks),
            }
        )
    )
    assert sum(estimate_tokens(chunk.text) for chunk in chunks) > request.budget.max_output_tokens
    raw = {
        "claims": [
            {
                "source_refs": [REF],
                "document": {
                    "slot": "conclusion",
                    "body": "已读记录方式段落未提供年度实际数值，不能据此确认2025实际值。",
                },
            }
        ]
    }
    if verification_path == "selected_input":
        raw["claims"][0]["source_chunk_ids"] = [chunks[0].chunk_id]
    value = AttachmentAnalysisDraftV1.model_validate(raw)

    class NoCompletion:
        calls = 0

        def complete(self, request):
            assert verification_path == "selected_input", (
                "Oversized input must fail before model access"
            )
            self.calls += 1
            assert estimate_tokens(request.prompt) <= 8000
            data = json.loads(
                request.prompt.split("VERIFICATION_DATA_START\n")[1].split(
                    "\nVERIFICATION_DATA_END"
                )[0]
            )
            assert [_quote_text(item) for item in data["evidence"]] == [chunks[0].text]
            assert all(chunk.text not in request.prompt for chunk in chunks[1:])
            return checklist_response(
                json.dumps({"outcome": "supported", "evidence_scope": "supplied_group"}), request
            )

    completion = NoCompletion()
    semantic = (
        Verifier()
        if verification_path == "controlled_verdict"
        else AttachmentSemanticEntailmentVerifier(completion, max_output_tokens=8192)
    )
    result = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(semantic_verifier=semantic)
    ).analyze(
        request, produced_at=NOW + timedelta(seconds=3), strategy=AttachmentDraftStrategy(value)
    )
    snapshot = result.artifact.snapshot_result.snapshot
    assert len(
        [
            claim
            for claim in snapshot.verified_claims
            if claim.verification_reason_code == "ANALYSIS_EXACT_EXCERPT_VERIFIED"
        ]
    ) == (1 if verification_path == "selected_input" else 6)
    delivery = AttachmentFullTextDeliveryCoordinator().deliver(
        request.evidence,
        result.artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )
    assert delivery.answer_view is not None
    if verification_path == "whole_input":
        assert completion.calls == 0
        assert (
            snapshot.rejected_claims[0].reason_code
            == "ATTACHMENT_SEMANTIC_VERIFIER_INPUT_BUDGET_EXCEEDED"
        )
        assert not any(document_content(claim.text) for claim in snapshot.verified_claims)
    else:
        assert (
            len(semantic.claims) if verification_path == "controlled_verdict" else completion.calls
        ) == 1
        assert [
            block.label for block in delivery.answer_view.blocks if block.kind == "summary"
        ] == [None]
        if verification_path == "selected_input":
            assert delivery.answer_view.status == "partial"
            assert any(
                item.message
                == "正文中的陈述仅与引用的原文片段逐条核对。附件读取进度可在执行详情中查看。"
                for block in delivery.answer_view.blocks
                if block.kind == "limitations"
                for item in block.items
            )


def test_identical_rows_in_two_sections_are_verified_and_repaired_by_their_own_evidence():
    from app.application.analysis.attachment_draft_review import attachment_draft_review
    from app.application.delivery.attachment_full_text_delivery import (
        AttachmentFullTextDeliveryCoordinator,
    )
    from app.tests.test_attachment_execution_evidence_contract import _payload

    payload = _payload()
    chunks = tuple(
        payload.excerpts[0].model_copy(
            update={
                "chunk_id": f"section-{n}",
                "segment_id": f"part-{n}",
                "text": text,
                "char_end": len(text),
            }
        )
        for n, text in enumerate(["甲班已完成检查", "乙班仅计划检查"])
    )
    request = _request(
        payload=payload.model_copy(
            update={"excerpts": chunks, "processed_chunks": 2, "total_chunks": 2}
        )
    )
    raw = record("fact", "已完成检查")
    raw["record_set"]["rows"] *= 2
    raw["row_source_chunk_ids"] = [["section-0"], ["section-1"]]
    draft = AttachmentAnalysisDraftV1.model_validate({"claims": [raw]})
    refs = {item.candidate.content.chunk_id: item.evidence_id for item in request.evidence.items}

    class LocalVerifier(_SemanticAttachmentVerifier):
        def verify(self, claim, evidence, *, timeout_ms=None):
            self._supported = claim.evidence_ids == (refs["section-0"],)
            decision = super().verify(claim, evidence, timeout_ms=timeout_ms)
            return decision.model_copy(
                update={
                    "reason_code": "ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED"
                    if self._supported
                    else "ATTACHMENT_SEMANTIC_NOT_ENTAILED"
                }
            )

    now = NOW + timedelta(seconds=3)
    result = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(semantic_verifier=LocalVerifier(supported=True))
    ).analyze(request, produced_at=now, strategy=AttachmentDraftStrategy(draft))
    snapshot = result.artifact.snapshot_result.snapshot
    assert len(snapshot.rejected_claims) == 1 and snapshot.rejected_claims[0].evidence_ids == (
        refs["section-1"],
    )
    # This fixture has no coverage provider. Check the row-repair projection separately.
    review = attachment_draft_review(
        draft, result.artifact.model_copy(update={"request_coverage": None}), request.evidence
    )
    assert [(r.candidate_index, r.row_index) for r in review.rejected_records] == [(0, 1)]
    delivery = AttachmentFullTextDeliveryCoordinator().deliver(
        request.evidence, result.artifact, locale="zh-CN", timezone="Asia/Shanghai", observed_at=now
    )
    (table,) = (b for b in delivery.answer_view.blocks if b.kind == "data_table")
    assert table.row_count == 1 and table.binding.evidence_ids == (refs["section-0"],)
    assert any(
        item.message == "表格候选共 2 行，本次通过核验 1 行，其余 1 行未交付。"
        for block in delivery.answer_view.blocks
        if block.kind == "limitations"
        for item in block.items
    )


def test_row_selection_shape_and_legacy_hash_compatibility():
    raw = record("fact", "记录")
    legacy = AttachmentAnalysisDraftV1.model_validate({"claims": [raw]})
    assert "row_source_chunk_ids" not in legacy.claims[0].model_dump()
    for invalid in ([], [[]], [["x", "x"]], [["x"], ["y"]]):
        with pytest.raises(ValidationError):
            AttachmentAnalysisDraftV1.model_validate(
                {"claims": [{**raw, "row_source_chunk_ids": invalid}]}
            )
    outside = AttachmentAnalysisDraftV1.model_validate(
        {"claims": [{**raw, "row_source_chunk_ids": [["unknown"]]}]}
    )
    with pytest.raises(ValueError, match="CHUNK_OUT_OF_SCOPE"):
        AttachmentDraftStrategy(outside).propose(attachment_input())


def test_draft_chunk_selection_maps_only_current_same_source_evidence():
    from app.tests.test_attachment_semantic_analysis_strategy import multi_attachment_input

    source = multi_attachment_input()
    first, other = source.evidence.items[:2]
    ref = first.candidate.content.attachment_ref
    raw = {
        "claims": [
            {
                "source_refs": [ref],
                "source_chunk_ids": [first.candidate.content.chunk_id],
                "document": {"slot": "conclusion", "body": "当前选定原文范围的结论。"},
            }
        ]
    }
    value = AttachmentAnalysisDraftV1.model_validate(raw)
    claims = AttachmentDraftStrategy(value).propose(source).claims
    assert all(claim.evidence_ids == (first.evidence_id,) for claim in claims)
    assert claims[0].text == first.candidate.content.text
    for forged in ["unknown-chunk", first.evidence_id, other.candidate.content.chunk_id]:
        raw["claims"][0]["source_chunk_ids"] = [forged]
        with pytest.raises(ValueError, match="CHUNK_OUT_OF_SCOPE"):
            AttachmentDraftStrategy(AttachmentAnalysisDraftV1.model_validate(raw)).propose(source)
    raw["claims"][0]["source_refs"] = [ref, other.candidate.content.attachment_ref]
    raw["claims"][0]["source_chunk_ids"] = [first.candidate.content.chunk_id]
    with pytest.raises(ValueError, match="CHUNK_OUT_OF_SCOPE"):
        AttachmentDraftStrategy(AttachmentAnalysisDraftV1.model_validate(raw)).propose(source)


def test_selecting_every_current_chunk_does_not_add_partial_range_limitation():
    source = attachment_input()
    value = {
        "claims": [
            {
                "source_refs": [REF],
                "source_chunk_ids": [
                    item.candidate.content.chunk_id for item in source.evidence.items
                ],
                "document": {"slot": "conclusion", "body": "全文结论"},
            }
        ]
    }
    result = AttachmentDraftStrategy(AttachmentAnalysisDraftV1.model_validate(value)).propose(
        source
    )
    assert "ATTACHMENT_SELECTED_RANGE_ONLY" not in result.limitations


@pytest.mark.parametrize("chunk_ids", [[], ["same", "same"]])
def test_draft_rejects_empty_or_duplicate_chunk_selection(chunk_ids):
    with pytest.raises(ValidationError):
        AttachmentAnalysisDraftV1.model_validate(
            {
                "claims": [
                    {
                        "source_refs": [REF],
                        "source_chunk_ids": chunk_ids,
                        "document": {"slot": "conclusion", "body": "结论"},
                    }
                ]
            }
        )


@pytest.mark.parametrize("supported", [True, False])
def test_record_only_draft_with_long_and_short_sources_reaches_independent_verifier(
    monkeypatch, supported
):
    from app.tests import test_attachment_semantic_analysis_strategy as fixtures

    original = fixtures._attachment_envelope

    def with_long_body(**kwargs):
        if kwargs["suffix"] == "b":
            kwargs["text"] += " Practice writing and review the outcome." * 30
        return original(**kwargs)

    monkeypatch.setattr(fixtures, "_attachment_envelope", with_long_body)
    source = fixtures.multi_attachment_input()
    value = record("recommendation", "proposed-practice")
    value["source_refs"] = list(source.directive.subject_refs)
    proposal = AttachmentDraftStrategy(
        AttachmentAnalysisDraftV1.model_validate({"claims": [value]})
    ).propose_document(source)

    class Verifier(_SemanticAttachmentVerifier):
        def verify(self, claim, evidence, *, timeout_ms=None):
            decision = super().verify(claim, evidence, timeout_ms=timeout_ms)
            return decision.model_copy(
                update={
                    "reason_code": "ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED"
                    if supported
                    else "ATTACHMENT_SEMANTIC_NOT_ENTAILED"
                }
            )

    semantic = Verifier(supported=supported)
    result = ClaimVerifierV2(semantic_verifier=semantic).verify(source, proposal.candidates)
    assert len(semantic.calls) == 1, [item.reason_code for item in result.rejected_claims]
    views = verified_attachment_record_views(proposal, result)
    assert bool(views) is supported
    facts = {
        claim.claim_id: claim
        for claim in proposal.candidates.claims
        if claim.verification_mode == "exact_excerpt"
    }
    action = next(
        claim for claim in proposal.candidates.claims if claim.statement_kind == "recommendation"
    )
    assert set(action.evidence_ids) == {
        eid for ref in action.premise_claim_ids for eid in facts[ref].evidence_ids
    }
    originals = {item.evidence_id: item.candidate.content.text for item in source.evidence.items}
    assert all(claim.text == originals[claim.evidence_ids[0]] for claim in facts.values())


@pytest.mark.parametrize("same_title", [True, False])
@pytest.mark.parametrize("reject_advice", [True, False])
def test_record_draft_real_analysis_to_delivery_preserves_verified_rows(same_title, reject_advice):
    from app.application.delivery.attachment_full_text_delivery import (
        AttachmentFullTextDeliveryCoordinator,
    )
    from app.application.delivery.answer_view_projector_v1 import attachment_compatibility_text
    from app.tests.test_attachment_document_template import Verifier

    claims = [record("fact", "source-method"), record("recommendation", "proposed-practice")]
    if not same_title:
        claims[1]["record_set"]["title"] = "补充建议的行动项"
    request = _request()
    result = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(
            semantic_verifier=Verifier(reject_step="proposed-practice" if reject_advice else None),
        )
    ).analyze(
        request,
        produced_at=NOW + timedelta(seconds=3),
        strategy=AttachmentDraftStrategy(
            AttachmentAnalysisDraftV1.model_validate({"claims": claims})
        ),
    )
    delivery = AttachmentFullTextDeliveryCoordinator().deliver(
        request.evidence,
        result.artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )
    assert delivery.answer_view is not None, delivery.reason_codes
    tables = [block for block in delivery.answer_view.blocks if block.kind == "data_table"]
    assert len(tables) == (1 if same_title or reject_advice else 2)
    rows = [tuple(cell.value for cell in row.cells) for block in tables for row in block.rows]
    expected = claims[:1] if reject_advice else claims
    assert rows == [tuple(item["record_set"]["rows"][0]) for item in expected]
    assert all(cell.citation_ids for block in tables for row in block.rows for cell in row.cells)
    assert sum(len(block.binding.claim_ids) for block in tables) == len(expected)
    assert '{"columns"' not in attachment_compatibility_text(delivery.answer_view)
    if reject_advice:
        assert "proposed-practice" not in attachment_compatibility_text(delivery.answer_view)


def test_one_rejected_row_in_one_record_set_preserves_other_rows_and_duplicate_occurrences():
    from app.application.delivery.attachment_full_text_delivery import (
        AttachmentFullTextDeliveryCoordinator,
    )
    from app.tests.test_attachment_document_template import Verifier

    value = record("recommendation", "supported-practice")
    good = list(value["record_set"]["rows"][0])
    bad = [*good[:1], "unsupported-practice", *good[2:]]
    value["record_set"]["rows"] = [good, bad, good]
    request = _request()
    semantic = Verifier(reject_step="unsupported-practice")
    result = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(semantic_verifier=semantic)
    ).analyze(
        request,
        produced_at=NOW + timedelta(seconds=3),
        strategy=AttachmentDraftStrategy(
            AttachmentAnalysisDraftV1.model_validate({"claims": [value]})
        ),
    )
    delivery = AttachmentFullTextDeliveryCoordinator().deliver(
        request.evidence,
        result.artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )
    assert len(semantic.claims) == 3
    assert delivery.answer_view is not None, delivery.reason_codes
    assert delivery.answer_view.status == "partial"
    tables = [block for block in delivery.answer_view.blocks if block.kind == "data_table"]
    assert len(tables) == 1
    assert [tuple(cell.value for cell in row.cells) for row in tables[0].rows] == [
        tuple(good),
        tuple(good),
    ]
    assert len(set(tables[0].binding.claim_ids)) == 2


@pytest.mark.parametrize("tamper", ["value", "source_label", "evidence"])
def test_delivery_rejects_record_cell_tampering_even_with_recomputed_view_hash(tamper):
    from app.application.delivery.attachment_full_text_delivery import (
        AttachmentFullTextDeliveryCoordinator,
    )
    from app.domain.agent_run.analysis_output import AnalysisOutputEnvelopeV1, VerifiedDataViewV1
    from app.tests.test_attachment_document_template import Verifier
    from app.tests.test_attachment_full_text_analysis import _two_chunk_request

    request = _two_chunk_request()
    result = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(semantic_verifier=Verifier())
    ).analyze(
        request,
        produced_at=NOW + timedelta(seconds=3),
        strategy=AttachmentDraftStrategy(
            AttachmentAnalysisDraftV1.model_validate(
                {
                    "claims": [
                        record("fact", "source-method"),
                        record("recommendation", "proposed-practice"),
                    ]
                }
            )
        ),
    )
    artifact = result.artifact
    values = artifact.analysis_output.verified_data_views[0].model_dump(
        exclude={"schema_version", "content_hash"}
    )
    row = values["rows"][1]
    if tamper == "evidence":
        row["cells"][1]["evidence_ids"] = row["cells"][1]["evidence_ids"][:1]
    else:
        row["cells"][3 if tamper == "source_label" else 1]["value"] = "unverified-value"
    changed_view = VerifiedDataViewV1.create(**values)
    changed_output = AnalysisOutputEnvelopeV1.create(
        **artifact.analysis_output.model_dump(
            exclude={"schema_version", "content_hash", "verified_data_views"}
        ),
        verified_data_views=(changed_view,),
    )
    changed = artifact.model_copy(update={"analysis_output": changed_output})
    delivery = AttachmentFullTextDeliveryCoordinator().deliver(
        request.evidence,
        changed,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )
    assert delivery.answer_view is None
    assert "DELIVERY_ATTACHMENT_RECORD_NOT_VERIFIED" in delivery.reason_codes
