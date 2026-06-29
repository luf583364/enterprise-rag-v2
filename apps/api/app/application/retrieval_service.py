"""Retrieval orchestration (P3): planner + optional rerank.

Thin: the planner does table-fact-first / vector-fallback; the service adds an
optional reranker (NoopReranker by default — the real cross-encoder is a config
seam). Kept separate from answering so retrieval can be evaluated on its own
(the experiment platform varies chunking/embedding/top_k/reranker here).
"""

from __future__ import annotations

from app.domain.retrieval.evidence import EvidencePack
from app.domain.retrieval.planner import RetrievalPlanner
from app.domain.retrieval.rerank import NoopReranker, Reranker


class RetrievalService:
    def __init__(self, planner: RetrievalPlanner, reranker: Reranker | None = None) -> None:
        self._planner = planner
        self._reranker = reranker or NoopReranker()

    def retrieve(
        self, query: str, kb_id: str, *, company: str | None = None, top_k: int = 5
    ) -> EvidencePack:
        pack = self._planner.plan(query, kb_id, company=company, top_k=top_k)
        reranked = self._reranker.rerank(query, pack.items)
        pack.items = reranked
        pack.reranked = not isinstance(self._reranker, NoopReranker)
        return pack
