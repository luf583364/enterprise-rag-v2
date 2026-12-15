"""Bounded document-template tests; no network or production database access."""

from datetime import timedelta
import json
from pathlib import Path

import pytest
import yaml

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
from app.core.config import FeatureFlags
from app.domain.agent_run.attachment_document_proposal import (
    AttachmentRecordSetV1,
    AttachmentDocumentProposalV1,
    verified_attachment_record_views,
)
from app.domain.agent_run.analysis_verification import SemanticVerificationDecisionV1
from app.domain.agent_run.attachment_document_template import AttachmentDocumentContentV2
from app.domain.agent_run.attachment_request_coverage import (
    AttachmentRequestCoverageV1,
    AttachmentRequirementCoverageV1,
    request_coverage_units,
)
from app.tests._analysis_v2_fixtures import attachment_input
from app.tests._evidence_ingress_fixtures import NOW
from app.tests.test_attachment_full_text_analysis import _request
from app.tests.test_attachment_semantic_analysis_strategy import (
    QueueCompletion,
    multi_attachment_input,
)
from app.tests._configuration_surface_fixtures import configuration_surface_path


RECORDS = {
    "title": "各类请假证明要求",
    "columns": ["请假类型", "需提交证明材料", "提交时点/方式"],
    "rows": [[f"测试假别{i}", f"证明材料{i}原件", f"结束后{i}个工作日"] for i in range(1, 6)],
}


def legacy_proposal_response(evidence_id):
    def claim(role, text, **extra):
        return dict(role=role, text=text, evidence_ids=[evidence_id], **extra)

    return json.dumps(
        {
            "claims": [
                claim(
                    "overview",
                    "本文件规定年休假与请假材料。\n\n文件涵盖三类要求：\n6.4 年休假规定：天数和取消条件。\n6.5 请假证明：材料及时点。\n7 考勤异常：无出勤记录。",
                ),
                claim(
                    "finding",
                    "年休假天数按累计工龄分档：\n满1年不满10年：5天\n满10年不满20年：10天\n满20年及以上：15天\n（法定休假日及休息日不计入）",
                ),
                claim(
                    "finding",
                    "年休假取消条件：\n事假累计20天以上\n病假按工龄分档：\n  满1年不满10年：2个月以上\n  满10年不满20年：3个月以上",
                ),
                claim(
                    "finding",
                    "年休假清零与放弃机制：\n个人原因导致剩余，视为放弃。\n次年春节法定假期结束时清零。",
                ),
                claim("finding", "各类请假证明要求", record_set=RECORDS),
                claim("finding", "考勤异常认定：\n事前未申请且事后未批准，视为无出勤记录。"),
                claim("action", "员工端：\n建议提前安排休假。\n建议保存证明材料原件。"),
                claim("action", "HR端：\n建议提醒员工申请休假。\n建议建立材料核验台账。"),
            ]
        },
        ensure_ascii=False,
    )


def proposal_response(evidence_id):
    old = json.loads(legacy_proposal_response(evidence_id))["claims"]
    result = []

    def add(role, slot, body="", title="", items=(), audience="", premises=(), note=""):
        from app.domain.agent_run.attachment_document_template import AttachmentDocumentContentV2

        content = AttachmentDocumentContentV2(
            slot=slot, title=title, body=body, items=items, audience=audience, note=note
        )
        result.append(
            dict(
                role=role,
                text=body or title,
                evidence_ids=[evidence_id],
                document=content.model_dump(mode="json"),
                premise_finding_indices=list(premises),
            )
        )

    first, overview = old[0]["text"].split("\n\n", 1)
    add("overview", "conclusion", first, premises=(0, 1, 2, 3, 4))
    lines = overview.splitlines()
    add("overview", "overview", lines[0], items=lines[1:], premises=(0, 3, 4))
    for item in old[1:6]:
        if item.get("record_set"):
            result.append(item)
        else:
            lines = item["text"].splitlines()
            children = []
            note = ""
            for line in lines[1:]:
                if line.startswith("（"):
                    note = line
                elif line.startswith("  "):
                    children[-1]["children"].append(line.strip())
                else:
                    children.append({"text": line, "children": []})
            add("finding", "finding", title=lines[0].rstrip("："), items=children, note=note)
    for item in old[6:]:
        audience, *steps = item["text"].splitlines()
        for index, step in enumerate(steps):
            add(
                "action",
                "recommendation",
                step,
                audience=audience.rstrip("："),
                premises=(2,) if index == 0 else (3,),
            )
    return json.dumps({"claims": result}, ensure_ascii=False)


class Verifier:
    verifier_id = "document-test"
    verifier_version = "v1"

    def __init__(self, reject_records=False, reject_step=None):
        self.reject_records = reject_records
        self.reject_step = reject_step
        self.claims = []

    def verify(self, claim, evidence, *, timeout_ms=None):
        self.claims.append(claim.text)
        supported = not (self.reject_records and claim.text.startswith('{"columns"'))
        supported = supported and not (self.reject_step and self.reject_step in claim.text)
        return SemanticVerificationDecisionV1(
            outcome="supported" if supported else "unsupported",
            evidence_ids=claim.evidence_ids if supported else (),
            reason_code="ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED"
            if supported
            else "ATTACHMENT_SEMANTIC_ENTAILMENT_UNSUPPORTED",
            verifier_id=self.verifier_id,
            verifier_version=self.verifier_version,
        )


class _DocumentResultVerifier(Verifier):
    def review_request_coverage(self, analysis_input, candidates, *, timeout_ms=None):
        # This fixture scripts coverage only for its complete, fixed document;
        # the shared truth-only Verifier must still expose a missing port elsewhere.
        assert analysis_input.directive.resolved_query == _request().directive.resolved_query
        expected = {
            (
                AttachmentDocumentContentV2.model_validate(item["document"]).claim_text
                if item.get("document")
                else AttachmentRecordSetV1.model_validate(item["record_set"]).claim_text
            )
            for item in json.loads(proposal_response(analysis_input.evidence.items[0].evidence_id))[
                "claims"
            ]
        }
        visible = tuple(
            claim
            for claim in candidates.claims
            if claim.verification_mode in {"semantic_entailment", "premise_bound_interpretation"}
        )
        assert {claim.text for claim in visible} == expected
        return AttachmentRequestCoverageV1(
            analysis_input_hash=analysis_input.analysis_input_hash,
            candidate_set_hash=candidates.candidate_set_hash,
            items=tuple(
                AttachmentRequirementCoverageV1(
                    requirement_id=key,
                    requirement=text,
                    status="answered",
                    claim_ids=tuple(claim.claim_id for claim in visible),
                )
                for key, text in request_coverage_units(analysis_input.directive)
            ),
        )


def document_result(*, reject_records=False, reject_step=None, projector_template=True):
    request = _request()
    completion = QueueCompletion(proposal_response(request.evidence.items[0].evidence_id))
    verifier = _DocumentResultVerifier(reject_records, reject_step)
    result = AttachmentFullTextAnalysisCoordinator(
        strategy=AttachmentSemanticAnalysisStrategy(completion, document_template_enabled=True),
        verifier=ClaimVerifierV2(semantic_verifier=verifier),
    ).analyze(request, produced_at=NOW + timedelta(seconds=3))
    assert result.artifact is not None
    delivery = AttachmentFullTextDeliveryCoordinator(
        projector=DeterministicAnswerViewProjectorV1(
            attachment_document_template_enabled=projector_template
        ),
    ).deliver(
        request.evidence,
        result.artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )
    assert delivery.answer_view is not None, delivery.reason_codes
    return result, delivery.answer_view, verifier


def test_verified_record_table_and_grouped_outline_preserve_all_values_and_order():
    result, view, verifier = document_result()
    assert view.status == "ready"
    assert result.artifact.request_coverage.failure_code is None
    assert not result.artifact.request_coverage.missing(
        {claim.claim_id for claim in result.artifact.snapshot_result.snapshot.verified_claims}
    )
    records = AttachmentRecordSetV1.model_validate(RECORDS)
    assert records.claim_text in verifier.claims
    assert len(result.analysis_output.verified_data_views) == 1
    table = next(block for block in view.blocks if block.kind == "data_table")
    assert [column.label for column in table.columns] == RECORDS["columns"]
    assert [[cell.value for cell in row.cells] for row in table.rows] == RECORDS["rows"]
    assert all(cell.citation_ids for row in table.rows for cell in row.cells)
    assert [b.label for b in view.blocks[:8]] == [
        None,
        None,
        None,
        None,
        None,
        "各类请假证明要求",
        None,
        "补充建议 · 员工端",
    ]
    assert "- 满1年不满10年：5天" in view.blocks[2].items[0].text
    assert "  - 满1年不满10年：2个月以上" in view.blocks[3].items[0].text
    assert "\n\n（法定休假日及休息日不计入）" in view.blocks[2].items[0].text
    assert view.blocks[7].items[0].text == "建议提前安排休假。"
    assert view.blocks[8].label == "补充建议 · HR端"
    assert records.claim_text not in attachment_compatibility_text(view)


def test_rejected_record_removes_entire_table_without_publishing_unverified_cells():
    result, view, _ = document_result(reject_records=True)
    assert result.analysis_output.verified_data_views == ()
    assert view.status == "partial"
    assert not any(block.kind == "data_table" for block in view.blocks)
    assert "证明材料1原件" not in attachment_compatibility_text(view)
    assert any(block.kind == "limitations" for block in view.blocks)


def test_record_schema_rejects_missing_cells_and_tampered_claim_binding():
    with pytest.raises(ValueError, match="rectangular"):
        AttachmentRecordSetV1(title="table", columns=("a", "b"), rows=(("one",),))
    analysis_input = attachment_input()
    proposal = AttachmentSemanticAnalysisStrategy(
        QueueCompletion(proposal_response(analysis_input.evidence.items[0].evidence_id)),
        document_template_enabled=True,
    ).propose_document(analysis_input)
    changed = proposal.model_dump()
    changed["records"][0]["record_set"]["title"] = "unverified title"
    with pytest.raises(ValueError, match="complete candidate Claim"):
        AttachmentDocumentProposalV1.model_validate(changed)
    verification = ClaimVerifierV2(semantic_verifier=Verifier()).verify(
        analysis_input, proposal.candidates
    )
    wrong = verification.model_copy(update={"candidate_set_hash": "f" * 64})
    with pytest.raises(ValueError, match="bind the proposal"):
        verified_attachment_record_views(proposal, wrong)


def test_disabled_strategy_preserves_plain_findings_and_rejects_new_record_shape():
    analysis_input = attachment_input()
    raw = proposal_response(analysis_input.evidence.items[0].evidence_id)
    disabled = AttachmentSemanticAnalysisStrategy(QueueCompletion(raw)).propose_document(
        analysis_input
    )
    assert disabled.records == ()
    assert "ATTACHMENT_RECORDS_DISABLED" in disabled.candidates.reason_codes
    payload = json.loads(legacy_proposal_response(analysis_input.evidence.items[0].evidence_id))
    for claim in payload["claims"]:
        claim.pop("record_set", None)
    legacy = AttachmentSemanticAnalysisStrategy(
        QueueCompletion(json.dumps(payload))
    ).propose_document(analysis_input)
    assert legacy.records == ()
    assert legacy.candidates.claims


def test_document_template_flag_default_safe_and_configuration_mirrors(monkeypatch):
    flag = "FF_V2_ATTACHMENT_DOCUMENT_TEMPLATE_V1"
    key = "attachment_document_template_v1"
    monkeypatch.delenv(flag, raising=False)
    assert getattr(FeatureFlags(_env_file=None), key) is False
    root = Path(__file__).resolve().parents[4]
    assert f"{flag}=false" in (root / ".env.example").read_text(encoding="utf8")
    assert f"{flag}=true" in (configuration_surface_path(root, ".env")).read_text(encoding="utf8")
    for profile, expected in [("example", False), ("local", True)]:
        config = yaml.safe_load(
            (
                configuration_surface_path(root, f"apps/api/config/application.{profile}.yaml")
            ).read_text(encoding="utf8")
        )
        assert config["feature_flags"][key] is expected


def test_equal_table_values_in_two_attachments_keep_separate_claim_and_evidence_bindings():
    analysis_input = multi_attachment_input()
    raw = json.dumps(
        {
            "claims": [
                dict(
                    role="finding",
                    text="材料要求",
                    record_set=RECORDS,
                    evidence_ids=[item.evidence_id],
                )
                for item in analysis_input.evidence.items
            ]
        },
        ensure_ascii=False,
    )
    payload = json.loads(raw)
    summaries = json.loads(proposal_response(analysis_input.evidence.items[0].evidence_id))[
        "claims"
    ][:2]
    for claim in summaries:
        claim["evidence_ids"] = [item.evidence_id for item in analysis_input.evidence.items]
        claim["premise_finding_indices"] = [0, 1]
    payload["claims"] = summaries + payload["claims"]
    raw = json.dumps(payload)
    proposal = AttachmentSemanticAnalysisStrategy(
        QueueCompletion(raw), document_template_enabled=True
    ).propose_document(analysis_input)
    assert len(proposal.records) == 2
    assert len({record.claim_id for record in proposal.records}) == 2
    verification = ClaimVerifierV2(semantic_verifier=Verifier()).verify(
        analysis_input, proposal.candidates
    )
    views = verified_attachment_record_views(proposal, verification)
    assert len(views) == 2
    assert views[0].subject_refs != views[1].subject_refs
    assert views[0].rows[0].cells[0].evidence_ids != views[1].rows[0].cells[0].evidence_ids


def test_compatibility_text_keeps_one_core_heading_and_prompts_at_end():
    _, view, _ = document_result()
    text = attachment_compatibility_text(view)
    assert "## 核心发现" not in text
    assert "### 各类请假证明要求" in text
    assert "考勤异常认定" in text
    assert text.index("各类请假证明要求") < text.index("补充建议")
    assert "## 补充建议 · 员工端" in text and "## 补充建议 · HR端" in text


def test_document_prompt_keeps_premise_linking_server_owned():
    analysis_input = attachment_input()
    completion = QueueCompletion(proposal_response(analysis_input.evidence.items[0].evidence_id))
    AttachmentSemanticAnalysisStrategy(completion, document_template_enabled=True).propose_document(
        analysis_input
    )
    prompt = completion.requests[0].prompt
    assert "attachment-document.v2" in prompt
    assert "ONE actionable step" in prompt
    assert "Do not output premise_finding_indices" in prompt


def test_one_rejected_hr_step_does_not_delete_other_steps_or_audiences():
    _, view, verifier = document_result(reject_step="建议建立材料核验台账。")
    hr = next(block for block in view.blocks if block.label == "补充建议 · HR端")
    assert [item.text for item in hr.items] == ["建议提醒员工申请休假。"]
    assert next(block for block in view.blocks if block.label == "补充建议 · 员工端").items
    assert "建议建立材料核验台账。" not in attachment_compatibility_text(view)
    assert view.status == "partial"
    assert len([text for text in verifier.claims if '"slot":"recommendation"' in text]) == 4
    assert attachment_compatibility_text(view).index("限制说明") > attachment_compatibility_text(
        view
    ).index("HR端")


def test_same_verified_analysis_has_identical_delivery_at_different_observation_times():
    result, original, _ = document_result()
    replay = AttachmentFullTextDeliveryCoordinator(
        projector=DeterministicAnswerViewProjectorV1(attachment_document_template_enabled=True),
    ).deliver(
        _request().evidence,
        result.artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=40),
    )
    assert replay.answer_view.model_dump_json() == original.model_dump_json()
    expired = AttachmentFullTextDeliveryCoordinator().deliver(
        _request().evidence,
        result.artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(days=1),
    )
    assert expired.answer_view is None


def test_typed_template_rejects_grouped_steps_and_missing_summary_slots():
    from app.application.analysis.attachment_semantic_analysis_strategy import _ProposalPayload

    payload = json.loads(proposal_response("evidence-a"))
    payload["claims"][-1]["document"]["body"] = "建议一\n建议二"
    with pytest.raises(ValueError, match="separately"):
        _ProposalPayload.model_validate(payload)
    payload = json.loads(proposal_response("evidence-a"))
    payload["claims"].pop(0)
    assert _ProposalPayload.model_validate(payload).claims


def test_typed_prompts_share_server_derived_premises_and_closed_shapes():
    from app.application.analysis.attachment_semantic_analysis_strategy import (
        _map_prompt,
        _reduce_prompt,
        _repair_prompt,
    )

    analysis_input = attachment_input()
    for prompt in (
        _map_prompt("summarize", analysis_input.evidence.items, document_template=True),
        _reduce_prompt("summarize", (), document_template=True),
        _repair_prompt('{"claims":[]}', document_template=True),
    ):
        assert "No slot is mandatory" in prompt
        assert "Do not output premise_finding_indices" in prompt
        assert "server binds selected sources to complete exact facts" in prompt
        assert "at most four distinct audiences" in prompt
        assert "omit title/note/items" in prompt
        assert "EXACTLY ONE of document or record_set" in prompt
        assert "never emit both" in prompt
        assert "Omit default schema_version" in prompt
        assert "document.audience is REQUIRED and nonempty" in prompt
        assert '"audience":"source-supported audience"' in prompt
        assert "role overview|finding|action, text" not in prompt
        assert "must contain only role, text" not in prompt


def test_interpretation_premises_are_derived_from_shared_evidence_not_model_indices():
    analysis_input = attachment_input()
    payload = json.loads(proposal_response(analysis_input.evidence.items[0].evidence_id))
    payload["claims"][0]["premise_finding_indices"] = [7, 7]
    proposal = AttachmentSemanticAnalysisStrategy(
        QueueCompletion(json.dumps(payload)),
        document_template_enabled=True,
    ).propose_document(analysis_input)
    conclusion = next(
        claim for claim in proposal.candidates.claims if '"slot":"conclusion"' in claim.text
    )
    finding_ids = {
        claim.claim_id
        for claim in proposal.candidates.claims
        if claim.statement_kind == "fact" and claim.verification_mode == "semantic_entailment"
    }
    complete_source_fact_ids = {
        claim.claim_id
        for claim in proposal.candidates.claims
        if claim.verification_mode == "exact_excerpt"
        and claim.text == analysis_input.evidence.items[0].candidate.content.text
    }
    assert complete_source_fact_ids
    assert set(conclusion.premise_claim_ids) == complete_source_fact_ids
    assert proposal.records[0].claim_id in finding_ids


@pytest.mark.parametrize("indices", [[], [6], [0, 0], [8]])
def test_model_premise_indices_are_ignored_without_repair(indices):
    analysis_input = attachment_input()
    valid = proposal_response(analysis_input.evidence.items[0].evidence_id)
    payload = json.loads(valid)
    payload["claims"][0]["premise_finding_indices"] = indices
    completion = QueueCompletion(json.dumps(payload))
    proposal = AttachmentSemanticAnalysisStrategy(
        completion,
        document_template_enabled=True,
    ).propose_document(analysis_input)
    assert proposal.candidates.outcome == "ready"
    assert [request.operation for request in completion.requests] == ["proposal_map"]
    interpretations = [
        claim
        for claim in proposal.candidates.claims
        if claim.verification_mode == "premise_bound_interpretation"
    ]
    assert interpretations and all(claim.premise_claim_ids for claim in interpretations)


def test_schema_diagnostics_do_not_echo_unknown_error_messages_or_extra_fields():
    from pydantic import ValidationError
    from app.application.analysis.attachment_semantic_analysis_strategy import (
        _ProposalPayload,
        _validation_signature,
        _repair_prompt,
    )

    private = "private-attachment-field-or-secret"
    assert _validation_signature(ValueError(private)) == "validation_error"
    assert private not in _repair_prompt("{}", error=ValueError(private))
    payload = json.loads(proposal_response("evidence-a"))
    payload["claims"][0]["document"][private] = private
    with pytest.raises(ValidationError) as error:
        _ProposalPayload.model_validate(payload)
    signature = _validation_signature(error.value)
    assert "document.<unknown_field>:extra_forbidden" in signature
    assert private not in signature


def test_omitting_default_fields_preserves_typed_proposal_and_record_content():
    from app.application.analysis.attachment_semantic_analysis_strategy import _ProposalPayload

    payload = json.loads(proposal_response("evidence-a"))
    original = _ProposalPayload.model_validate(payload)
    for claim in payload["claims"]:
        if not claim.get("document"):
            continue
        claim.pop("text", None)
        claim["document"] = {
            key: value
            for key, value in claim["document"].items()
            if key != "schema_version" and value not in ("", [])
        }
        for item in claim["document"].get("items", []):
            if not item["children"]:
                item.pop("children")
    compact = _ProposalPayload.model_validate(payload)
    assert [claim.verification_text for claim in compact.claims] == [
        claim.verification_text for claim in original.claims
    ]
    assert [claim.premise_finding_indices for claim in compact.claims] == [
        claim.premise_finding_indices for claim in original.claims
    ]


@pytest.mark.parametrize("body", ["", "a nonempty but redundant shell"])
def test_record_and_document_mixed_shape_is_rejected_with_safe_diagnostics(body):
    from pydantic import ValidationError
    from app.application.analysis.attachment_semantic_analysis_strategy import (
        _ProposalPayload,
        _validation_signature,
    )

    payload = json.loads(proposal_response("evidence-a"))
    record = next(claim for claim in payload["claims"] if claim.get("record_set"))
    record["document"] = {"slot": "finding", "title": "topic", "body": body}
    with pytest.raises(ValidationError) as error:
        _ProposalPayload.model_validate(payload)
    signature = _validation_signature(error.value)
    assert ("document_empty" if not body else "document_role_mismatch") in signature


@pytest.mark.parametrize("audience", [None, "", "   "])
def test_recommendation_audience_cannot_be_omitted_or_blank_and_gets_one_repair(audience):
    analysis_input = attachment_input()
    valid = proposal_response(analysis_input.evidence.items[0].evidence_id)
    payload = json.loads(valid)
    action = next(claim for claim in payload["claims"] if claim["role"] == "action")
    if audience is None:
        action["document"].pop("audience")
    else:
        action["document"]["audience"] = audience
    invalid = json.dumps(payload)
    completion = QueueCompletion(invalid, invalid)
    proposal = AttachmentSemanticAnalysisStrategy(
        completion,
        document_template_enabled=True,
    ).propose_document(analysis_input)
    assert proposal.candidates.reason_codes == (
        "ATTACHMENT_SEMANTIC_PROPOSAL_REPAIR_RESPONSE_INVALID",
    )
    assert [request.operation for request in completion.requests] == [
        "proposal_map",
        "proposal_repair",
    ]
    assert (
        "recommendation_shape"
        in completion.requests[1].prompt.split("SCHEMA_ERRORS: ")[1].splitlines()[0]
    )
