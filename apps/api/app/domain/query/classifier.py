"""Rule-first semantic query classification without model calls."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel

from app.domain.context.decomposer import looks_multi_question
from app.domain.retrieval.identifiers import extract_identifiers

SemanticQueryType = Literal[
    "single_fact",
    "parameter",
    "source",
    "method",
    "introduction",
    "comparison",
    "list",
    "table_aggregation",
    "summary",
    "analysis",
    "reason_risk",
    "unknown",
]


class QueryClass(BaseModel):
    query_type: SemanticQueryType
    signals: list[str]
    is_compound: bool
    is_table_aggregation: bool
    is_multi_entity: bool
    entity_count: int


# Shared with chat_service: this is the sole structured model/grade enumeration
# predicate. Keep its semantics unchanged so classification cannot drift from the
# deterministic answer path.
_ENUM_INTENT_RE = re.compile(
    r"(哪些|哪几|列出|所有|全部|都有|分别|有没有|多少种|多少款|几种|几款|包含)"
)
_MODEL_GRADE_FOCUS_RE = re.compile(r"(型号|牌号|系列|产品)")
_SPEC_DETAIL_FOCUS_RE = re.compile(
    r"(拉伸强度|弹性模量|模量|线密度|密度|伸度|价格|报价|参数|性能|尺寸|材质)"
)

# Bare 和/与 are entity *connectors* (see _ENTITY_CONNECTOR_RE), NOT comparison
# signals on their own — otherwise "介绍一下A和B" (an introduction) misfires as a
# comparison. Comparison requires an explicit comparison predicate below.
_COMPARISON_RE = re.compile(r"(比较|对比|相比|谁更|谁的.*更|哪个更|区别|差异)", re.I)
_LIST_RE = re.compile(r"(全部|所有|分别|各自|哪些|列出|完整|都有哪些)")
_SUMMARY_RE = re.compile(r"(总结|概括|综述|汇总|整体情况|概览)")
_ANALYSIS_RE = re.compile(r"(分析|研判|评估|技术路线|竞争格局|竞争态势|优劣势|发展格局|产业格局)")
_SOURCE_RE = re.compile(r"(来源|出处|依据|引用|参考|哪里来|哪来的)")
_METHOD_RE = re.compile(r"(怎么|如何|怎样|方法|步骤|流程|操作)")
_REASON_RISK_RE = re.compile(r"(为什么|为何|原因|风险|隐患|问题在哪)")
_INTRODUCTION_RE = re.compile(r"(介绍|简介|概况|概述|是什么公司|什么公司|主营|背景|简单说说)")
_PARAMETER_RE = re.compile(r"(参数|拉伸强度|弹性模量|模量|密度|线密度|伸度|规格值|性能指标)")
_ENTITY_CONNECTOR_RE = re.compile(r"(?:和|与|、|\bvs\b|对比)", re.I)
_MEANINGFUL_TEXT_RE = re.compile(r"[A-Za-z0-9\u3400-\u9fff\uf900-\ufaff]")


def _wants_model_grade_enumeration(query: str) -> bool:
    """A "list the 型号/牌号/规格 of a company" question — best answered by the full
    aggregated table, not the LLM (which grabbed partial rows). Excluded when the
    turn focuses on a specific spec column (那类问题交给生成模型逐条回答)."""

    return bool(
        _MODEL_GRADE_FOCUS_RE.search(query)
        and _ENUM_INTENT_RE.search(query)
        and not _SPEC_DETAIL_FOCUS_RE.search(query)
        and not extract_identifiers(query)
    )


def classify_query(query: str, *, slots: Any | None = None) -> QueryClass:
    """Classify a query deterministically; ``slots`` is reserved for later batches."""

    del slots
    text = query.strip() if isinstance(query, str) else ""
    table_aggregation = _wants_model_grade_enumeration(text)
    entity_count = _estimate_entity_count(text)
    multi_entity = entity_count >= 2
    compound = looks_multi_question(text)

    query_type: SemanticQueryType
    signals: list[str]
    if table_aggregation:
        query_type = "table_aggregation"
        signals = _matches(_ENUM_INTENT_RE, text) + _matches(_MODEL_GRADE_FOCUS_RE, text)
    elif multi_entity and (signals := _matches(_COMPARISON_RE, text)):
        query_type = "comparison"
    elif signals := _matches(_LIST_RE, text):
        query_type = "list"
    elif signals := _matches(_SUMMARY_RE, text):
        query_type = "summary"
    elif signals := _matches(_ANALYSIS_RE, text):
        query_type = "analysis"
    elif signals := _matches(_SOURCE_RE, text):
        query_type = "source"
    elif signals := _matches(_METHOD_RE, text):
        query_type = "method"
    elif signals := _matches(_REASON_RISK_RE, text):
        query_type = "reason_risk"
    elif signals := _matches(_INTRODUCTION_RE, text):
        query_type = "introduction"
    elif signals := _matches(_PARAMETER_RE, text):
        query_type = "parameter"
    elif text and _MEANINGFUL_TEXT_RE.search(text):
        query_type = "single_fact"
        signals = []
    else:
        query_type = "unknown"
        signals = []

    return QueryClass(
        query_type=query_type,
        signals=_deduplicate(signals),
        is_compound=compound,
        is_table_aggregation=table_aggregation,
        is_multi_entity=multi_entity,
        entity_count=entity_count,
    )


def _estimate_entity_count(query: str) -> int:
    if not query:
        return 0
    parts = [part.strip() for part in _ENTITY_CONNECTOR_RE.split(query)]
    if len(parts) < 2:
        return 1 if _MEANINGFUL_TEXT_RE.search(query) else 0
    return sum(1 for part in parts if _MEANINGFUL_TEXT_RE.search(part))


def _matches(pattern: re.Pattern[str], text: str) -> list[str]:
    return [match.group(0) for match in pattern.finditer(text)]


def _deduplicate(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))
