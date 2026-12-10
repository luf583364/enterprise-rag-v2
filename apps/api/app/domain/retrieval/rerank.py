"""Reranker seam (P3).

A `Reranker` reorders evidence by relevance. The real cross-encoder
(bge-reranker, like V1) is a Tier-3 experiment-core component — wired from
config when a model is provided, exactly like the embedder. `NoopReranker` is
the deterministic default so the retrieval pipeline runs without the heavy model.
Per the boundaries doc, the real interface is finalized when the first real
cross-encoder lands; this is the minimal seam.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from app.domain.retrieval.evidence import EvidenceItem


@dataclass(frozen=True, slots=True)
class RerankResult:
    items: list[EvidenceItem]
    invocation_count: int = 0
    queue_wait_ms: int = 0
    inference_ms: int = 0
    applied: bool = False


@runtime_checkable
class Reranker(Protocol):
    def rerank(self, query: str, items: list[EvidenceItem]) -> list[EvidenceItem]: ...


@runtime_checkable
class WarmableReranker(Reranker, Protocol):
    """Optional startup hook; unavailable models retain their documented fallback."""

    def warmup(self) -> None: ...


class NoopReranker:
    """Identity reranker — keeps the planner's order (table-fact first)."""

    def rerank(self, query: str, items: list[EvidenceItem]) -> list[EvidenceItem]:
        return items
