"""Pure source-coverage and token-budget selection for retrieved evidence."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from app.domain.retrieval.evidence import EvidenceItem
from app.domain.retrieval.policy import RetrievalBudget
from app.domain.tokens.estimator import estimate_tokens

_NEW_SOURCE_SCORE_RATIO = 0.60


@dataclass(frozen=True)
class SelectionResult:
    items: list[EvidenceItem]
    tokens: int
    source_count: int
    max_per_source: int


class CoverageSelector:
    def __init__(self, *, min_evidence_score: float = 0.0) -> None:
        self._min_evidence_score = max(0.0, float(min_evidence_score))

    def for_rerank(
        self, items: list[EvidenceItem], budget: RetrievalBudget
    ) -> SelectionResult:
        if budget.preserves_all_table_facts:
            return self._with_complete_table_facts(
                items,
                budget,
                limit=budget.rerank_top_n,
                max_tokens=None,
            )
        return self._select(
            items,
            limit=budget.rerank_top_n,
            max_tokens=None,
            target_sources=budget.target_source_count,
            max_per_source=budget.max_per_source,
            source_coverage=budget.selection_mode == "adaptive_source_coverage",
        )

    def for_context(
        self, items: list[EvidenceItem], budget: RetrievalBudget
    ) -> SelectionResult:
        if budget.preserves_all_table_facts:
            return self._with_complete_table_facts(
                items,
                budget,
                limit=budget.context_top_n,
                max_tokens=budget.max_context_tokens,
            )
        return self._select(
            items,
            limit=budget.context_top_n,
            max_tokens=budget.max_context_tokens,
            target_sources=budget.target_source_count,
            max_per_source=budget.max_per_source,
            source_coverage=budget.selection_mode == "adaptive_source_coverage",
        )

    def _with_complete_table_facts(
        self,
        items: list[EvidenceItem],
        budget: RetrievalBudget,
        *,
        limit: int,
        max_tokens: int | None,
    ) -> SelectionResult:
        facts = [item for item in items if item.source_type == "table_fact"]
        chunks = [item for item in items if item.source_type != "table_fact"]
        fact_tokens = sum(estimate_tokens(item.text) for item in facts)
        remaining_limit = max(0, limit - len(facts))
        remaining_tokens = None
        if max_tokens is not None:
            remaining_tokens = max(0, max_tokens - fact_tokens)
        selected_chunks = self._select(
            chunks,
            limit=remaining_limit,
            max_tokens=remaining_tokens,
            target_sources=1,
            max_per_source=budget.max_per_source,
            source_coverage=False,
        ).items
        return _result(facts + selected_chunks)

    def _select(
        self,
        items: list[EvidenceItem],
        *,
        limit: int,
        max_tokens: int | None,
        target_sources: int,
        max_per_source: int,
        source_coverage: bool,
    ) -> SelectionResult:
        if limit <= 0 or not items:
            return SelectionResult(items=[], tokens=0, source_count=0, max_per_source=0)

        selected: list[EvidenceItem] = []
        selected_ids: set[int] = set()
        source_counts: Counter[str] = Counter()
        used_tokens = 0
        allowed_sources: set[str] | None = None

        def add(item: EvidenceItem) -> bool:
            nonlocal used_tokens
            marker = id(item)
            if marker in selected_ids or len(selected) >= limit:
                return False
            cost = estimate_tokens(item.text)
            if max_tokens is not None and used_tokens + cost > max_tokens:
                return False
            selected.append(item)
            selected_ids.add(marker)
            source_counts[_source_key(item)] += 1
            used_tokens += cost
            return True

        if source_coverage:
            threshold = _source_threshold(items, self._min_evidence_score)
            allowed_sources = {
                _source_key(item)
                for item in items
                if _eligibility_score(item) >= threshold
            }
            if items:
                allowed_sources.add(_source_key(items[0]))
            for item in items:
                source = _source_key(item)
                if source in source_counts or source not in allowed_sources:
                    continue
                add(item)
                if len(source_counts) >= target_sources:
                    break

        for item in items:
            if allowed_sources is not None and _source_key(item) not in allowed_sources:
                continue
            if source_counts[_source_key(item)] >= max_per_source:
                continue
            add(item)

        for item in items:
            if allowed_sources is not None and _source_key(item) not in allowed_sources:
                continue
            add(item)

        return SelectionResult(
            items=selected,
            tokens=used_tokens,
            source_count=len(source_counts),
            max_per_source=max(source_counts.values(), default=0),
        )


def source_count(items: list[EvidenceItem]) -> int:
    return len({_source_key(item) for item in items})


def _source_threshold(items: list[EvidenceItem], min_score: float) -> float:
    top_score = max((_eligibility_score(item) for item in items), default=0.0)
    return max(min_score, top_score * _NEW_SOURCE_SCORE_RATIO)


def _eligibility_score(item: EvidenceItem) -> float:
    return item.retrieval_score if item.retrieval_score is not None else item.score


def _source_key(item: EvidenceItem) -> str:
    if item.file_id:
        return item.file_id
    return f"{item.source_type}:{item.table_id or item.source_span or 'unknown'}"


def _result(items: list[EvidenceItem]) -> SelectionResult:
    counts = Counter(_source_key(item) for item in items)
    return SelectionResult(
        items=items,
        tokens=sum(estimate_tokens(item.text) for item in items),
        source_count=len(counts),
        max_per_source=max(counts.values(), default=0),
    )
