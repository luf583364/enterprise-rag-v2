"""Rule-first top-level routing for the unified dialogue entry.

This router only selects an existing engine.  It never rewrites the query,
generates SQL, retrieves evidence, or produces an answer.  Ambiguous turns may
be offered to one constrained semantic fallback; an invalid/low-confidence
candidate becomes ``clarify`` instead of a guess.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domain.workspace.models import RoutingPreference, WorkspaceRoute

ROUTER_RULE_VERSION = "workspace-intent-rules-v1"
FALLBACK_CONFIDENCE_THRESHOLD = 0.80

_ORDER_ID_RE = re.compile(r"\b(?:SM\d{10,}|RD\d{8,16})\b", re.IGNORECASE)
_ANALYTICS_TOKENS = (
    "销售额",
    "销售金额",
    "销量",
    "销售数量",
    "订单数",
    "客单价",
    "订单金额",
    "趋势",
    "同比",
    "环比",
    "排名",
    "占比",
    "贡献度",
    "统计",
    "分析",
    "top",
    "月报",
    "周报",
    "销售报告",
    "销售报表",
)
_TIME_TOKENS = (
    "今年",
    "去年",
    "本月",
    "上月",
    "季度",
    "半年",
    "近一年",
    "近三个月",
    "近六个月",
)
_YEAR_RE = re.compile(r"(?:19|20)\d{2}年")
_KNOWLEDGE_TOKENS = (
    "说明书",
    "手册",
    "技术参数",
    "产品参数",
    "规格",
    "安装步骤",
    "操作方法",
    "怎么安装",
    "如何使用",
    "知识库",
    "文档",
    "制度",
    "政策",
    "工艺说明",
)
_HYBRID_CONNECTORS = ("结合", "根据", "同时", "并结合", "综合")
_GENERAL_DIALOGUE_TOKENS = ("你好", "您好", "谢谢", "润色", "改写", "翻译")


class HybridTask(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    task_id: str
    engine: Literal["analytics", "knowledge"]
    input_source: Literal["original_query", "bound_entity"]
    depends_on: list[str] = Field(default_factory=list)


class HybridExecutionPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    tasks: list[HybridTask]
    merge_policy: Literal["data_facts_then_knowledge_evidence"] = (
        "data_facts_then_knowledge_evidence"
    )
    failure_policy: Literal["preserve_deterministic_results"] = "preserve_deterministic_results"


class WorkspaceIntentCandidate(BaseModel):
    """Untrusted LLM output after strict schema validation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    route: WorkspaceRoute
    confidence: float = Field(ge=0.0, le=1.0)
    reason_codes: list[str] = Field(default_factory=list, max_length=8)


class WorkspaceRouteDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    route: WorkspaceRoute
    decision_source: Literal["manual", "rule", "llm_fallback", "clarify"]
    confidence: float = Field(ge=0.0, le=1.0)
    reason_codes: list[str]
    fallback_used: bool = False
    rule_version: str = ROUTER_RULE_VERSION
    hybrid_plan: HybridExecutionPlan | None = None


IntentFallback = Callable[[str], WorkspaceIntentCandidate]


class WorkspaceIntentRouter:
    def __init__(
        self,
        fallback: IntentFallback | None = None,
        *,
        fallback_confidence_threshold: float = FALLBACK_CONFIDENCE_THRESHOLD,
    ) -> None:
        self._fallback = fallback
        self._fallback_confidence_threshold = fallback_confidence_threshold

    def resolve(
        self,
        query: str,
        *,
        preference: RoutingPreference = "auto",
    ) -> WorkspaceRouteDecision:
        normalized = query.strip().lower()
        if not normalized:
            return _clarify(["EMPTY_QUERY"])

        analytics_reasons = _analytics_reasons(normalized)
        if preference == "knowledge":
            # A selected knowledge base is still respected for document
            # questions, but it must not turn a clear metric request into an
            # ungrounded RAG answer.
            if analytics_reasons:
                return _decision(
                    "analytics",
                    "rule",
                    0.99,
                    ["ANALYTICS_SIGNAL_OVERRIDES_KNOWLEDGE_PREFERENCE", *analytics_reasons],
                )
            return _decision("knowledge", "manual", 1.0, ["USER_KNOWLEDGE_OVERRIDE"])
        if preference == "analytics":
            return _decision("analytics", "manual", 1.0, ["USER_ANALYTICS_OVERRIDE"])

        knowledge_reasons = _knowledge_reasons(normalized)
        if (
            analytics_reasons
            and knowledge_reasons
            and any(token in normalized for token in _HYBRID_CONNECTORS)
        ):
            return _decision(
                "hybrid",
                "rule",
                0.99,
                ["COMPOUND_ANALYTICS_AND_KNOWLEDGE", *analytics_reasons, *knowledge_reasons],
                hybrid_plan=_hybrid_plan(),
            )
        if analytics_reasons:
            return _decision("analytics", "rule", 0.99, analytics_reasons)
        if knowledge_reasons:
            return _decision("knowledge", "rule", 0.99, knowledge_reasons)
        if any(token in normalized for token in _GENERAL_DIALOGUE_TOKENS):
            return _decision("knowledge", "rule", 0.99, ["GENERAL_CONVERSATION_SIGNAL"])
        return self._fallback_or_clarify(query)

    def _fallback_or_clarify(self, query: str) -> WorkspaceRouteDecision:
        if self._fallback is None:
            return _clarify(["NO_STRONG_RULE", "FALLBACK_UNAVAILABLE"])
        try:
            candidate = self._fallback(query)
        except Exception:
            return _clarify(["NO_STRONG_RULE", "FALLBACK_ERROR"], fallback_used=True)
        if candidate.confidence < self._fallback_confidence_threshold:
            return _clarify(["NO_STRONG_RULE", "LOW_CONFIDENCE_FALLBACK"], fallback_used=True)
        if candidate.route == "clarify":
            return _clarify(["NO_STRONG_RULE", *candidate.reason_codes], fallback_used=True)
        return _decision(
            candidate.route,
            "llm_fallback",
            candidate.confidence,
            candidate.reason_codes or ["SEMANTIC_FALLBACK_MATCH"],
            fallback_used=True,
            hybrid_plan=_hybrid_plan() if candidate.route == "hybrid" else None,
        )


def _analytics_reasons(query: str) -> list[str]:
    if _ORDER_ID_RE.search(query):
        return ["BUSINESS_IDENTIFIER_SIGNAL"]
    if any(token in query for token in _ANALYTICS_TOKENS):
        return ["ANALYTICS_METRIC_SIGNAL"]
    if (any(token in query for token in _TIME_TOKENS) or _YEAR_RE.search(query)) and any(
        token in query for token in ("销售", "订单", "营收", "出货")
    ):
        return ["ANALYTICS_TIME_SERIES_SIGNAL"]
    return []


def _knowledge_reasons(query: str) -> list[str]:
    if any(token in query for token in _KNOWLEDGE_TOKENS):
        return ["KNOWLEDGE_DOCUMENT_SIGNAL"]
    return []


def _hybrid_plan() -> HybridExecutionPlan:
    return HybridExecutionPlan(
        tasks=[
            HybridTask(
                task_id="analytics_facts",
                engine="analytics",
                input_source="original_query",
            ),
            HybridTask(
                task_id="knowledge_evidence",
                engine="knowledge",
                input_source="bound_entity",
                depends_on=["analytics_facts"],
            ),
        ]
    )


def _decision(
    route: WorkspaceRoute,
    source: Literal["manual", "rule", "llm_fallback"],
    confidence: float,
    reason_codes: list[str],
    *,
    fallback_used: bool = False,
    hybrid_plan: HybridExecutionPlan | None = None,
) -> WorkspaceRouteDecision:
    return WorkspaceRouteDecision(
        route=route,
        decision_source=source,
        confidence=confidence,
        reason_codes=list(dict.fromkeys(reason_codes)),
        fallback_used=fallback_used,
        hybrid_plan=hybrid_plan,
    )


def _clarify(reason_codes: list[str], *, fallback_used: bool = False) -> WorkspaceRouteDecision:
    return WorkspaceRouteDecision(
        route="clarify",
        decision_source="clarify",
        confidence=0.0,
        reason_codes=list(dict.fromkeys(reason_codes)),
        fallback_used=fallback_used,
    )
