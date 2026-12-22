from hashlib import sha256

import pytest

from app.domain.evidence.document_content_policy import allows_undated_content
from app.domain.query_routing.hashing import resolved_slot_ref
from app.domain.evidence.candidates import DocumentSupportContent
from app.domain.query_routing.route_plan import (
    EvidenceRequirement,
    GoalConstraintRefV1,
    GoalSpecV2,
    GoalSubjectRefV1,
)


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


def test_historical_comparison_requires_both_markets_both_years_and_binding():
    query = "2021年全球材料市场报告中，船舶和航空两个市场相较2020年分别怎样变化？"
    goal = _goal(query).model_copy(
        update={
            "subjects": (GoalSubjectRefV1(subject_id="s", display_label="原件.pdf"),),
        }
    )
    text = "2021年，船舶市场比2020年同比增长了3%。航空市场2021年全球数据与2020年保持零增长。"
    content = DocumentSupportContent(
        excerpt_id="ex",
        source_type="chunk",
        text=text,
        knowledge_base_id="kb",
        file_id="doc",
        file_name="原件.pdf",
    )
    assert allows_undated_content(goal, query=query, enabled=True, bound_content=content)
    assert not allows_undated_content(goal, query=query, enabled=True)
    assert not allows_undated_content(goal, query=query, enabled=False, bound_content=content)
    assert not allows_undated_content(
        goal, query="当前" + query, enabled=True, bound_content=content
    )
    for other in (
        text.split("。")[0],
        text.replace("全球", "中国"),
        text.replace("2020", "2019"),
        text.replace("同比", "预计"),
        text + text,
        text.replace("航空", "船舶"),
    ):
        assert not allows_undated_content(
            goal,
            query=query,
            enabled=True,
            bound_content=content.model_copy(update={"text": other}),
        )


def test_undated_specification_list_requires_same_bound_row_and_exact_request_scope():
    query = "仅查西厂型号 QP35，列出《材料表》中它的所有规格及各自强度。"
    goal = _goal(query).model_copy(
        update={
            "output_intent": "list",
            "subjects": (GoalSubjectRefV1(subject_id="s", display_label="材料表.xlsx"),),
            "constraint_refs": (
                GoalConstraintRefV1(
                    kind="business_identifier",
                    resolved_ref=resolved_slot_ref("business_identifier", "QP35"),
                    origin_requirement_id="requirement:knowledge",
                ),
            ),
        }
    )
    row = DocumentSupportContent(
        excerpt_id="ex",
        source_type="chunk",
        text="row",
        knowledge_base_id="kb",
        file_id="doc",
        file_name="材料表.xlsx",
        sheet_name="西厂",
        table_id="t",
        row_id="r2",
    )
    assert allows_undated_content(goal, query=query + "\n" + query, enabled=True, bound_content=row)
    assert not allows_undated_content(goal, query=query, enabled=False, bound_content=row)
    assert not allows_undated_content(goal, query=query, enabled=True)
    for change in (
        {"file_name": "其他.xlsx"},
        {"sheet_name": "东厂"},
        {"row_id": None},
        {"table_id": None},
    ):
        assert not allows_undated_content(
            goal, query=query, enabled=True, bound_content=row.model_copy(update=change)
        )
    for change in (
        {"constraint_refs": ()},
        {"document_answer_purpose": None},
        {"depends_on_goal_ids": ("other",)},
        {"subjects": ()},
    ):
        assert not allows_undated_content(
            goal.model_copy(update=change), query=query, enabled=True, bound_content=row
        )
    for variant in (
        query.replace("QP35", "QP36"),
        query.replace("西厂", "东厂"),
        query.replace("强度", "密度"),
        "当前" + query,
        "统计所有型号的规格",
    ):
        assert not allows_undated_content(
            goal, query=variant + "\n" + query, enabled=True, bound_content=row
        )
        assert not allows_undated_content(
            goal.model_copy(update={"standalone_query": variant}),
            query=query,
            enabled=True,
            bound_content=row,
        )
