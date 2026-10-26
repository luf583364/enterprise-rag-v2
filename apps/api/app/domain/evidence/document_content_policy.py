"""Owner-approved eligibility for ordinary document-content answers."""

import re
from app.domain.query_routing.route_plan import GoalSpecV2


# Conservative request-level exclusion also catches dates the model omitted.
_DATE_SENSITIVE_CONTENT = re.compile(
    r"最新|当前|现在|目前|近期|最近|截至|截止|今年|去年|本月|上月|今天|昨天|"
    r"有效|生效|失效|废止|现行|统计|同比|环比|销量|销售额|"
    r"\d{4}|\d{1,2}\s*[月日]|季度|年度|星期|周报|"
    r"\b(latest|current|now|today|recent|effective|valid|statistics|as\s+of)\b",
    re.IGNORECASE,
)
_POLICY_DOCUMENT_TERMS = re.compile(r"政策|制度|标准|\bpolicy\b", re.IGNORECASE)


def allows_undated_content(goal: GoalSpecV2, *, query: str, enabled: bool) -> bool:
    text = query + "\n" + goal.standalone_query
    return (
        enabled
        and goal.goal_type == "knowledge.question_answer"
        and goal.output_intent == "answer"
        and goal.document_answer_purpose != "business_validity"
        and not goal.depends_on_goal_ids
        and not any(ref.kind != "entity" for ref in goal.constraint_refs)
        and bool(goal.evidence_requirements)
        and all(
            req.evidence_kind == "governed_document"
            and req.time_scope is None
            and req.freshness_requirement is None
            and req.granularity is None
            for req in goal.evidence_requirements
        )
        and not _DATE_SENSITIVE_CONTENT.search(text)
        and (
            goal.document_answer_purpose == "document_content"
            or not _POLICY_DOCUMENT_TERMS.search(text)
        )
    )


def allows_undated_full_revision(goal: GoalSpecV2, *, enabled: bool) -> bool:
    """Source-bound semantic purpose cannot override resolved business conditions."""
    return (
        enabled
        and goal.document_answer_purpose == "document_content"
        and goal.goal_type == "knowledge.question_answer"
        and goal.output_intent in {"summary", "comparison"}
        and bool(goal.subjects)
        and not goal.depends_on_goal_ids
        and not any(ref.kind != "entity" for ref in goal.constraint_refs)
        and bool(goal.evidence_requirements)
        and all(
            req.evidence_kind == "governed_document"
            and req.time_scope is None
            and req.freshness_requirement is None
            and req.granularity is None
            for req in goal.evidence_requirements
        )
    )
