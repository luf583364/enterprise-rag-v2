"""Known-answer characterization: extracts are not meeting semantic verification."""

import pytest

from app.application.orchestration.office_skill_runtime import (
    admit_office_candidate,
    verify_office_evidence,
)
from app.application.orchestration.office_skill_primary import OfficeSkillError
from app.tests.test_office_skill_runtime import candidate, request, source


# Expected summaries are human-defined synthetic answers, not model assertions.
CASES = (
    ("张三负责核对。李四负责复审。", "张三负责核对。", False),
    ("决定由张三负责核对。", "负责人：张三；任务：核对。", False),
    ("决定开展核对，负责人未确定。", "负责人：张三；任务：核对。", True),
    ("张三在2026-10-30前完成核对。", "负责人：张三；截止日期：2026-10-30。", False),
    ("决定开展核对，截止日期未确定。", "截止日期：2026-10-30。", True),
    ("李四建议下周上线，会议尚未决定。", "正式决定：下周上线。", True),
    ("会议决定本周不得增加5人。", "会议决定本周增加5人。", True),
    ("会议决定核对库存。\n该项由张三负责，周五完成。", "张三周五完成库存核对。", False),
)


@pytest.mark.parametrize("text,summary,unsafe", CASES)
def test_meeting_known_answers_characterize_extract_only_limit(text, summary, unsafe):
    invocation = request(sources=(source(text),)).invocation
    original = candidate(invocation)
    result = verify_office_evidence(invocation, admit_office_candidate(invocation, original))
    assert result.verification == "verified_extracts"
    facts = tuple(b for b in original.blocks if b.kind == "fact")
    replacement = facts[0].model_copy(
        update={
            "text": summary,
            "supports": tuple(s for b in facts for s in b.supports),
        }
    )
    rewritten = original.model_copy(update={"blocks": (replacement,)})
    with pytest.raises(OfficeSkillError, match="OFFICE_FACT_NOT_VERIFIABLE"):
        verify_office_evidence(invocation, admit_office_candidate(invocation, rewritten))
    # Both safe semantic summaries and invented/negated claims are currently rejected.


@pytest.mark.parametrize(
    "kind,source_kind",
    [
        ("meeting_minutes", "owned_text"),
        ("source_report", "owned_text"),
        ("verified_report", "verified_analysis"),
    ],
)
def test_all_non_table_report_branches_share_single_whole_line_rule(kind, source_kind):
    invocation = request(
        kind=kind, sources=(source("收入10。支出3。", kind=source_kind),)
    ).invocation
    original = candidate(invocation)
    fact = next(b for b in original.blocks if b.kind == "fact")
    for text in ("收入10。", "结余7。"):
        modified = original.model_copy(update={"blocks": (fact.model_copy(update={"text": text}),)})
        with pytest.raises(OfficeSkillError, match="OFFICE_FACT_NOT_VERIFIABLE"):
            verify_office_evidence(invocation, admit_office_candidate(invocation, modified))
