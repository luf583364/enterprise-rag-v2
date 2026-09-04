"""Deterministic adjudication of untrusted semantic goal candidates.

The understanding model may propose several goals, but a deterministic
business identifier plus a field-level lookup request must not be promoted to
analytics merely because the model emitted an analytics candidate.  This
module only adjudicates semantic goals; it does not select a source, execute a
query, or grant authorization.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.agent_run.understanding import UnderstandingCandidate

_ANALYTICS_ACTION_TOKENS = (
    "统计",
    "汇总",
    "趋势",
    "同比",
    "环比",
    "平均",
    "排名",
    "分布",
    "占比",
    "变化",
    "按月",
    "按季度",
    "按年",
    "aggregate",
    "trend",
    "average",
    "ranking",
    "summarize",
)
_COMPARISON_TOKENS = (
    "比较",
    "对比",
    "差异",
    "同比",
    "环比",
    "compare",
    "comparison",
)
_LOOKUP_TOKENS = (
    "查询",
    "查一下",
    "查找",
    "明细",
    "记录",
    "详情",
    "输出",
    "列出",
    "有哪些",
    "lookup",
    "detail",
    "record",
)


@dataclass(frozen=True)
class GoalAdjudication:
    """The candidate after deterministic goal filtering."""

    candidate: UnderstandingCandidate
    reason_codes: tuple[str, ...] = ()


def adjudicate_business_identifier_candidate(
    candidate: UnderstandingCandidate,
    query: str,
    *,
    business_identifier_present: bool,
) -> GoalAdjudication:
    """Prefer a record lookup when analytics has no independent user signal.

    A real analytical or composite request remains intact.  The decision is
    based on the user query only; model-generated objectives cannot manufacture
    evidence for an analytics route.
    """

    if not business_identifier_present or not candidate.goal_candidates:
        return GoalAdjudication(candidate)

    query_text = str(query or "").casefold()
    has_lookup_signal = any(token.casefold() in query_text for token in _LOOKUP_TOKENS)
    if not has_lookup_signal:
        return GoalAdjudication(candidate)

    # Metric-like field names (for example, "销售总额" and "采购总额") are
    # common in row projections.  They are not aggregation instructions by
    # themselves.  Require an explicit analytical action before retaining an
    # analytics goal that would otherwise introduce a time-scope blocker.
    has_analytics_signal = any(
        token.casefold() in query_text for token in _ANALYTICS_ACTION_TOKENS
    )
    has_comparison_signal = any(token.casefold() in query_text for token in _COMPARISON_TOKENS)
    removable_types: set[str] = set()
    for item in candidate.goal_candidates:
        if item.goal_type == "business.descriptive_analysis" and not has_analytics_signal:
            removable_types.add(item.candidate_id)
        elif item.goal_type == "business.comparison" and not has_comparison_signal:
            removable_types.add(item.candidate_id)

    if not removable_types:
        return GoalAdjudication(candidate)

    changed = True
    while changed:
        changed = False
        for item in candidate.goal_candidates:
            if item.candidate_id in removable_types:
                continue
            if set(item.depends_on_candidate_ids) & removable_types:
                removable_types.add(item.candidate_id)
                changed = True

    retained = [
        item for item in candidate.goal_candidates if item.candidate_id not in removable_types
    ]
    if not retained:
        return GoalAdjudication(candidate)

    retained_ids = {item.candidate_id for item in retained}
    normalized = tuple(
        item.model_copy(
            update={
                "ordinal": ordinal,
                "depends_on_candidate_ids": tuple(
                    dependency
                    for dependency in item.depends_on_candidate_ids
                    if dependency in retained_ids
                ),
            }
        )
        for ordinal, item in enumerate(retained, start=1)
    )
    return GoalAdjudication(
        candidate=candidate.model_copy(update={"goal_candidates": normalized}),
        reason_codes=("UNSUPPORTED_ANALYTICS_GOAL_REMOVED",),
    )
