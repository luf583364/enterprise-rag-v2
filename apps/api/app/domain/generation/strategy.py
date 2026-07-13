"""Deterministic answer-strategy routing for structured result sets."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from app.domain.query.classifier import QueryClass
from app.domain.retrieval.evidence import EvidenceItem
from app.domain.tokens.estimator import estimate_tokens

AnswerStrategy = Literal["one_shot", "summary_export", "map_reduce"]

_DEFAULT_SUMMARY_EXPORT_ROW_THRESHOLD = 100
_DEFAULT_MAP_REDUCE_CONTEXT_TOKEN_THRESHOLD = 24000
_STRUCTURED_QUERY_TYPES = frozenset({"list", "table_aggregation"})


@dataclass(frozen=True)
class AnswerStrategyDecision:
    strategy: AnswerStrategy
    reason: str
    structured_row_count: int
    context_tokens: int = 0


def decide_answer_strategy(
    query_class: QueryClass,
    items: list[EvidenceItem],
    *,
    config: Mapping[str, Any] | None = None,
) -> AnswerStrategyDecision:
    """Choose a Batch 5 strategy without IO or model calls.

    Map-reduce is reachable only through an explicit config gate for oversized
    summary contexts. Any malformed input or internal failure preserves today's
    one-shot behavior.
    """

    try:
        structured_row_count = sum(
            1 for item in items if item.source_type == "table_fact"
        )
        context_tokens = 0
        if _map_reduce_enabled(config):
            context_tokens = sum(estimate_tokens(item.text) for item in items)
            if (
                query_class.query_type == "summary"
                and context_tokens > _map_reduce_context_token_threshold(config)
            ):
                return AnswerStrategyDecision(
                    strategy="map_reduce",
                    reason="context_over_map_reduce_threshold",
                    structured_row_count=structured_row_count,
                    context_tokens=context_tokens,
                )
        threshold = _summary_export_row_threshold(config)
        is_structured_query = (
            query_class.is_table_aggregation
            or query_class.query_type in _STRUCTURED_QUERY_TYPES
        )
        if is_structured_query and structured_row_count > threshold:
            return AnswerStrategyDecision(
                strategy="summary_export",
                reason="structured_rows_over_threshold",
                structured_row_count=structured_row_count,
                context_tokens=context_tokens,
            )
        return AnswerStrategyDecision(
            strategy="one_shot",
            reason="default_one_shot",
            structured_row_count=structured_row_count,
            context_tokens=context_tokens,
        )
    except Exception:
        return AnswerStrategyDecision(
            strategy="one_shot",
            reason="default_one_shot",
            structured_row_count=0,
        )


def _summary_export_row_threshold(config: Mapping[str, Any] | None) -> int:
    if config is None:
        return _DEFAULT_SUMMARY_EXPORT_ROW_THRESHOLD
    value = config.get(
        "summary_export_row_threshold",
        _DEFAULT_SUMMARY_EXPORT_ROW_THRESHOLD,
    )
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return _DEFAULT_SUMMARY_EXPORT_ROW_THRESHOLD
    return value


def _map_reduce_enabled(config: Mapping[str, Any] | None) -> bool:
    return config is not None and config.get("map_reduce_enabled") is True


def _map_reduce_context_token_threshold(config: Mapping[str, Any] | None) -> int:
    if config is None:
        return _DEFAULT_MAP_REDUCE_CONTEXT_TOKEN_THRESHOLD
    value = config.get(
        "map_reduce_context_token_threshold",
        _DEFAULT_MAP_REDUCE_CONTEXT_TOKEN_THRESHOLD,
    )
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return _DEFAULT_MAP_REDUCE_CONTEXT_TOKEN_THRESHOLD
    return value
