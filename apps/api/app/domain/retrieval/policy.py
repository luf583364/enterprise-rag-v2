"""Deterministic retrieval budgets derived from the semantic query type."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Mapping

from app.domain.query.classifier import SemanticQueryType, classify_query

_BROAD_QUERY_TYPES = {"introduction", "list", "summary", "analysis"}


@dataclass(frozen=True)
class RetrievalProfile:
    """Bounded multi-KB strategy and candidate budgets."""

    rerank_strategy: Literal["per_resource", "global"] = "per_resource"
    per_resource_recall_top_k: int = 20
    global_rerank_top_n: int = 30

    def effective_limits(self, budget: RetrievalBudget | None) -> tuple[int, int]:
        """Per-resource recall and per-Goal fusion caps, before protected rows.

        Profile is a deployment ceiling, not a replacement for query intent.
        Execution's existing request call/deadline budget still bounds Goals.
        """
        if budget is None:
            return self.per_resource_recall_top_k, self.global_rerank_top_n
        return (
            min(self.per_resource_recall_top_k, budget.candidate_k),
            min(self.global_rerank_top_n, budget.rerank_top_n),
        )

    @classmethod
    def from_config(cls, config: Mapping[str, Any] | None) -> "RetrievalProfile":
        values = config if isinstance(config, Mapping) else {}
        strategy = str(values.get("rerank_strategy") or "per_resource")
        if strategy not in {"per_resource", "global"}:
            raise ValueError("multi-KB rerank_strategy must be per_resource or global")
        return cls(
            rerank_strategy=strategy,  # type: ignore[arg-type]
            per_resource_recall_top_k=_positive(values.get("per_resource_recall_top_k"), 20),
            global_rerank_top_n=_positive(values.get("global_rerank_top_n"), 30),
        )


@dataclass(frozen=True)
class RetrievalBudget:
    query_type: SemanticQueryType
    candidate_k: int
    rerank_top_n: int
    context_top_n: int
    max_context_tokens: int
    target_source_count: int
    max_per_source: int
    selection_mode: str

    @property
    def preserves_all_table_facts(self) -> bool:
        return self.query_type == "table_aggregation"


class RetrievalPolicy:
    def __init__(
        self,
        query_policy: Mapping[str, Any],
        *,
        default_candidate_k: int,
        default_context_top_n: int,
        default_max_context_tokens: int,
    ) -> None:
        self._query_policy = query_policy
        self._default_candidate_k = max(1, int(default_candidate_k))
        self._default_context_top_n = max(1, int(default_context_top_n))
        self._default_max_context_tokens = max(1, int(default_max_context_tokens))

    def for_query(self, query: str) -> RetrievalBudget:
        query_type = classify_query(query).query_type
        configured = self._query_policy.get(query_type, {})
        if not isinstance(configured, Mapping):
            configured = {}

        candidate_k = _positive(configured.get("candidate_k"), self._default_candidate_k)
        rerank_top_n = _positive(configured.get("rerank_top_n"), candidate_k)
        context_top_n = _positive(configured.get("context_top_n"), self._default_context_top_n)
        max_context_tokens = _positive(
            configured.get("max_context_tokens"), self._default_max_context_tokens
        )
        if query_type in _BROAD_QUERY_TYPES:
            target_sources = 3
            mode = "adaptive_source_coverage"
        elif query_type == "comparison":
            target_sources = 2
            mode = "adaptive_source_coverage"
        elif query_type == "table_aggregation":
            target_sources = 1
            mode = "complete_table_facts"
        else:
            target_sources = 1
            mode = "relevance_first"

        return RetrievalBudget(
            query_type=query_type,
            candidate_k=candidate_k,
            rerank_top_n=min(candidate_k, rerank_top_n),
            context_top_n=context_top_n,
            max_context_tokens=max_context_tokens,
            target_source_count=target_sources,
            max_per_source=4,
            selection_mode=mode,
        )


def _positive(value: Any, default: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = int(default)
    return max(1, parsed)
