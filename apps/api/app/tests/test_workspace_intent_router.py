from __future__ import annotations

from app.domain.workspace.intent_router import (
    WorkspaceIntentCandidate,
    WorkspaceIntentRouter,
    WorkspaceSignalPolicy,
)


def test_manual_knowledge_preference_falls_back_for_strong_business_metric_request():
    router = WorkspaceIntentRouter()

    knowledge = router.resolve("分析2020年销售额", preference="knowledge")
    analytics = router.resolve("产品说明书怎么安装", preference="analytics")

    assert knowledge.route == "analytics"
    assert knowledge.decision_source == "rule"
    assert knowledge.reason_codes == [
        "ANALYTICS_SIGNAL_OVERRIDES_KNOWLEDGE_PREFERENCE",
        "ANALYTICS_METRIC_SIGNAL",
    ]
    assert analytics.route == "analytics"
    assert analytics.reason_codes == ["USER_ANALYTICS_OVERRIDE"]


def test_manual_knowledge_preference_is_preserved_for_document_question():
    decision = WorkspaceIntentRouter().resolve("产品说明书怎么安装", preference="knowledge")

    assert decision.route == "knowledge"
    assert decision.decision_source == "manual"
    assert decision.reason_codes == ["USER_KNOWLEDGE_OVERRIDE"]


def test_strong_business_metrics_route_to_analytics_without_fallback():
    calls: list[str] = []
    router = WorkspaceIntentRouter(
        fallback=lambda query: calls.append(query) or _candidate("knowledge")
    )

    decision = router.resolve("按月分析2020年销售额和订单数趋势")

    assert decision.route == "analytics"
    assert decision.decision_source == "rule"
    assert decision.fallback_used is False
    assert "ANALYTICS_METRIC_SIGNAL" in decision.reason_codes
    assert calls == []


def test_report_lookup_and_greeting_rules_do_not_require_llm():
    calls: list[str] = []
    router = WorkspaceIntentRouter(
        fallback=lambda query: calls.append(query) or _candidate("clarify")
    )

    assert router.resolve("生成本月销售月报").route == "analytics"
    assert router.resolve("查一下订单 SM2024010001").route == "analytics"
    assert router.resolve("你好").route == "knowledge"
    assert calls == []


def test_report_document_content_does_not_route_to_analytics():
    router = WorkspaceIntentRouter()

    manual = router.resolve(
        "聚丙烯20250316周报的内容",
        preference="knowledge",
    )
    automatic = router.resolve("总结聚丙烯20250316周报的主要内容")

    assert manual.route == "knowledge"
    assert manual.decision_source == "manual"
    assert manual.reason_codes == ["USER_KNOWLEDGE_OVERRIDE"]
    assert automatic.route == "knowledge"
    assert automatic.reason_codes == ["KNOWLEDGE_REPORT_DOCUMENT_SIGNAL"]


def test_report_generation_requires_an_explicit_generation_action():
    router = WorkspaceIntentRouter()

    generated = router.resolve("生成本月销售月报", preference="knowledge")
    ambiguous = router.resolve("销售周报")

    assert generated.route == "analytics"
    assert generated.reason_codes == [
        "ANALYTICS_SIGNAL_OVERRIDES_KNOWLEDGE_PREFERENCE",
        "ANALYTICS_REPORT_PERIOD_SIGNAL",
    ]
    assert ambiguous.route == "clarify"


def test_strong_document_question_routes_to_knowledge_without_fallback():
    router = WorkspaceIntentRouter()

    decision = router.resolve("A产品说明书中的安装步骤和技术参数是什么？")

    assert decision.route == "knowledge"
    assert decision.decision_source == "rule"
    assert "KNOWLEDGE_DOCUMENT_SIGNAL" in decision.reason_codes


def test_product_performance_and_technical_route_analysis_are_knowledge_signals():
    router = WorkspaceIntentRouter()

    performance = router.resolve("聚丙烯腈基碳纤维GQ3522的性能指标")
    route_analysis = router.resolve("我国碳纤维主要生产厂商技术路线分析")

    assert performance.route == "knowledge"
    assert performance.reason_codes == ["KNOWLEDGE_DOCUMENT_SIGNAL"]
    assert route_analysis.route == "knowledge"
    assert route_analysis.reason_codes == ["KNOWLEDGE_DOCUMENT_SIGNAL"]


def test_workspace_signal_policy_is_replaceable_without_router_changes():
    signals = WorkspaceSignalPolicy(
        analytics_tokens=("经营洞察",),
        knowledge_tokens=("检验规则",),
    )
    router = WorkspaceIntentRouter(signals=signals)

    assert router.resolve("产品检验规则").route == "knowledge"
    assert router.resolve("生成经营洞察").route == "analytics"


def test_explicit_compound_question_builds_a_governed_hybrid_plan():
    router = WorkspaceIntentRouter()

    decision = router.resolve("分析A产品近半年销售趋势，并结合产品说明书说明可能的影响因素")

    assert decision.route == "hybrid"
    assert decision.hybrid_plan is not None
    assert [task.engine for task in decision.hybrid_plan.tasks] == [
        "analytics",
        "knowledge",
    ]
    assert decision.hybrid_plan.tasks[1].depends_on == ["analytics_facts"]
    assert decision.hybrid_plan.merge_policy == "data_facts_then_knowledge_evidence"


def test_ambiguous_query_uses_constrained_fallback_once():
    calls: list[str] = []
    router = WorkspaceIntentRouter(
        fallback=lambda query: calls.append(query) or _candidate("knowledge")
    )

    decision = router.resolve("这个东西具体怎么回事？")

    assert calls == ["这个东西具体怎么回事？"]
    assert decision.route == "knowledge"
    assert decision.decision_source == "llm_fallback"
    assert decision.fallback_used is True


def test_missing_or_low_confidence_fallback_clarifies_instead_of_guessing():
    no_fallback = WorkspaceIntentRouter().resolve("这个怎么样？")
    low_confidence = WorkspaceIntentRouter(
        fallback=lambda _query: _candidate("analytics", confidence=0.4)
    ).resolve("这个怎么样？")

    assert no_fallback.route == "clarify"
    assert low_confidence.route == "clarify"
    assert "LOW_CONFIDENCE_FALLBACK" in low_confidence.reason_codes


def _candidate(route: str, *, confidence: float = 0.95) -> WorkspaceIntentCandidate:
    return WorkspaceIntentCandidate.model_validate(
        {
            "route": route,
            "confidence": confidence,
            "reason_codes": ["SEMANTIC_INTENT_MATCH"],
        }
    )
