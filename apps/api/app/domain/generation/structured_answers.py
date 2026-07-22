"""Registry boundary for deterministic, evidence-backed answer shapes."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from app.domain.generation.evidence_table import render_evidence_table_answer
from app.domain.generation.performance_table import (
    is_performance_indicator_query,
    render_performance_indicator_answer,
)


class StructuredAnswerStrategy(Protocol):
    """One optional Analysis-layer renderer selected without provider coupling."""

    strategy_id: str

    def render(self, query: str, items: Iterable[Any]) -> str | None: ...


@dataclass(frozen=True)
class StructuredAnswer:
    strategy_id: str
    text: str


@dataclass(frozen=True)
class PerformanceTableStrategy:
    strategy_id: str = "structured_performance_table"

    def render(self, query: str, items: Iterable[Any]) -> str | None:
        return render_performance_indicator_answer(query, items)


@dataclass(frozen=True)
class EvidenceTableStrategy:
    strategy_id: str = "structured_evidence_table"

    def render(self, query: str, items: Iterable[Any]) -> str | None:
        # A generic renderer must not bypass the performance strategy's stricter
        # completeness/conflict checks when that specialist owns the query.
        if is_performance_indicator_query(query):
            return None
        return render_evidence_table_answer(query, items)


DEFAULT_STRUCTURED_ANSWER_STRATEGIES: tuple[StructuredAnswerStrategy, ...] = (
    PerformanceTableStrategy(),
    EvidenceTableStrategy(),
)


def render_structured_answer(
    query: str,
    items: Iterable[Any],
    *,
    strategies: Sequence[StructuredAnswerStrategy] = DEFAULT_STRUCTURED_ANSWER_STRATEGIES,
) -> StructuredAnswer | None:
    """Return the first validated structured answer from the strategy registry."""

    materialized = tuple(items)
    for strategy in strategies:
        rendered = strategy.render(query, materialized)
        if rendered:
            return StructuredAnswer(strategy_id=strategy.strategy_id, text=rendered)
    return None
