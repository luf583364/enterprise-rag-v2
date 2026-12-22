"""Owner-approved eligibility for ordinary document-content answers."""

import re
from app.domain.context.requested_fields import bound_specification_lookup
from app.domain.db.slots import extract_brand_identifiers
from app.domain.evidence.candidates import DocumentSupportContent
from app.domain.query_routing.hashing import resolved_slot_ref
from app.domain.query_routing.route_plan import GoalSpecV2
from app.domain.query_routing.intent_taxonomy import (
    NAMED_FILE_REFERENCE_RE,
    historical_market_lookup,
)


# Conservative request-level exclusion also catches dates the model omitted.
_DATE_SENSITIVE_CONTENT = re.compile(
    r"最新|当前|现在|目前|近期|最近|截至|截止|今年|去年|本月|上月|今天|昨天|"
    r"有效|生效|失效|废止|现行|统计|同比|环比|销量|销售额|"
    r"(?<![A-Za-z0-9])(?:\d{4}(?:Q[1-4])?|FY\d{4}(?:Q[1-4])?)(?![A-Za-z0-9])|"
    r"\d{4}\s*年|\d{1,2}\s*[月日]|季度|年度|星期|周报|"
    r"\b(latest|current|now|today|recent|effective|valid|statistics|as\s+of)\b",
    re.IGNORECASE,
)
_POLICY_DOCUMENT_TERMS = re.compile(r"政策|制度|标准|\bpolicy\b", re.IGNORECASE)


def historical_market_excerpts(query: str, text: str) -> tuple[str, ...]:
    """Require both explicit year pairs and reported changes in the same passage."""
    lookup = historical_market_lookup(query)
    if not lookup:
        return ()
    title, year, base, markets = lookup
    sentences = re.split(r"[。！？；;\n]", text)
    excerpts = []
    for market in markets:
        matches = []
        for sentence in sentences:
            clean = re.sub(r"\s+", "", sentence)
            if not re.match(rf"(?:{year}年[，,]?)?{re.escape(market)}市场", clean):
                continue
            if not all(f"{y}年" in clean for y in (year, base)):
                continue
            if re.search(r"预计|估计|或将|预测|有望|可能|并未|并非|没有|未实现|计划|假设", clean):
                return ()
            if (
                "全球" in title
                and re.search(r"中国|国内|地区|区域|本地|海外|境内", clean)
                and "全球" not in clean
            ):
                return ()
            if not re.search(
                rf"{base}年(?:同比|相比|比较|对比|保持|为|，|,)*"
                r"(?:(?:增长|上升|增加|下降|下滑|减少)了?\d+(?:\.\d+)?[%％]|零增长|持平)$",
                clean,
            ):
                return ()
            matches.append(sentence.strip())
        if len(matches) != 1:
            return ()
        excerpts.append(matches[0])
    return tuple(excerpts)


def allows_undated_content(
    goal: GoalSpecV2,
    *,
    query: str,
    enabled: bool,
    bound_content: DocumentSupportContent | None = None,
) -> bool:
    text = query + "\n" + goal.standalone_query
    # A source filename is not a business date; dates outside it still apply.
    source_names = {subject.display_label for subject in goal.subjects}
    if goal.document_answer_purpose == "document_content" and source_names:
        from app.domain.agent_run.resolver import mask_bound_document_titles

        text = mask_bound_document_titles(text, tuple(s.display_label for s in goal.subjects))
    text = NAMED_FILE_REFERENCE_RE.sub(
        lambda match: "" if match.group("name") in source_names else match.group(), text
    )
    constraints = tuple(ref for ref in goal.constraint_refs if ref.kind != "entity")
    model_refs = (
        {
            resolved_slot_ref("business_identifier", identifier)
            for identifier in set(extract_brand_identifiers(query)).intersection(
                extract_brand_identifiers(goal.standalone_query)
            )
        }
        if constraints
        else set()
    )
    return (
        enabled
        and goal.goal_type == "knowledge.question_answer"
        and (
            goal.output_intent == "answer"
            or (
                goal.output_intent == "list"
                and bound_content is not None
                and bound_content.file_name in source_names
                and bool(bound_content.table_id and bound_content.row_id)
                and (lookup := bound_specification_lookup(goal)) is not None
                and bound_content.sheet_name == lookup.sheet
                and bool(query.strip())
                and all(
                    line.strip() == goal.standalone_query.strip() for line in query.splitlines()
                )
            )
        )
        and goal.document_answer_purpose != "business_validity"
        and not goal.depends_on_goal_ids
        and all(
            ref.kind == "business_identifier"
            and ref.resolved_ref in model_refs
            and ref.origin_requirement_id == goal.requirement_id
            for ref in constraints
        )
        and bool(goal.evidence_requirements)
        and all(
            req.evidence_kind == "governed_document"
            and req.time_scope is None
            and req.freshness_requirement is None
            and req.granularity is None
            for req in goal.evidence_requirements
        )
        and (
            not _DATE_SENSITIVE_CONTENT.search(text)
            or (
                bound_content is not None
                and goal.document_answer_purpose == "document_content"
                and goal.output_intent == "answer"
                and len(goal.subjects) == 1
                and bound_content.file_name in source_names
                and not goal.constraint_refs
                and bool(query.strip())
                and all(
                    line.strip() == goal.standalone_query.strip() for line in query.splitlines()
                )
                and bool(historical_market_excerpts(goal.standalone_query, bound_content.text))
            )
        )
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
