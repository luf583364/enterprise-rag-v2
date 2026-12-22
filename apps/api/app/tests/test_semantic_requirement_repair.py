"""Bounded requirement repair preserves the source and the original task."""

import copy
import json

import pytest

from app.domain.agent_run.understanding import MultiGoalUnderstandingError
from app.domain.context.rewriter import LlmSemanticUnderstander
from app.tests.test_semantic_task_context import Generator, proposal


def partition_proposals():
    sales = "查青栖设备在2026年10月的销售订单；"
    shipments = "再查这些订单对应的运单；"
    knowledge = "说明《运输规定》中的交接要求，请简短回答并保留引用。"
    query = sales + shipments + knowledge
    goals = ("business.customer_orders", "business.order_shipments", "knowledge.question_answer")
    base = proposal(query)
    cuts = [len(sales), len(sales + shipments)]
    boundaries = [0, *cuts, len(query)]
    requirements = [
        {
            "goal_type": goal,
            "span": {"start": boundaries[index], "end": boundaries[index + 1]},
            "depends_on": [1] if index == 1 else [],
            "output_intent": "answer",
        }
        for index, goal in enumerate(goals)
    ]
    valid = {**base, "requirements": requirements}
    invalid = copy.deepcopy(valid)
    invalid["requirements"][1]["span"]["start"] -= 2
    repaired = copy.deepcopy(valid)
    for item in repaired["requirements"]:
        item.pop("span")
    repaired["requirement_cut_ids"] = cuts
    return query, goals, invalid, repaired


def test_partition_repairs_original_dependencies_and_covers_presentation():
    query, goals, invalid, repaired = partition_proposals()
    generator = Generator([invalid, repaired])
    result = json.loads(
        LlmSemanticUnderstander(generator, contract_version="v2").generate(
            query,
            [],
            semantic_goals=goals,
        )
    )
    candidates = result["goal_candidates"]
    assert [item["goal_type"] for item in candidates] == list(goals)
    spans = [item["requirement_span"] for item in candidates]
    assert spans[0]["start"] == 0 and spans[-1]["end"] == len(query)
    assert all(left["end"] == right["start"] for left, right in zip(spans, spans[1:]))
    assert candidates[1]["depends_on_candidate_ids"] == ["g1"]
    assert "请简短回答并保留引用" in query[spans[-1]["start"] : spans[-1]["end"]]
    assert len(generator.calls) == 2
    assert "requirement_cut_ids" not in generator.calls[0]
    assert "requirement_cut_ids" in generator.calls[1]


@pytest.mark.parametrize(
    "fault",
    [
        "unoffered",
        "reversed",
        "duplicate",
        "bool",
        "span",
        "changed_goal",
        "missing_goal",
        "subject_outside",
        "subject_mismatch",
        "shared",
    ],
)
def test_partition_cannot_change_goals_or_supply_unverified_positions(fault):
    query, goals, invalid, repaired = partition_proposals()
    cuts = repaired["requirement_cut_ids"]
    if fault == "unoffered":
        cuts[0] = 1
    elif fault == "reversed":
        cuts.reverse()
    elif fault == "duplicate":
        cuts[1] = cuts[0]
    elif fault == "bool":
        cuts[0] = True
    elif fault == "span":
        repaired["requirements"][0]["span"] = {"start": 0, "end": cuts[0]}
    elif fault == "changed_goal":
        repaired["requirements"][0]["goal_type"] = "conversation.social_reply"
    elif fault == "missing_goal":
        repaired["requirements"].pop()
    elif fault in {"subject_outside", "subject_mismatch"}:
        target = 1 if fault == "subject_outside" else 0
        repaired["requirements"][target]["subjects"] = [
            {
                "subject_id": "buyer",
                "label": "青栖设备" if fault == "subject_outside" else "其他设备",
                "span": {"start": 1, "end": 5},
            },
        ]
    elif fault == "shared":
        repaired["shared_constraints"] = [{}]
    generator = Generator([invalid, repaired])
    with pytest.raises(MultiGoalUnderstandingError, match="SEMANTIC_TASK_CANDIDATE_INVALID"):
        LlmSemanticUnderstander(generator, contract_version="v2").generate(
            query, [], semantic_goals=goals
        )
    assert len(generator.calls) == 2


def test_partition_is_not_accepted_without_an_offered_repair():
    query, goals, _, repaired = partition_proposals()
    generator = Generator([repaired, repaired])
    with pytest.raises(MultiGoalUnderstandingError, match="SEMANTIC_TASK_CANDIDATE_INVALID"):
        LlmSemanticUnderstander(generator, contract_version="v2").generate(
            query, [], semantic_goals=goals
        )
    assert len(generator.calls) == 2


def test_repair_keeps_explicit_spans_available_when_goal_decomposition_changes():
    query, goals, invalid, _ = partition_proposals()
    valid = proposal(query, "knowledge.question_answer")
    generator = Generator([invalid, valid])
    result = json.loads(
        LlmSemanticUnderstander(generator, contract_version="v2").generate(
            query,
            [],
            semantic_goals=goals,
        )
    )
    assert len(result["goal_candidates"]) == 1
    assert result["goal_candidates"][0]["requirement_span"]["end"] == len(query)
