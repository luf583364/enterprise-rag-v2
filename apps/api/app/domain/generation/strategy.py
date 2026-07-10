"""Deterministic answer-strategy routing for structured result sets."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from app.domain.query.classifier import QueryClass
from app.domain.retrieval.evidence import EvidenceItem

AnswerStrategy = Literal["one_shot", "summary_export", "map_reduce"]

_DEFAULT_SUMMARY_EXPORT_ROW_THRESHOLD = 100
_STRUCTURED_QUERY_TYPES = frozenset({"list", "table_aggregation"})


@dataclass(frozen=True)
class AnswerStrategyDecision:
    strategy: AnswerStrategy
    reason: str
    structured_row_count: int


def decide_answer_strategy(
    query_class: QueryClass,
    items: list[EvidenceItem],
    *,
    config: Mapping[str, Any] | None = None,
) -> AnswerStrategyDecision:
    """Choose a Batch 5 strategy without IO or model calls.

    ``map_reduce`` remains part of the public strategy vocabulary for Batch 6,
    but this router intentionally never returns it yet. Any malformed input or
    internal failure preserves today's one-shot behavior.
    """

    try:
        structured_row_count = sum(
            1 for item in items if item.source_type == "table_fact"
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
            )
        return AnswerStrategyDecision(
            strategy="one_shot",
            reason="default_one_shot",
            structured_row_count=structured_row_count,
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
