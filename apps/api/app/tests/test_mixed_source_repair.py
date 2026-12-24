"""A source formatting retry cannot silently discard an independent request."""

from copy import deepcopy
import json

import pytest

from app.domain.agent_run.understanding import MultiGoalUnderstandingError, SalesReviewWindow
from app.domain.context.rewriter import LlmSemanticUnderstander
from app.tests.test_semantic_task_context import Generator, proposal


SALE = "business.descriptive_analysis"
QA = "knowledge.question_answer"
ORDER = "business.order.lookup"
REPORT = "delivery.report_request"


def _mixed(reverse=False, knowledge="查内部资料的防汛规定。"):
    sales = "核对2025年8月销售额；"
    parts = [(sales, SALE, "summary"), (knowledge, QA, "answer")]
    if reverse:
        parts.reverse()
    query = "".join(text for text, _, _ in parts)
    fixed = proposal(query, SALE, output="summary")
    fixed["requirements"] = []
    start = 0
    for text, goal, output in parts:
        item = proposal(text, goal, output=output)["requirements"][0]
        item["span"] = {"start": start, "end": start + len(text)}
        if goal == QA:
            item["document_answer_purpose"] = "document_content"
        fixed["requirements"].append(item)
        start += len(text)
    invalid = deepcopy(fixed)
    invalid["requirements"][0 if reverse else 1]["source_category"] = "内部资料"
    return query, invalid, fixed


def _read(query, model, **options):
    reader = LlmSemanticUnderstander(
        model, contract_version="v2", analysis_clarification_enabled=True
    )
    return json.loads(
        reader.generate(query, [], semantic_goals=(SALE, QA, ORDER, REPORT), **options)
    )


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    "text,channel",
    [
        ("请检索知识库中关于换班的规定。", "知识库"),
        ("另外请从内部知识库里查停工流程。", "内部知识库"),
        ("同时根据企业知识库的记录核实报销限额。", "企业知识库"),
    ],
)
def test_echoed_channel_stays_bound_to_exact_knowledge_goal(reverse, text, channel):
    from app.domain.query_routing.semantic_task_context import SemanticTaskCandidateV1

    query, raw, canonical = _mixed(reverse, text)
    index = 0 if reverse else 1
    raw["requirements"][index].update(source_category=channel, objective=text)
    canonical["requirements"][index].update(objective=text)
    # The wire schema still rejects any multi-goal category, including an echo.
    with pytest.raises(ValueError, match="mixed_source_category"):
        SemanticTaskCandidateV1.model_validate(raw)
    model = Generator([raw])
    result = _read(query, model)
    assert len(model.calls) == 1 and result == _read(query, Generator([canonical]))
    goal = result["goal_candidates"][index]
    assert goal["standalone_query"] == goal["objective"] == text
    assert goal["goal_type"] == QA and goal["document_answer_purpose"] == "document_content"
    assert not goal["subject_mentions"] and not goal["per_goal_constraints"]


@pytest.mark.parametrize(
    "text,changes",
    [
        ("查人力知识库里的申诉流程。", {}),
        ("别查知识库中的补贴规定。", {}),
        ("查知识库里的《假勤规定》。", {}),
        ("查知识库或附件中的申诉流程。", {}),
        ("查知识库里的设备手册。", {"objective": "查设备手册"}),
        ("查知识库里的设备手册。", {"source_category": "设备手册"}),
        ("查知识库里的设备手册。", {"document_answer_purpose": "business_validity"}),
        ("查知识库里的设备手册。", {"depends_on": [1]}),
        ("查知识库里的设备手册。", {"confidence": 0.99}),
        ("查知识库里的设备手册。", {"subjects": [{"subject_id": "a", "label": "设备"}]}),
        ("查知识库里的设备手册。", {"constraints": [{"kind": "time", "value_candidate": "本月"}]}),
    ],
)
def test_named_or_unproven_channel_is_not_projected(text, changes):
    query, raw, _ = _mixed(knowledge=text)
    raw["requirements"][1].update({"objective": text, "source_category": "知识库"} | changes)
    model = Generator([raw, raw])
    with pytest.raises(MultiGoalUnderstandingError):
        _read(query, model)
    assert len(model.calls) == 2


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("compact", [False, True])
def test_one_source_repair_can_fix_all_spans_and_keep_the_original_work(reverse, compact):
    query, invalid, fixed = _mixed(reverse)
    expected = _read(query, Generator([fixed]))
    repaired = deepcopy(fixed)
    if compact:
        invalid["requirements"][1]["span"]["start"] -= 1
        repaired["requirement_cut_ids"] = [repaired["requirements"][0]["span"]["end"]]
        for item in repaired["requirements"]:
            del item["span"]
    model = Generator([invalid, repaired])
    assert _read(query, model) == expected
    assert len(model.calls) == 2
    assert "mixed_source_category" in model.calls[1]
    if compact:
        assert "requirement_cut_ids" in model.calls[1]
    goals = expected["goal_candidates"]
    assert len(goals) == 2 and {item["goal_type"] for item in goals} == {SALE, QA}
    assert "".join(item["standalone_query"] for item in goals) == query


@pytest.mark.parametrize("fault", ["drop", "change", "promote_unmapped", "repeat"])
def test_source_repair_cannot_erase_replace_or_authorize_another_goal(fault):
    query, invalid, repaired = _mixed()
    if fault == "drop":
        repaired = proposal(query, SALE, output="summary")
    elif fault == "change":
        repaired["requirements"][1].update(goal_type=ORDER, document_answer_purpose=None)
    elif fault == "promote_unmapped":
        invalid["requirements"][1].update(goal_type=None, unmapped_reason="SEMANTIC_UNCERTAIN")
    else:
        repaired = invalid
    model = Generator([invalid, repaired])
    with pytest.raises(MultiGoalUnderstandingError):
        _read(query, model)
    assert len(model.calls) == 2


@pytest.mark.parametrize("fault", ["source_moved", "objective_changed"])
def test_source_repair_cannot_move_literal_or_erase_it_from_objective(fault):
    query, invalid, repaired = _mixed()
    sales, knowledge = repaired["requirements"]
    if fault == "source_moved":
        sales["span"]["end"] = knowledge["span"]["start"] = query.index("防汛")
    else:
        knowledge["objective"] = "查防汛规定"
    model = Generator([invalid, repaired])
    with pytest.raises(MultiGoalUnderstandingError):
        _read(query, model)
    assert len(model.calls) == 2


@pytest.mark.parametrize("context", ["knowledge_context", "attachment_context"])
def test_channel_adapter_cannot_enable_mixed_execution_in_a_selected_resource_context(context):
    text = "从知识库里查访客登记时间。"
    query, raw, _ = _mixed(knowledge=text)
    raw["requirements"][1].update(source_category="知识库", objective=text)
    model = Generator([raw, raw])
    with pytest.raises(MultiGoalUnderstandingError):
        _read(query, model, **{context: True})
    assert len(model.calls) == 2


def test_unrepresentable_source_still_occupies_its_original_requirement():
    query, invalid, repaired = _mixed()
    repaired["requirements"][1].update(
        goal_type=None, document_answer_purpose=None, unmapped_reason="UNREGISTERED_GOAL"
    )
    model = Generator([invalid, repaired])
    result = _read(query, model)
    assert len(model.calls) == 2
    (unmapped,) = result["unmapped_requirements"]
    assert (unmapped["ordinal"], unmapped["safe_reason_code"]) == (2, "UNREGISTERED_GOAL")
    assert [item["goal_type"] for item in result["goal_candidates"]] == [SALE]


@pytest.mark.parametrize("dependency", [[1], [], [2]])
def test_source_repair_keeps_the_requested_report_inputs(dependency):
    query, invalid, repaired = _mixed()
    tail = "请据第一项汇总生成报告。"
    for proposal_data in (invalid, repaired):
        proposal_data["requirements"].append(
            {
                "goal_type": REPORT,
                "output_intent": "report",
                "span": {"start": len(query), "end": len(query + tail)},
                "depends_on": [1],
            }
        )
        proposal_data["desired_output"] = "report"
    repaired["requirements"][-1]["depends_on"] = dependency
    model = Generator([invalid, repaired])
    if dependency == [1]:
        report = _read(query + tail, model)["goal_candidates"][-1]
        assert report["depends_on_candidate_ids"] == ["g1"]
    else:
        with pytest.raises(MultiGoalUnderstandingError):
            _read(query + tail, model)
    assert len(model.calls) == 2


def test_after_pending_reply_no_attempt_remains_for_source_repair():
    query, invalid, repaired = _mixed()
    model = Generator([invalid, repaired])
    with pytest.raises(MultiGoalUnderstandingError):
        _read(query, model, sales_review=SalesReviewWindow(after_reply=True))
    assert len(model.calls) == 1


@pytest.mark.parametrize("after_reply", [False, True])
def test_format_repair_and_reply_interpretation_each_exhaust_the_review_budget(after_reply):
    query = "查2025年八月销售额"
    task = proposal(query, SALE, output="summary")
    model = Generator([task] if after_reply else [task | {"confidence": 5.0}, task])
    window = SalesReviewWindow(after_reply=after_reply)
    _read(query, model, sales_review=window)
    assert window.scope and window.scope.permits_candidate
    assert not window.can_review
    assert not window.verify(query, has_comparison=False)
    assert len(model.calls) == (1 if after_reply else 2)


@pytest.mark.parametrize("outcome", ["agree", "disagree", "timeout", "denied"])
def test_sales_review_is_consumed_before_calling_the_model(outcome):
    query = "查2025年八月销售额"
    model = Generator([proposal(query, SALE, output="summary")])
    window = SalesReviewWindow()
    assert not window.verify(query, has_comparison=False)
    _read(query, model, sales_review=window)
    assert window.can_review
    if outcome == "disagree":
        model.sales_review["operation"] = "period_change"
    elif outcome == "timeout":
        model.sales_review = TimeoutError()
    elif outcome == "denied":
        model.sales_review = PermissionError()
    if outcome == "denied":
        with pytest.raises(PermissionError):
            window.verify(query, has_comparison=False)
    else:
        assert window.verify(query, has_comparison=False) is (outcome == "agree")
    assert not window.can_review
    assert not window.verify(query, has_comparison=False)
    assert len(model.calls) == 2


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("compact", [False, True])
def test_disordered_requirement_spans_use_the_existing_repair_attempt(reverse, compact):
    query, _, fixed = _mixed(reverse)
    expected = _read(query, Generator([fixed]))
    invalid = deepcopy(fixed)
    left, right = invalid["requirements"]
    left["span"], right["span"] = right["span"], left["span"]
    if compact:
        fixed["requirement_cut_ids"] = [fixed["requirements"][0]["span"]["end"]]
        for item in fixed["requirements"]:
            del item["span"]
    model = Generator([invalid, fixed])
    assert _read(query, model) == expected
    assert len(model.calls) == 2


@pytest.mark.parametrize("reverse", [False, True])
def test_source_repair_cannot_swap_the_text_between_unchanged_goal_types(reverse):
    query, invalid, repaired = _mixed(reverse)
    left, right = repaired["requirements"]
    left["span"], right["span"] = right["span"], left["span"]
    model = Generator([invalid, repaired])
    with pytest.raises(MultiGoalUnderstandingError):
        _read(query, model)
    assert len(model.calls) == 2


def test_requirement_order_allows_a_punctuation_gap_and_an_unmapped_first_item():
    query, _, candidate = _mixed(reverse=True)
    first, second = candidate["requirements"]
    first.update(goal_type=None, document_answer_purpose=None, unmapped_reason="SEMANTIC_UNCERTAIN")
    first["span"]["end"] -= 1
    assert query[first["span"]["end"] : second["span"]["start"]] == "。"
    model = Generator([candidate])
    result = _read(query, model)
    assert result["unmapped_requirements"][0]["ordinal"] == 1
    assert result["goal_candidates"][0]["ordinal"] == 2
    assert len(model.calls) == 1
