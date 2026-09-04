from app.domain.agent_run.understanding import (
    DeliverableSpec,
    GoalUnderstandingCandidate,
    UnderstandingCandidate,
)
from app.domain.query_routing.goal_adjudication import (
    adjudicate_business_identifier_candidate,
)


def _candidate(*goals: dict) -> UnderstandingCandidate:
    return UnderstandingCandidate(
        workspace_candidate="business",
        task_candidate="model_task",
        goal_candidates=tuple(
            GoalUnderstandingCandidate.model_validate(
                {
                    "candidate_id": item["candidate_id"],
                    "ordinal": ordinal,
                    "goal_type": item["goal_type"],
                    "objective": item.get("objective", item["goal_type"]),
                    "standalone_query": item.get("standalone_query", "query"),
                    "depends_on_candidate_ids": item.get("depends_on_candidate_ids", []),
                    "confidence": 0.95,
                }
            )
            for ordinal, item in enumerate(goals, start=1)
        ),
        deliverable_spec=DeliverableSpec(response_mode="answer_only"),
        confidence=0.95,
    )


def test_identifier_field_lookup_removes_unsubstantiated_analytics_goal() -> None:
    candidate = _candidate(
        {"candidate_id": "lookup", "goal_type": "business.order.lookup"},
        {"candidate_id": "analysis", "goal_type": "business.descriptive_analysis"},
    )

    result = adjudicate_business_identifier_candidate(
        candidate,
        "查询牌号 Y40 的订单记录，输出数量和销售单价",
        business_identifier_present=True,
    )

    assert [item.goal_type for item in result.candidate.goal_candidates] == [
        "business.order.lookup"
    ]
    assert result.reason_codes == ("UNSUPPORTED_ANALYTICS_GOAL_REMOVED",)


def test_explicit_trend_keeps_descriptive_analysis_goal() -> None:
    candidate = _candidate(
        {"candidate_id": "lookup", "goal_type": "business.order.lookup"},
        {"candidate_id": "analysis", "goal_type": "business.descriptive_analysis"},
    )

    result = adjudicate_business_identifier_candidate(
        candidate,
        "查询牌号 Y40，并分析今年销售额趋势",
        business_identifier_present=True,
    )

    assert [item.goal_type for item in result.candidate.goal_candidates] == [
        "business.order.lookup",
        "business.descriptive_analysis",
    ]
    assert result.reason_codes == ()


def test_total_amount_field_projection_removes_unsubstantiated_analytics_goal() -> None:
    candidate = _candidate(
        {"candidate_id": "lookup", "goal_type": "business.order.lookup"},
        {"candidate_id": "analysis", "goal_type": "business.descriptive_analysis"},
    )

    result = adjudicate_business_identifier_candidate(
        candidate,
        "查询牌号 T03 的订单/销售记录，输出成交方式、数量、销售单价、销售总额、采购单价、采购总额、交期。",
        business_identifier_present=True,
    )

    assert [item.goal_type for item in result.candidate.goal_candidates] == [
        "business.order.lookup"
    ]
    assert result.reason_codes == ("UNSUPPORTED_ANALYTICS_GOAL_REMOVED",)


def test_explicit_total_aggregation_keeps_descriptive_analysis_goal() -> None:
    candidate = _candidate(
        {"candidate_id": "lookup", "goal_type": "business.order.lookup"},
        {"candidate_id": "analysis", "goal_type": "business.descriptive_analysis"},
    )

    result = adjudicate_business_identifier_candidate(
        candidate,
        "查询牌号 T03 的订单记录，并统计销售总额。",
        business_identifier_present=True,
    )

    assert [item.goal_type for item in result.candidate.goal_candidates] == [
        "business.order.lookup",
        "business.descriptive_analysis",
    ]
    assert result.reason_codes == ()


def test_identifier_lookup_does_not_remove_knowledge_goal_from_compound_request() -> None:
    candidate = _candidate(
        {"candidate_id": "lookup", "goal_type": "business.order.lookup"},
        {"candidate_id": "knowledge", "goal_type": "knowledge.question_answer"},
    )

    result = adjudicate_business_identifier_candidate(
        candidate,
        "查询订单 RD3601803140042，并解释对应采购制度",
        business_identifier_present=True,
    )

    assert [item.goal_type for item in result.candidate.goal_candidates] == [
        "business.order.lookup",
        "knowledge.question_answer",
    ]
