"""Rule-first top-level routing for the unified dialogue entry.

This router only selects an existing engine.  It never rewrites the query,
generates SQL, retrieves evidence, or produces an answer.  Ambiguous turns may
be offered to one constrained semantic fallback; an invalid/low-confidence
candidate becomes ``clarify`` instead of a guess.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domain.workspace.models import RoutingPreference, WorkspaceRoute

ROUTER_RULE_VERSION = "workspace-intent-rules-v2"
FALLBACK_CONFIDENCE_THRESHOLD = 0.80

WORKSPACE_ORDER_ID_RE = re.compile(r"\b(?:SM\d{10,}|RD\d{8,16})\b", re.IGNORECASE)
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
    "top",
)
_TIME_TOKENS = (
    "今年",
    "去年",
    "本月",
    "上月",
    "上个月",
    "前年",
    "本周",
    "上周",
    "本季度",
    "上季度",
    "季度",
    "半年",
    "近一年",
    "近三个月",
    "近六个月",
)
_YEAR_RE = re.compile(r"(?:19|20)\d{2}年")
_REPORT_TITLE_RE = re.compile(
    r"(?:19|20)?\d{6,8}\s*(?:月报|周报|季报|年报|报告)",
    re.IGNORECASE,
)
_REPORT_TOKENS = ("月报", "周报", "季报", "年报", "报表", "报告", "report")
REPORT_ACTION_TOKENS = ("生成", "制作", "编制", "导出", "出具", "做一份", "整理成")
_REPORT_DOCUMENT_TOKENS = (
    "内容",
    "总结",
    "概述",
    "主要内容",
    "讲了什么",
    "提到什么",
    "查看",
    "查找",
    "查询",
    "介绍",
)
_KNOWLEDGE_TOKENS = (
    "说明书",
    "手册",
    "技术参数",
    "产品参数",
    "性能指标",
    "性能参数",
    "技术指标",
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
    "技术路线",
)
_HYBRID_CONNECTORS = ("结合", "根据", "同时", "并结合", "综合")
_GENERAL_DIALOGUE_TOKENS = ("你好", "您好", "谢谢", "润色", "改写", "翻译")


@dataclass(frozen=True)
class WorkspaceSignalPolicy:
    """Replaceable deterministic signals for the top-level workspace router."""

    analytics_tokens: tuple[str, ...] = _ANALYTICS_TOKENS
    knowledge_tokens: tuple[str, ...] = _KNOWLEDGE_TOKENS
    time_tokens: tuple[str, ...] = _TIME_TOKENS
    report_tokens: tuple[str, ...] = _REPORT_TOKENS
    report_action_tokens: tuple[str, ...] = REPORT_ACTION_TOKENS
    report_document_tokens: tuple[str, ...] = _REPORT_DOCUMENT_TOKENS
    hybrid_connectors: tuple[str, ...] = _HYBRID_CONNECTORS
    general_dialogue_tokens: tuple[str, ...] = _GENERAL_DIALOGUE_TOKENS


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
        signals: WorkspaceSignalPolicy | None = None,
    ) -> None:
        self._fallback = fallback
        self._fallback_confidence_threshold = fallback_confidence_threshold
        self._signals = signals or WorkspaceSignalPolicy()

    def resolve(
        self,
        query: str,
        *,
        preference: RoutingPreference = "auto",
    ) -> WorkspaceRouteDecision:
        normalized = query.strip().lower()
        if not normalized:
            return _clarify(["EMPTY_QUERY"])

        analytics_reasons = _analytics_reasons(normalized, self._signals)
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

        knowledge_reasons = _knowledge_reasons(normalized, self._signals)
        if (
            analytics_reasons
            and knowledge_reasons
            and any(token in normalized for token in self._signals.hybrid_connectors)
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
        if any(token in normalized for token in self._signals.general_dialogue_tokens):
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


def _analytics_reasons(query: str, signals: WorkspaceSignalPolicy) -> list[str]:
    if WORKSPACE_ORDER_ID_RE.search(query):
        return ["BUSINESS_IDENTIFIER_SIGNAL"]
    if _has_report_token(query, signals) and any(
        token in query for token in signals.report_action_tokens
    ):
        return ["ANALYTICS_REPORT_PERIOD_SIGNAL"]
    if any(token in query for token in signals.analytics_tokens):
        return ["ANALYTICS_METRIC_SIGNAL"]
    if _looks_like_report_document(query, signals):
        return []
    if (any(token in query for token in signals.time_tokens) or _YEAR_RE.search(query)) and any(
        token in query for token in ("销售", "订单", "营收", "出货")
    ):
        return ["ANALYTICS_TIME_SERIES_SIGNAL"]
    return []


def _knowledge_reasons(query: str, signals: WorkspaceSignalPolicy) -> list[str]:
    if _looks_like_report_document(query, signals):
        return ["KNOWLEDGE_REPORT_DOCUMENT_SIGNAL"]
    if any(token in query for token in signals.knowledge_tokens):
        return ["KNOWLEDGE_DOCUMENT_SIGNAL"]
    return []


def _has_report_token(query: str, signals: WorkspaceSignalPolicy) -> bool:
    return any(token in query for token in signals.report_tokens)


def _looks_like_report_document(query: str, signals: WorkspaceSignalPolicy) -> bool:
    if not _has_report_token(query, signals):
        return False
    if any(token in query for token in signals.report_action_tokens):
        return False
    return bool(_REPORT_TITLE_RE.search(query)) or any(
        token in query for token in signals.report_document_tokens
    )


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
