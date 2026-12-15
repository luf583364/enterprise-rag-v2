"""Organization repair seams with controlled receipts, not a model-quality benchmark."""

import json
from types import SimpleNamespace as NS

import pytest

from app.application.analysis.attachment_draft_review import attachment_draft_review
from app.application.analysis.attachment_semantic_entailment_verifier import _batch_review_unit
from app.application.analysis.attachment_verification_alignment import review_units
from app.domain.agent_run.attachment_analysis_draft import (
    AttachmentAnalysisDraftV1,
    AttachmentDraftReviewV1,
)
from app.domain.agent_run.attachment_document_template import AttachmentDocumentContentV2
from app.domain.query_routing.hashing import canonical_sha256
from app.schemas.events import AnswerDeltaEvent, DoneEvent
from app.tests.test_attachment_request_coverage_runtime import (
    Completion,
    REF,
    analyze,
    covered_comparisons,
    handoff,
)
from app.tests.test_attachment_revision_read_seam import material
from app.tests.test_bounded_chat_agent import run_agent


def test_clause_context_binds_only_its_title_and_parent_and_survives_batch_aliases():
    doc = AttachmentDocumentContentV2(
        slot="finding",
        title="规则与建议",
        items=[
            {"text": "停用规定", "children": ["异常后必须停止。复核后才能恢复。"]},
            {"text": "整理建议", "children": ["可按日期整理记录。"]},
        ],
    )
    units = review_units(doc, doc.claim_text, "fact")
    by_id = {u["id"]: u for u in units}
    for unit in units:
        paths = [by_id[key]["path"] for key in unit["governing_unit_ids"]]
        if ".children[" in unit["path"]:
            assert paths == [
                "claim.content.title",
                unit["path"].split(".children[", 1)[0] + ".text",
            ]
        projected = _batch_review_unit(unit, "C2.")
        assert projected["governing_unit_ids"] == [
            "C2." + key for key in unit["governing_unit_ids"]
        ]
        assert projected["text"] == unit["text"]
    assert (
        "".join(u["text"] for u in units if u["path"] == "claim.content.items[0].children[0]")
        == doc.items[0].children[0]
    )


@pytest.mark.parametrize("issue", ["repeated_group", "misclassified_rule"])
def test_organization_receipt_locates_existing_content_for_bounded_revision(issue):
    table = {
        "source_refs": [REF],
        "statement_kind": "fact",
        "source_type_column": 2,
        "record_set": {
            "title": "型号比较",
            "columns": ["型号", "时长", "来源"],
            "rows": [["型号一", "4小时", "原文明确"], ["型号二", "6小时", "原文明确"]],
        },
    }
    claims = [table, {**table, "record_set": {**table["record_set"], "title": "试用比较"}}]
    if issue == "misclassified_rule":
        claims = [
            {
                "source_refs": [REF],
                "document": {
                    "slot": "finding",
                    "title": "建议",
                    "body": "出现异常必须停用，复核前不得恢复。",
                },
            }
        ]
    proposal = AttachmentAnalysisDraftV1.model_validate({"claims": claims})
    req = handoff(
        "总结材料并比较型号，区分规定与建议",
        source="型号一为4小时，型号二为6小时。出现异常必须停用，复核前不得恢复。建议按日期整理记录。",
    )

    class Organization(Completion):
        def complete(self, invocation):
            data = json.loads(
                invocation.prompt.split("VERIFICATION_DATA_START\n")[1].split(
                    "\nVERIFICATION_DATA_END"
                )[0]
            )
            if data.get("task") != "request_coverage":
                return super().complete(invocation)
            assert (
                "whole-group repetition" in invocation.prompt
                and "governing headings" in invocation.prompt
            )
            quotes = [
                {"claim_id": c["id"], "field_id": c["answer_fields"][0]["id"]}
                for c in data["candidates"]
            ]
            comparisons = covered_comparisons(
                data["candidates"][0]["id"], data["candidates"][0]["answer_fields"][0]["text"]
            )
            comparisons[3 if issue == "repeated_group" else 4].update(
                outcome="missing",
                answer_quotes=quotes,
                reason="两处重复比较；将独有信息保留在原比较。"
                if issue == "repeated_group"
                else "建议标题将其下停用规定误归为可选建议。",
            )
            return json.dumps(
                {
                    "units": [
                        {
                            "id": u["id"],
                            "completion": "partial",
                            "information_state": "determinate",
                            "comparisons": comparisons,
                        }
                        for u in data["request_units"]
                    ]
                },
                ensure_ascii=False,
            )

    artifact, _, _ = analyze(proposal, Organization(), req)
    review = attachment_draft_review(proposal, artifact, req.evidence)
    assert not review.rejected_records and not review.rejected_documents
    assert review.missing_requirements
    if issue == "repeated_group":
        assert review.coverage_record_coordinates == ((0, 0), (0, 1), (1, 0), (1, 1))
    else:
        assert review.coverage_document_indices == (0,)


@pytest.mark.anyio
async def test_consolidation_preserves_unique_fields_and_unaffected_content_and_reverifies(
    tmp_path,
):
    base_rows = [["型号一", "4小时", "原文明确"], ["型号二", "6小时", "原文明确"]]
    draft = {
        "claims": [
            {
                "source_refs": ["attachment"],
                "statement_kind": "fact",
                "source_type_column": 2,
                "record_set": {
                    "title": "时长与条件",
                    "columns": ["型号", "试用条件", "来源"],
                    "rows": base_rows,
                },
            },
            {
                "source_refs": ["attachment"],
                "statement_kind": "fact",
                "source_type_column": 2,
                "record_set": {
                    "title": "重复比较",
                    "columns": ["型号", "试用条件", "来源"],
                    "rows": [
                        ["型号一", "4小时，限室内", "原文明确"],
                        ["型号二", "6小时，需复核", "原文明确"],
                    ],
                },
            },
            {
                "source_refs": ["attachment"],
                "document": {"slot": "finding", "title": "建议", "body": "出现异常必须停止。"},
            },
            {
                "source_refs": ["attachment"],
                "document": {"slot": "finding", "body": "保修期尚未明确。"},
            },
            {
                "source_refs": ["attachment"],
                "document": {"slot": "finding", "title": "重复信息", "body": "保修期尚未明确。"},
            },
        ]
    }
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
                    coverage_document_indices=(2, 4),
                    coverage_record_coordinates=((0, 0), (0, 1), (1, 0), (1, 1)),
                    allowed_source_refs=("attachment",),
                    missing_requirements=[
                        {
                            "requirement_id": "R1",
                            "requirement": "比较并区分规定与建议",
                            "reason": "整组重复，补充独有条件到原表；修正建议标题。",
                        }
                    ],
                )
            )
        else:
            assert len(candidate.claims) == 3
            assert candidate.claims[0].record_set.rows == (
                ("型号一", "4小时，限室内", "原文明确"),
                ("型号二", "6小时，需复核", "原文明确"),
            )
            assert candidate.claims[1].document.title == "停用规定"
            assert candidate.claims[2] == seen[0].claims[3]
        kwargs["delivery_view_consumer"](
            NS(
                view_model_id="checked",
                status="partial" if len(seen) == 1 else "ready",
                blocks=[],
                citations=(),
            )
        )
        yield AnswerDeltaEvent(content="待修订" if len(seen) == 1 else "经再次核验的正文")
        yield DoneEvent(request_id="test-request", latency_ms=1)

    changes = [
        {
            "candidate_index": 0,
            "row_index": i,
            "cell_updates": [{"column_index": 1, "value": row[1]}],
        }
        for i, row in enumerate(draft["claims"][1]["record_set"]["rows"])
    ]
    changes += [{"candidate_index": 1, "row_index": i, "values": None} for i in range(2)]
    state, inputs, events, _ = await run_agent(
        tmp_path,
        [
            ("read_attachment", {"attachment_ref": "attachment"}),
            ("submit_attachment_analysis", {"draft": draft}),
            (
                "revise_attachment_analysis",
                {"revisions": [{"candidate_index": 3, "document": None}]},
            ),
            (
                "revise_attachment_analysis",
                {
                    "record_revisions": changes,
                    "revisions": [
                        {
                            "candidate_index": 2,
                            "document": {
                                "slot": "finding",
                                "title": "停用规定",
                                "body": "出现异常必须停止。",
                            },
                        },
                        {"candidate_index": 4, "document": None},
                    ],
                },
            ),
        ],
        read_manifest=lambda ref: material(
            ref, "型号一限室内4小时；型号二需复核6小时。异常必须停止。保修期尚未明确。"
        ),
        delegate=delegate,
    )
    refusal = json.loads([m for m in inputs[3]["messages"] if m["role"] == "tool"][-1]["content"])
    assert refusal["status"] == "invalid_parameters" and refusal["side_effects"] is False
    assert len(seen) == 2
    assert [e.content for e in events if e.type == "answer_delta"] == ["经再次核验的正文"]
