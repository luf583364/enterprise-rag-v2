"""Row-shaped model input goes through the existing scoped knowledge verification."""

import json

import pytest
from pydantic import ValidationError

from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.application.analysis.knowledge_semantic_analysis import (
    KnowledgeQuestionAnswerStrategy,
    KnowledgeSemanticEntailmentVerifier,
    knowledge_candidate_number_issues,
)
from app.application.orchestration.knowledge_agent_exchange import validate_proposals
from app.domain.agent_run.knowledge_answer_draft import KnowledgeAnswerDraft, KnowledgeGoalDraft
from app.tests.test_knowledge_semantic_analysis import Completion, knowledge_input


def row(name="年假", unit="半天", eid="e1"):
    return {
        "title": "计量单位",
        "columns": ["类别", "单位"],
        "cells": [name, unit],
        "evidence_ids": [eid],
    }


def draft(*claims):
    return {"answer_kind": "direct_answer", "missing_conditions": [], "claims": list(claims)}


def test_submission_normalizes_only_rows_and_roundtrips_existing_checkpoint():
    text = "### 流程\n1. 提交申请。\n2. 等待审批。"
    table = "| 类别 | 单位 |\n| --- | --- |\n| 类别一 | 单位一 |"
    source = row()
    source.update(subject_id="leave", dimension_id="units", risk_level="low")
    answer = KnowledgeAnswerDraft.model_validate(
        draft(
            source,
            row("病假", "小时", "e2"),
            {"text": text, "evidence_ids": ["e3"]},
            {"text": table, "evidence_ids": ["e4"]},
        )
    )
    serialized = answer.model_dump(mode="json")
    header = "### 计量单位\n| 类别 | 单位 |\n| --- | --- |\n"
    assert serialized["claims"][0] == {
        "text": header + "| 年假 | 半天 |",
        "evidence_ids": ["e1"],
        "subject_id": "leave",
        "dimension_id": "units",
        "risk_level": "low",
    }
    assert [claim.text for claim in answer.claims[1:]] == [header + "| 病假 | 小时 |", text, table]
    assert KnowledgeAnswerDraft.model_validate(serialized).model_dump(mode="json") == serialized
    # The same nested schema is bound by the real submit_knowledge_answer tool.
    assert "KnowledgeTableRowClaim" in KnowledgeGoalDraft.model_json_schema()["$defs"]


@pytest.mark.parametrize(
    "updates",
    [
        {"cells": ["只有一列"]},
        {"cells": ["类别一", "单位一", "多余"]},
        {"columns": [" 名称 ", "名称"]},
        {"cells": ["跨\n行", "天"]},
        {"cells": ["带|分隔", "天"]},
        {"cells": ["反\\斜线", "天"]},
        {"cells": ["**强调**", "天"]},
        {"cells": ["[名称](目标)", "天"]},
        {"cells": [" `代码` ", "天"]},
        {"title": "<em>题目</em>"},
        {"title": " "},
        {"text": "同时提交了两种形式"},
        {"cells": [" ", "天"]},
        {"cells": ["长" * 1800, "天"]},
        {"evidence_ids": []},
        {"evidence_ids": ["e1", "e1"]},
    ],
)
def test_invalid_row_is_rejected_as_a_whole(updates):
    with pytest.raises(ValidationError):
        KnowledgeAnswerDraft.model_validate(draft(row() | updates))


def test_rows_share_the_eight_claim_budget_and_preserve_plain_literals():
    entry = row("型号 [A-1]", "3 < x > 1")
    del entry["title"]
    answer = KnowledgeAnswerDraft.model_validate(draft(entry))
    assert answer.claims[0].text == "| 类别 | 单位 |\n| --- | --- |\n| 型号 [A-1] | 3 < x > 1 |"
    with pytest.raises(ValidationError):
        KnowledgeAnswerDraft.model_validate(draft(*([entry] * 9)))


def test_table_row_values_and_citations_stay_within_their_task_and_evidence():
    material = {
        "tasks": [{"requirement_id": "r", "subject_id": None}],
        "evidence": [
            {
                "requirement_id": "r",
                "evidence_id": "allowed",
                "file_name": "manual",
                "text": "样品阈值为3。",
            },
            {
                "requirement_id": "other",
                "evidence_id": "foreign",
                "file_name": "other",
                "text": "阈值为9。",
            },
        ],
    }
    candidate = {"requirement_id": "r", "answer": draft(row("样品", "9", "foreign"))}
    with pytest.raises(ValueError, match="EVIDENCE_OUT_OF_SCOPE"):
        validate_proposals({"material": material}, [candidate])
    candidate["answer"]["claims"][0]["evidence_ids"] = ["allowed"]
    admitted = validate_proposals({"material": material}, [candidate])
    assert knowledge_candidate_number_issues(material, admitted)[0]["unsupported_numbers"] == ["9"]


def test_direct_provider_rows_are_reviewed_individually_in_one_verification_call():
    value = knowledge_input("年假以半天计。", "病假以小时计。", query="请列出各假期的计量单位。")

    def propose(request):
        evidence = json.loads(request.prompt.split("\n", 1)[1])["EVIDENCE"]
        rows = [
            row("年假", "半天", item["evidence_id"])
            if "年假" in item["text"]
            else row("病假", "小时", item["evidence_id"])
            for item in evidence
        ]
        return json.dumps(draft(*rows), ensure_ascii=False)

    def verify(request):
        contents = json.loads(request.prompt.split("\n", 1)[1])
        claims = contents["CLAIMS"]
        assert len(claims) == 2 and claims[0]["claim_id"] != claims[1]["claim_id"]
        assert claims[0]["evidence_ids"] != claims[1]["evidence_ids"]
        return json.dumps(
            {
                "decisions": [
                    {
                        "claim_id": item["claim_id"],
                        "outcome": "supported",
                        "relevance": "answers_question",
                        "evidence_ids": item["evidence_ids"],
                    }
                    for item in claims
                ]
            }
        )

    completion = Completion(propose, verify)
    proposal = KnowledgeQuestionAnswerStrategy(completion).propose(value)
    result = ClaimVerifierV2(
        semantic_verifier=KnowledgeSemanticEntailmentVerifier(completion)
    ).verify(value, proposal)
    assert {claim.text.splitlines()[-1] for claim in result.verified_claims} == {
        "| 年假 | 半天 |",
        "| 病假 | 小时 |",
    }
    assert [request.operation for request in completion.requests] == [
        "knowledge_answer",
        "knowledge_verify",
    ]
