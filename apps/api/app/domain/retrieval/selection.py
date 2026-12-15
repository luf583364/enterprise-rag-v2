"""Pure source-coverage and token-budget selection for retrieved evidence."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from app.domain.retrieval.evidence import EvidenceItem
from app.domain.knowledge_base.errors import KnowledgeBaseSnapshotError
from app.domain.retrieval.identifiers import extract_identifiers, matched_identifiers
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

    def for_rerank(self, items: list[EvidenceItem], budget: RetrievalBudget) -> SelectionResult:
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

    def for_context(self, items: list[EvidenceItem], budget: RetrievalBudget) -> SelectionResult:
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

    def with_table_start_context(
        self,
        selected: list[EvidenceItem],
        context: dict[tuple[str, ...], list[EvidenceItem]],
        *,
        max_items: int,
        max_tokens: int,
    ) -> SelectionResult:
        """Keep rows and their original table context together, in budget."""
        if not context:
            return _result(selected)
        kept: list[EvidenceItem] = []
        seen: set[tuple[str, ...]] = set()
        for key, starting_rows in context.items():
            group = [
                *starting_rows,
                *(item for item in selected if _table_context_key(item, len(key)) == key),
            ]
            for item in group:
                if _item_key(item) not in seen:
                    kept.append(item)
                    seen.add(_item_key(item))
        used_tokens = sum(estimate_tokens(item.text) for item in kept)
        if len(kept) > max_items or used_tokens > max_tokens:
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_TABLE_CONTEXT_BUDGET_EXCEEDED")
        for item in selected:
            cost = estimate_tokens(item.text)
            if _item_key(item) in seen or len(kept) >= max_items or used_tokens + cost > max_tokens:
                continue
            kept.append(item)
            seen.add(_item_key(item))
            used_tokens += cost
        return _result(kept)

    def with_complete_identifier_rows(
        self,
        query: str,
        candidates: list[EvidenceItem],
        selected: SelectionResult,
        budget: RetrievalBudget,
        *,
        max_tokens: int | None = None,
    ) -> SelectionResult:
        """Keep all bounded structured rows that exactly match query identifiers.

        ``context_top_n`` is a relevance default, not permission to truncate a
        logical table group.  The hard token budget still applies.
        """

        if not extract_identifiers(query):
            return selected
        identifiers = extract_identifiers(query)
        rows_by_identifier: dict[str, list[EvidenceItem]] = {
            identifier: [] for identifier in identifiers
        }
        for item in candidates:
            if not item.table_id or not item.row_id:
                continue
            for identifier in matched_identifiers(query, item.text):
                rows_by_identifier[identifier].append(item)
        exact_rows = _identifier_coverage_order(rows_by_identifier)
        selected_keys = {_item_key(item) for item in selected.items}
        if all(_item_key(item) in selected_keys for item in exact_rows):
            return selected

        ordered = [*exact_rows, *selected.items]
        kept: list[EvidenceItem] = []
        seen: set[tuple[str, ...]] = set()
        used_tokens = 0
        for item in ordered:
            key = _item_key(item)
            if key in seen:
                continue
            cost = estimate_tokens(item.text)
            token_limit = budget.max_context_tokens if max_tokens is None else max_tokens
            if used_tokens + cost > token_limit:
                continue
            seen.add(key)
            kept.append(item)
            used_tokens += cost
        return _result(kept)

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
                _source_key(item) for item in items if _eligibility_score(item) >= threshold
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


def context_dropped_count(candidates: list[EvidenceItem], kept: list[EvidenceItem]) -> int:
    """Added source context must not hide how many ranked candidates were dropped."""
    kept_keys = {_item_key(item) for item in kept}
    return sum(_item_key(item) not in kept_keys for item in candidates)


def _source_threshold(items: list[EvidenceItem], min_score: float) -> float:
    top_score = max((_eligibility_score(item) for item in items), default=0.0)
    return max(min_score, top_score * _NEW_SOURCE_SCORE_RATIO)


def _eligibility_score(item: EvidenceItem) -> float:
    return item.retrieval_score if item.retrieval_score is not None else item.score


def _source_key(item: EvidenceItem) -> str:
    if item.file_id:
        return item.file_id
    return f"{item.source_type}:{item.table_id or item.source_span or 'unknown'}"


def _item_key(item: EvidenceItem) -> tuple[str, ...]:
    return (
        item.source_type,
        item.file_id,
        item.table_id or "",
        item.row_id or "",
        item.source_span or "",
        item.text,
    )


def _table_context_key(item: EvidenceItem, key_size: int) -> tuple[str, ...]:
    if key_size == 4:
        return (item.kb_id, item.file_id, item.table_id or "", item.row_id or "")
    if key_size == 3:
        return (item.kb_id, item.file_id, item.table_id or "")
    return (item.file_id, item.table_id or "")


def _identifier_coverage_order(
    rows_by_identifier: dict[str, list[EvidenceItem]],
) -> list[EvidenceItem]:
    """Put one row per target first, then preserve complete target row groups."""

    ordered: list[EvidenceItem] = []
    for rows in rows_by_identifier.values():
        if rows:
            ordered.append(rows[0])
    for rows in rows_by_identifier.values():
        ordered.extend(rows[1:])
    return ordered


def _result(items: list[EvidenceItem]) -> SelectionResult:
    counts = Counter(_source_key(item) for item in items)
    return SelectionResult(
        items=items,
        tokens=sum(estimate_tokens(item.text) for item in items),
        source_count=len(counts),
        max_per_source=max(counts.values(), default=0),
    )
