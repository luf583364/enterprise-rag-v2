"""Local cross-encoder reranker (bge-reranker family) behind the Reranker seam.

Failure isolation mirrors V1's reranker discipline: a load or predict failure
degrades to the incoming order (a broken reranker must never break retrieval,
let alone a chat response). The heavy sentence-transformers import is lazy so
processes that never rerank never pay for torch.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from app.domain.retrieval.evidence import EvidenceItem

logger = logging.getLogger(__name__)

Scorer = Callable[[list[tuple[str, str]]], Sequence[float]]


@dataclass(frozen=True)
class CrossEncoderConfig:
    model_path: str
    device: str | None = None  # None → sentence-transformers auto-detect
    max_length: int = 512
    batch_size: int = 16
    top_n: int = 20  # only the first N candidates are scored (latency control)


class CrossEncoderReranker:
    def __init__(self, config: CrossEncoderConfig, *, scorer: Scorer | None = None) -> None:
        self._config = config
        self._scorer = scorer  # injectable for tests; lazily built otherwise
        # A single local model instance is shared by the process. Loading and
        # predict are serialized because the provider does not guarantee that
        # concurrent calls on one torch model are safe.
        self._inference_lock = threading.Lock()

    def rerank(self, query: str, items: list[EvidenceItem]) -> list[EvidenceItem]:
        return self._rerank_head(query, items, max(1, self._config.top_n))

    def rerank_candidates(self, query: str, items: list[EvidenceItem]) -> list[EvidenceItem]:
        """Rerank an already policy-bounded candidate list in full."""

        return self._rerank_head(query, items, len(items))

    def _rerank_head(self, query: str, items: list[EvidenceItem], top_n: int) -> list[EvidenceItem]:
        if not items:
            return items
        head = items[: max(1, top_n)]
        tail = items[len(head) :]
        try:
            with self._inference_lock:
                scorer = self._scorer or self._load_scorer()
                scores = [float(s) for s in scorer([(query, item.text) for item in head])]
        except Exception as exc:
            logger.warning("cross-encoder rerank failed; keeping original order: %s", exc)
            return items
        order = sorted(range(len(head)), key=lambda i: scores[i], reverse=True)
        reranked = [head[i].model_copy(update={"score": scores[i]}) for i in order]
        return reranked + tail

    def _load_scorer(self) -> Scorer:
        from sentence_transformers import CrossEncoder

        model = CrossEncoder(
            self._config.model_path,
            device=self._config.device,
            max_length=self._config.max_length,
        )
        batch_size = self._config.batch_size

        def scorer(pairs: list[tuple[str, str]]) -> Sequence[float]:
            return model.predict(pairs, batch_size=batch_size)

        self._scorer = scorer
        return scorer
