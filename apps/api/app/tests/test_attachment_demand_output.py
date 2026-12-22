"""Controlled candidate/verification tests; these do not claim real-model quality."""

import json
from datetime import timedelta

import pytest

from app.application.analysis.attachment_full_text_analysis import (
    AttachmentFullTextAnalysisCoordinator,
)
from app.application.delivery.attachment_full_text_delivery import (
    AttachmentFullTextDeliveryCoordinator,
)
from app.application.analysis.attachment_semantic_analysis_strategy import (
    AttachmentSemanticAnalysisStrategy,
)
from app.application.delivery.answer_view_projector_v1 import (
    DeterministicAnswerViewProjectorV1,
    attachment_compatibility_text,
)
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.application.delivery.delivery_incremental_stream_v1 import delivery_chunks
from app.application.delivery.delivery_planner_v1 import _attachment_finding_groups
from app.domain.agent_run.analysis_handoff import AnalysisHandoffRequestV2
from app.domain.agent_run.attachment_analysis_draft import AttachmentAnalysisDraftV1
from app.domain.agent_run.attachment_request_coverage import (
    AttachmentRequestCoverageV1,
    AttachmentRequirementCoverageV1,
    request_coverage_units,
)
from app.domain.agent_run.attachment_document_template import (
    ATTACHMENT_OUTPUT_POLICY_VERSION,
    AttachmentDocumentContentV2,
    document_content,
)
from app.domain.agent_run.claims import ClaimScopeV2, EvidenceReferenceV2, VerifiedClaimV2
from app.tests._evidence_ingress_fixtures import NOW
from app.tests.test_attachment_document_template import Verifier
from app.tests.test_attachment_full_text_analysis import _request
from app.tests.test_attachment_execution_evidence_contract import _payload
from app.tests.test_attachment_semantic_analysis_strategy import QueueCompletion


MATERIALS = [
    ("采购说明.docx", "验收期限为到货后五天。资料缺失时暂停验收。"),
    ("排班说明.txt", "交接期限为换班前十分钟。记录缺失时暂停交接。"),
]
REQUESTS = [
    ("期限是什么？直接回答，不要表格，不要生成文件。", "fact"),
    ("只告诉我材料里规定的期限。", "fact"),
    ("总结这份材料，只要三句话。", "summary"),
    ("请概括材料内容，不用提出建议。", "summary"),
    ("诊断资料缺失的风险，给出依据和建议。", "diagnosis"),
    ("有哪些问题，基于什么，接下来可以怎么做？", "diagnosis"),
    ("请用表格列出要求，不要生成文件。", "table"),
    ("详细报告：保留范围、要求、处理建议三个章节和全部条件。", "report"),
]


def case(query, shape, material=MATERIALS[0], *, reject=False, coverage_missing=False):
    payload = _payload()
    payload = payload.model_copy(
        update={
            "excerpts": (
                payload.excerpts[0].model_copy(
                    update={
                        "file_name": material[0],
                        "text": material[1],
                        "char_end": len(material[1]),
                    }
                ),
            )
        }
    )
    original = _request(payload=payload)
    directive = original.directive.model_copy(update={"resolved_query": query})
    request = AnalysisHandoffRequestV2.create(
        **{
            **original.model_dump(mode="python"),
            "directive": directive,
            "directive_decision": original.directive_decision.model_copy(
                update={"directive_ref": directive.to_ref()}
            ),
        }
    )
    eid = request.evidence.items[0].evidence_id
    first, second = material[1].split("。")[:2]

    def document(role, slot, body, title="", audience=""):
        return {
            "role": role,
            "evidence_ids": [eid],
            "document": {
                "slot": slot,
                "body": body,
                "title": title,
                "audience": audience,
            },
        }

    facts = [document("finding", "finding", first + "。")]
    if shape == "parallel":
        facts = [
            document("finding", "finding", part + "。") for part in material[1].split("。") if part
        ]
    if shape in {"summary", "diagnosis", "report"}:
        facts.append(document("finding", "finding", second + "。"))
    if shape == "summary":
        facts.append(document("overview", "conclusion", "材料明确了期限及资料条件。"))
    if shape in {"diagnosis", "report"}:
        facts.append(
            document("action", "recommendation", "建议提前核对资料是否齐全。", audience="读者")
        )
    if shape == "report":
        facts[0]["document"]["title"] = "范围与期限"
        facts[1]["document"]["title"] = "要求及限制"
    if shape == "table":
        facts = [
            {
                "role": "finding",
                "evidence_ids": [eid],
                "record_set": {
                    "title": "要求",
                    "columns": ["项目", "要求"],
                    "rows": [["期限", first], ["条件", second]],
                },
            }
        ]
    if shape == "dsh":
        facts = [
            document("overview", "conclusion", "材料规定了验收期限和暂停条件。"),
            document("overview", "overview", "本说明涉及采购验收。", title="文件概览"),
            {
                "role": "finding",
                "evidence_ids": [eid],
                "record_set": {
                    "title": "内容总结",
                    "columns": ["事项", "规定"],
                    "rows": [["期限", first], ["条件", second]],
                },
            },
            document("finding", "finding", second + "。", title="核心发现"),
            document("action", "recommendation", "建议先核对资料是否齐全。", audience="读者"),
        ]
    completion = QueueCompletion(json.dumps({"claims": facts}, ensure_ascii=False))

    class CheckedVerifier(Verifier):
        def review_request_coverage(self, analysis_input, candidates, *, timeout_ms=None):
            assert analysis_input.directive.resolved_query == query
            return AttachmentRequestCoverageV1(
                analysis_input_hash=analysis_input.analysis_input_hash,
                candidate_set_hash=candidates.candidate_set_hash,
                items=tuple(
                    AttachmentRequirementCoverageV1(
                        requirement_id=key,
                        requirement=text,
                        status="unfulfilled" if coverage_missing else "answered",
                        explanation="Controlled missing requirement" if coverage_missing else None,
                        claim_ids=tuple(
                            c.claim_id
                            for c in candidates.claims
                            if c.verification_mode
                            in {"semantic_entailment", "premise_bound_interpretation"}
                        ),
                    )
                    for key, text in request_coverage_units(analysis_input.directive)
                ),
            )

    analysis = AttachmentFullTextAnalysisCoordinator(
        strategy=AttachmentSemanticAnalysisStrategy(completion, document_template_enabled=True),
        verifier=ClaimVerifierV2(
            semantic_verifier=CheckedVerifier(reject_step=first + "。" if reject else None)
        ),
    ).analyze(request, produced_at=NOW + timedelta(seconds=3))
    assert query in completion.requests[0].prompt
    if analysis.artifact is None:
        return analysis, None
    delivered = AttachmentFullTextDeliveryCoordinator(
        projector=DeterministicAnswerViewProjectorV1(attachment_document_template_enabled=True)
    ).deliver(
        request.evidence,
        analysis.artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )
    if not reject and not coverage_missing:
        assert delivered.answer_view is not None, (
            delivered.reason_codes,
            analysis.analysis_output.limitations,
        )
    return analysis, delivered.answer_view


@pytest.mark.parametrize("material", MATERIALS)
@pytest.mark.parametrize("query,shape", REQUESTS)
def test_user_task_survives_candidate_verification_delivery_stream_and_history(
    query, shape, material
):
    analysis, view = case(query, shape, material)
    assert view is not None, analysis.reason_codes
    assert view.status == "ready"
    assert any(
        c.capability_id == ATTACHMENT_OUTPUT_POLICY_VERSION and c.enabled for c in view.capabilities
    )
    assert not view.artifacts
    assert all(b.kind not in {"artifact", "actions"} for b in view.blocks)
    text = attachment_compatibility_text(view)
    assert "文件概览" not in text and "核心发现" not in text
    assert (any(b.kind == "data_table" for b in view.blocks)) == (shape == "table")
    assert ("补充建议" in text) == (shape in {"diagnosis", "report"})
    if shape == "fact":
        assert len([b for b in view.blocks if b.kind in {"key_findings", "summary"}]) == 1
    if shape == "summary":
        assert text.count("。") == 3
    if shape == "report":
        assert "范围与期限" in text and "要求及限制" in text
    assert view.citations and all(c.file_name == material[0] for c in view.citations)
    assert type(view).model_validate_json(view.model_dump_json()) == view
    chunks = list(delivery_chunks(view, version="delivery-stream.v2"))
    assert chunks[0].payload.capabilities == view.capabilities
    whole = [e.payload.block for e in chunks if e.payload.operation == "block"]
    assert whole == [
        b for b in view.blocks if b.kind in {"key_findings", "limitations", "citations", "refusal"}
    ]


def test_parallel_attachment_facts_keep_individual_bindings_in_one_list():
    values = ["阅览室八点开放。", "访客可借两本。", "电子资料免费。"]
    analysis, view = case("说明阅览室的规定", "parallel", ("摘录.txt", "".join(values)))
    (group,) = [b for b in view.blocks if b.kind == "key_findings"]
    assert group.label is None
    assert [i.text for i in group.items] == values
    assert group.binding.claim_ids == tuple(i.claim_id for i in group.items)
    # Original excerpts also appear in the snapshot as coverage evidence, not findings.
    verified = analysis.artifact.snapshot_result.snapshot.verified_claims
    assert group.binding.claim_ids == tuple(
        c.claim_id for c in verified if document_content(c.text)
    )
    assert len(verified) > len(group.items)
    assert all(i.citation_ids == group.citation_ids and i.evidence_ids for i in group.items)
    assert "\n".join("- " + v for v in values) in attachment_compatibility_text(view)
    assert type(view).model_validate_json(view.model_dump_json()) == view
    assert group in [
        e.payload.block
        for e in delivery_chunks(view, version="delivery-stream.v2")
        if e.payload.operation == "block"
    ]


def test_numbered_steps_in_attachments_are_not_turned_into_another_list():
    values = ["1. 取件。", "2. 检查包装。", "3. 签字。"]
    _, view = case("说明收件流程", "parallel", ("手册.txt", "".join(values)))
    assert [b.items[0].text for b in view.blocks if b.kind == "key_findings"] == values
    assert "- 1." not in attachment_compatibility_text(view)


def test_attachment_lists_do_not_bridge_other_sections_scopes_or_sources():
    def fact(index, *, source="a", subject="area", title=""):
        return VerifiedClaimV2(
            claim_id=f"c{index}",
            statement_kind="fact",
            text=AttachmentDocumentContentV2(
                slot="finding", title=title, body=f"开放时间为{index}点。"
            ).claim_text,
            scope=ClaimScopeV2(subject_refs=(subject,)),
            evidence_refs=(
                EvidenceReferenceV2(evidence_id=source, evidence_hash="a" * 64, requirement_id="r"),
            ),
        )

    def groups(claims, *, chat=True, exclude=None):
        profiles = {c.claim_id: document_content(c.text) for c in claims}
        selected = tuple(c for c in claims if c.claim_id != exclude)
        return list(_attachment_finding_groups(claims, selected, profiles, chat=chat))

    claims = tuple(fact(i) for i in range(13))
    assert groups(claims) == [claims[:12], claims[12:]]
    assert groups(claims[:3], chat=False) == [(c,) for c in claims[:3]]
    assert groups(claims[:4], exclude="c1") == [(claims[0],), (claims[2],), (claims[3],)]
    for middle in (fact(1, subject="other"), fact(1, source="b"), fact(1, title="其他条件")):
        assert groups((claims[0], middle, claims[2])) == [(claims[0],), (middle,), (claims[2],)]


def test_missing_required_content_and_rejected_fact_cannot_become_ready():
    for options in ({"reject": True}, {"coverage_missing": True}):
        analysis, view = case(*REQUESTS[0], **options)
        assert view is None or view.status != "ready"


def test_dsh_summary_keeps_verified_reading_order_in_chat_stream_and_history():
    _, view = case("总结采购说明", "dsh")
    assert view is not None and view.status == "ready"
    restored = type(view).model_validate_json(view.model_dump_json())
    text = attachment_compatibility_text(restored)
    labels = ["材料规定了验收期限和暂停条件。", "文件概览", "内容总结", "核心发现", "补充建议"]
    assert [text.index(label) for label in labels] == sorted(text.index(label) for label in labels)
    table = next(block for block in view.blocks if block.kind == "data_table")
    assert len(table.rows) == 2 and table.citation_ids and not view.artifacts
    chunks = list(delivery_chunks(view, version="delivery-stream.v2"))
    assert chunks[0].payload.capabilities == view.capabilities


def test_single_fact_draft_keeps_source_validation_without_mandatory_report_slots():
    claim = {"source_refs": ["attachment-a"], "document": {"slot": "finding", "body": "五天。"}}
    draft = AttachmentAnalysisDraftV1.model_validate({"claims": [claim]})
    assert len(draft.claims) == 1
    with pytest.raises(ValueError):
        AttachmentAnalysisDraftV1.model_validate({"claims": [{**claim, "source_refs": []}]})
