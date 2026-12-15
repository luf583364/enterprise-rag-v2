from hashlib import sha256

import pytest

from app.domain.evidence.document_content_policy import allows_undated_content
from app.domain.query_routing.hashing import resolved_slot_ref
from app.domain.query_routing.route_plan import EvidenceRequirement, GoalConstraintRefV1, GoalSpecV2


def _goal(query, purpose="document_content"):
    return GoalSpecV2(
        goal_id="goal:knowledge",
        ordinal=1,
        domain="knowledge",
        goal_type="knowledge.question_answer",
        objective=query,
        standalone_query=query,
        confidence=0.95,
        requirement_id="requirement:knowledge",
        requirement_span_ref={
            "start": 0,
            "end": len(query),
            "text_sha256": sha256(query.encode()).hexdigest(),
        },
        output_intent="answer",
        document_answer_purpose=purpose,
        evidence_requirements=(
            EvidenceRequirement(
                requirement_id="evidence:knowledge", evidence_kind="governed_document"
            ),
        ),
    )


@pytest.mark.parametrize(
    "query",
    [
        "公司的年休假制度是什么？",
        "解释差旅政策中的报销条款",
        "质量标准中怎样检验产品？",
        "What does the company's leave policy say?",
    ],
)
def test_policy_document_content_does_not_claim_current_business_validity(query):
    assert allows_undated_content(_goal(query), query=query, enabled=True)
    assert not allows_undated_content(_goal(query), query=query, enabled=False)
    for purpose in (None, "business_validity"):
        assert not allows_undated_content(_goal(query, purpose), query=query, enabled=True)


@pytest.mark.parametrize(
    "query",
    [
        "现行年休假制度是什么？",
        "最新差旅政策",
        "该标准现在是否有效？",
        "2025年的年休假制度",
        "GQ3522 在 2025 年的指标",
        "FY2025Q1 的指标",
        "本月适用的报销政策",
        "What is the current leave policy?",
    ],
)
def test_content_purpose_cannot_erase_explicit_temporal_words(query):
    assert not allows_undated_content(_goal(query), query=query, enabled=True)


def test_model_number_does_not_make_a_document_question_date_sensitive():
    query = "表中型号 AB1234 的强度是多少？只按原表回答。"
    goal = _goal(query, purpose=None)
    goal = goal.model_copy(
        update={
            "constraint_refs": (
                GoalConstraintRefV1(
                    kind="business_identifier",
                    resolved_ref=resolved_slot_ref("business_identifier", "AB1234"),
                    origin_requirement_id=goal.requirement_id,
                ),
            )
        }
    )
    assert allows_undated_content(goal, query=query, enabled=True)
    assert not allows_undated_content(goal, query="2025 年 " + query, enabled=True)
    assert not allows_undated_content(goal, query=query.replace("AB1234", "XY1234"), enabled=True)


@pytest.mark.parametrize(
    "change",
    [
        {"time_scope": "2025-01-01/2025-12-31"},
        {"freshness_requirement": "latest"},
        {"granularity": "month"},
    ],
)
def test_content_purpose_cannot_erase_resolved_evidence_conditions(change):
    query = "公司的年休假制度是什么？"
    goal = _goal(query)
    goal = goal.model_copy(
        update={"evidence_requirements": (goal.evidence_requirements[0].model_copy(update=change),)}
    )
    assert not allows_undated_content(goal, query=query, enabled=True)


@pytest.mark.parametrize("kind", ["time", "version", "business_identifier", "comparison_basis"])
def test_content_purpose_cannot_override_formal_constraints(kind):
    query = "公司的年休假制度是什么？"
    goal = _goal(query).model_copy(
        update={
            "constraint_refs": (
                GoalConstraintRefV1(
                    kind=kind,
                    resolved_ref="resolved:condition",
                    origin_requirement_id="requirement:knowledge",
                ),
            )
        }
    )
    assert not allows_undated_content(goal, query=query, enabled=True)
