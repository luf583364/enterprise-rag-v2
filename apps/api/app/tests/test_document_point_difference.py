"""Only unambiguous, separately bound observations can support a point difference."""

from types import SimpleNamespace

import pytest

from app.application.analysis.goal_document_analysis import (
    _analyze_point_difference,
    _metric_operand,
)
from app.domain.agent_run.execution_result import Freshness, TemporalScope
from app.domain.evidence.freshness import DOCUMENT_CONTENT_DATE_UNREVIEWED
from app.domain.query_routing.intent_taxonomy import (
    bound_point_difference,
    document_point_difference,
)


QUERY = "对比《第一期.pdf》与《第二期.pdf》，后者的A利用率比前者高多少个百分点？"


@pytest.mark.parametrize(
    "query",
    [
        QUERY.replace("百分点", "%"),
        QUERY.replace("对比", "全文对比"),
        QUERY.replace("与《第二期.pdf》", ""),
        "不要" + QUERY,
        QUERY + "并总结观点",
        "比较两份文件有何不同？",
    ],
)
def test_other_requests_are_not_point_lookups(query):
    assert document_point_difference(query) is None


def test_metric_matches_only_one_observed_rate_per_document():
    subject = SimpleNamespace(subject_id="first", display_label="甲.pdf")

    def item(text):
        return SimpleNamespace(
            subject_refs=("first",), content=SimpleNamespace(file_name="甲.pdf", text=text)
        )

    correct = item("产线：本期A利用率为81.2%（+1%）。BA利用率为65%。")
    assert _metric_operand([correct], subject, "A利用率")[1] is correct
    assert _metric_operand([correct, item("A利用率为50%。")], subject, "A利用率") is None
    for text in [
        "预计A利用率为50%。",
        "BA利用率为6%。",
        "A利用率为6%至7%。",
        "A利用率为20吨。",
        "预测：本期A利用率为37%。",
        "A利用率为44%（目标值）",
    ]:
        assert _metric_operand([item(text)], subject, "A利用率") is None


@pytest.mark.parametrize(
    ("first", "last", "delta", "direction"),
    [
        ("23.40", "21.10", "-2.30", "低"),
        ("10.12", "11.13", "1.01", "高"),
        ("70", "70", "0", "相同"),
    ],
)
def test_calculated_claim_retains_two_subjects_citations_and_unknown_date(
    request_case, first, last, delta, direction
):
    from app.domain.query_routing.route_plan import GoalSubjectRefV1

    original = request_case.entries[0]
    subjects = tuple(
        GoalSubjectRefV1(subject_id=str(i), display_label=name)
        for i, name in enumerate(("第一期.pdf", "第二期.pdf"))
    )
    goal = original.goal.model_copy(
        update=dict(
            subjects=subjects,
            standalone_query=QUERY,
            document_answer_purpose="document_content",
            depends_on_goal_ids=(),
            output_intent="answer",
        )
    )
    entry = original.model_copy(update={"goal": goal})
    metric = bound_point_difference(goal)
    assert metric == "A利用率"
    items = tuple(
        SimpleNamespace(
            goal_id=goal.goal_id,
            subject_refs=(s.subject_id,),
            evidence_id=f"e{i}",
            evidence_hash=str(i) * 64,
            content=SimpleNamespace(
                file_name=s.display_label, file_id=f"file{i}", text=f"A利用率为{v}%。"
            ),
            freshness=Freshness(status="unknown", reason_code=DOCUMENT_CONTENT_DATE_UNREVIEWED),
            temporal_scope=TemporalScope(),
        )
        for i, (s, v) in enumerate(zip(subjects, (first, last)))
    )
    status = SimpleNamespace(
        goal_id=goal.goal_id, evidence_ids=("e0", "e1"), citation_ids=("c0", "c1")
    )
    req = SimpleNamespace(
        evidence_view=SimpleNamespace(items=items[::-1]),
        status_batch=SimpleNamespace(entries=(status,)),
    )
    result = _analyze_point_difference(req, entry, request_case.budget, metric)
    (claim,) = result.verified_claims
    (calc,) = result.calculations
    assert claim.calculation_ref == calc.calculation_id and calc.result == delta
    assert direction in claim.text and calc.input_evidence_ids == ("e0", "e1")
    lead, operands = claim.text.split("。", 1)
    assert metric in lead and direction in lead and delta.lstrip("-") + " 个百分点" in lead
    assert operands.index(first + "%") <= operands.rindex(last + "%")
    assert result.limitation_codes == (DOCUMENT_CONTENT_DATE_UNREVIEWED,)
    with pytest.raises(ValueError, match="calculation"):
        type(result).model_validate({**result.model_dump(), "calculations": []})
    req.evidence_view.items = items[:1]
    assert _analyze_point_difference(req, entry, request_case.budget, metric).outcome == "refused"


@pytest.fixture
def request_case(tmp_path, monkeypatch):
    from app.tests.test_goal_catalog_dependent_delivery import _run

    return _run(tmp_path, monkeypatch)[3][0].analysis_request


def test_initial_and_revised_fact_eligibility_uses_current_evidence_and_goal():
    from app.application.conversation.chat_service import _allow_partial_knowledge_facts

    goal = SimpleNamespace(
        goal_type="knowledge.question_answer",
        output_intent="answer",
        document_answer_purpose="document_content",
        depends_on_goal_ids=(),
        subjects=tuple(SimpleNamespace(display_label=f"{i}.pdf") for i in ("第一期", "第二期")),
        standalone_query=QUERY,
    )
    handoff = SimpleNamespace(route=SimpleNamespace(goals=(goal,)))
    status = SimpleNamespace(outcome="ready", entries=(SimpleNamespace(outcome="ready"),))

    def eligible(enabled=True, synthesis=True):
        return _allow_partial_knowledge_facts(handoff, status, enabled=enabled, synthesis=synthesis)

    assert bound_point_difference(goal) and not eligible() and not eligible(synthesis=False)
    goal.standalone_query = "《第一期.pdf》和《第二期.pdf》分别列出完工时间"
    assert eligible() and not eligible(enabled=False)
    status.entries[0].outcome = "insufficient"
    assert not eligible()
    status.entries[0].outcome = "ready"
    status.outcome = "partial"
    assert not eligible()
    status.outcome = "ready"
    assert eligible()
    for intent in ("summary", "comparison"):
        goal.output_intent = intent
        assert not eligible() and eligible(synthesis=False)
    goal.output_intent = "document_catalog"
    assert not eligible(synthesis=False)
    goal.output_intent = "answer"
    goal.depends_on_goal_ids = ("other",)
    assert not eligible()
