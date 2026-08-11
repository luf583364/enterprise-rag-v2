"""Retrieval orchestration (P3): planner + optional rerank.

Thin: the planner does table-fact-first / vector-fallback; the service adds an
optional reranker (NoopReranker by default — the real cross-encoder is a config
seam). Kept separate from answering so retrieval can be evaluated on its own
(the experiment platform varies chunking/embedding/top_k/reranker here).
"""

from __future__ import annotations

from datetime import date
from typing import Any, Mapping

from app.domain.retrieval.evidence import EvidencePack
from app.domain.retrieval.planner import RetrievalPlanner
from app.domain.retrieval.policy import RetrievalPolicy
from app.domain.retrieval.rerank import NoopReranker, Reranker
from app.domain.retrieval.selection import CoverageSelector, source_count
from app.domain.retrieval.identifiers import (
    MAX_IDENTIFIER_CONTEXT_TOKENS,
    prioritize_identifier_matches,
)


class RetrievalService:
    def __init__(
        self,
        planner: RetrievalPlanner,
        reranker: Reranker | None = None,
        default_top_k: int = 5,
        query_policy: Mapping[str, Any] | None = None,
        context_config: Mapping[str, Any] | None = None,
        min_evidence_score: float = 0.0,
        embedding_fingerprint: str = "",
        identifier_hybrid_enabled: bool = False,
    ) -> None:
        self._planner = planner
        self._reranker = reranker or NoopReranker()
        self._default_top_k = max(1, int(default_top_k))
        context = context_config or {}
        self._policy = (
            RetrievalPolicy(
                query_policy,
                default_candidate_k=self._default_top_k,
                default_context_top_n=int(context.get("default_top_n") or self._default_top_k),
                default_max_context_tokens=int(context.get("max_context_tokens") or 16000),
            )
            if query_policy is not None
            else None
        )
        self._selector = CoverageSelector(min_evidence_score=min_evidence_score)
        self._embedding_fingerprint = embedding_fingerprint
        self._identifier_hybrid_enabled = identifier_hybrid_enabled

    def retrieve(
        self,
        query: str,
        kb_id: str,
        *,
        company: str | None = None,
        top_k: int | None = None,
        metadata_filter: dict[str, object] | None = None,
        period_start: date | None = None,
        period_end: date | None = None,
    ) -> EvidencePack:
        effective_metadata_filter = _with_period_filter(
            metadata_filter,
            period_start=period_start,
            period_end=period_end,
        )
        if top_k is not None or self._policy is None:
            effective_top_k = self._default_top_k if top_k is None else max(1, int(top_k))
            pack = self._plan(
                query,
                kb_id,
                company=company,
                top_k=effective_top_k,
                metadata_filter=effective_metadata_filter,
            )
            reranked = self._reranker.rerank(query, pack.items)
            if self._identifier_hybrid_enabled:
                reranked = prioritize_identifier_matches(
                    query,
                    reranked,
                    text_of=lambda item: item.text,
                )
            pack.items = reranked
            pack.reranked = not isinstance(self._reranker, NoopReranker)
            pack.embedding_fingerprint = self._embedding_fingerprint
            return pack

        budget = self._policy.for_query(query)
        effective_top_k = budget.candidate_k
        pack = self._plan(
            query,
            kb_id,
            company=company,
            top_k=effective_top_k,
            metadata_filter=effective_metadata_filter,
        )
        retrieved = list(pack.items)
        rerank_input = self._selector.for_rerank(retrieved, budget)
        identifier_context_tokens = max(
            budget.max_context_tokens,
            MAX_IDENTIFIER_CONTEXT_TOKENS,
        )
        if self._identifier_hybrid_enabled:
            rerank_input = self._selector.with_complete_identifier_rows(
                query,
                retrieved,
                rerank_input,
                budget,
                max_tokens=identifier_context_tokens,
            )
        rerank_candidates = getattr(self._reranker, "rerank_candidates", None)
        reranked = (
            rerank_candidates(query, rerank_input.items)
            if callable(rerank_candidates)
            else self._reranker.rerank(query, rerank_input.items)
        )
        if self._identifier_hybrid_enabled:
            reranked = prioritize_identifier_matches(
                query,
                reranked,
                text_of=lambda item: item.text,
            )
        selected = self._selector.for_context(reranked, budget)
        identifier_rows_completed = False
        if self._identifier_hybrid_enabled:
            completed = self._selector.with_complete_identifier_rows(
                query,
                # The reranker may return only its semantic top-n. Deterministic
                # exact identifiers outrank that model budget, so completeness
                # must be restored from the governed retrieved candidate set.
                retrieved,
                selected,
                budget,
                max_tokens=identifier_context_tokens,
            )
            identifier_rows_completed = len(completed.items) > len(selected.items)
            selected = completed
        pack.items = selected.items
        pack.reranked = not isinstance(self._reranker, NoopReranker)
        pack.candidate_k = budget.candidate_k
        pack.retrieved_count = len(retrieved)
        pack.rerank_top_n = budget.rerank_top_n
        pack.rerank_input_count = len(rerank_input.items)
        pack.rerank_output_count = len(reranked)
        pack.context_default_top_n = budget.context_top_n
        pack.context_selected_count = len(selected.items)
        pack.context_dropped_count = max(0, len(reranked) - len(selected.items))
        pack.context_tokens = selected.tokens
        pack.context_selection_mode = (
            "identifier_complete_rows" if identifier_rows_completed else budget.selection_mode
        )
        pack.candidate_source_count = source_count(retrieved)
        pack.selected_source_count = selected.source_count
        pack.max_chunks_per_source = selected.max_per_source
        pack.embedding_fingerprint = self._embedding_fingerprint
        return pack

    def _plan(
        self,
        query: str,
        kb_id: str,
        *,
        company: str | None,
        top_k: int,
        metadata_filter: dict[str, object] | None,
    ) -> EvidencePack:
        if metadata_filter is None:
            return self._planner.plan(
                query,
                kb_id,
                company=company,
                top_k=top_k,
            )
        return self._planner.plan(
            query,
            kb_id,
            company=company,
            top_k=top_k,
            metadata_filter=metadata_filter,
        )


def _with_period_filter(
    metadata_filter: dict[str, object] | None,
    *,
    period_start: date | None,
    period_end: date | None,
) -> dict[str, object] | None:
    if period_start is None and period_end is None:
        return metadata_filter
    if period_start is None or period_end is None or period_end < period_start:
        raise ValueError("retrieval period must be a complete ordered range")
    merged = dict(metadata_filter or {})
    expected = {
        "start": period_start.isoformat(),
        "end": period_end.isoformat(),
    }
    existing = merged.get("document_date_range")
    if existing is not None and existing != expected:
        raise ValueError("retrieval period conflicts with metadata filter")
    merged["document_date_range"] = expected
    return merged
