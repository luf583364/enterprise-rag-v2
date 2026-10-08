"""Local cross-encoder reranker (bge-reranker family) behind the Reranker seam.

Failure isolation mirrors V1's reranker discipline: a load or predict failure
degrades to the incoming order (a broken reranker must never break retrieval,
let alone a chat response). The heavy sentence-transformers import is lazy so
processes that never rerank never pay for torch.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from app.domain.retrieval.evidence import EvidenceItem
from app.domain.retrieval.rerank import RerankResult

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
        self._scorer = scorer  # injectable for tests; warmed at live API startup
        self._warmup_complete = False
        self._warmup_failed = False
        # A single local model instance is shared by the process. Loading and
        # predict are serialized because the provider does not guarantee that
        # concurrent calls on one torch model are safe.
        self._inference_lock = threading.Lock()

    def warmup(self) -> None:
        """Pay local model initialization once, before request execution budgets start."""

        with self._inference_lock:
            if self._warmup_complete:
                return
            try:
                self._scorer = self._scorer or self._load_scorer()
                # Fixed synthetic input exercises first inference without reading user data.
                float(self._scorer([("warmup", "warmup")])[0])
            except Exception as exc:
                self._scorer = None
                self._warmup_failed = True
                logger.warning(
                    "cross-encoder warmup failed (%s); keeping original order until restart",
                    type(exc).__name__,
                )
            self._warmup_complete = True

    def rerank(self, query: str, items: list[EvidenceItem]) -> list[EvidenceItem]:
        return self._rerank_head(query, items, max(1, self._config.top_n))

    def rerank_candidates(self, query: str, items: list[EvidenceItem]) -> list[EvidenceItem]:
        """Rerank an already policy-bounded candidate list in full."""

        return self._rerank_head(query, items, len(items))

    def rerank_candidates_with_trace(self, query: str, items: list[EvidenceItem]) -> RerankResult:
        return self._rerank_head_with_trace(query, items, len(items))

    def _rerank_head(self, query: str, items: list[EvidenceItem], top_n: int) -> list[EvidenceItem]:
        return self._rerank_head_with_trace(query, items, top_n).items

    def _rerank_head_with_trace(
        self, query: str, items: list[EvidenceItem], top_n: int
    ) -> RerankResult:
        if not items:
            return RerankResult(items=items)
        head = items[: max(1, top_n)]
        tail = items[len(head) :]
        queued_at = time.monotonic()
        queue_wait_ms = 0
        inference_ms = 0
        invocation_count = 0
        try:
            with self._inference_lock:
                queue_wait_ms = max(0, int((time.monotonic() - queued_at) * 1000))
                if self._warmup_failed:
                    return RerankResult(items=items, queue_wait_ms=queue_wait_ms)
                scorer = self._scorer or self._load_scorer()
                inference_started = time.monotonic()
                invocation_count = 1
                try:
                    scores = [float(s) for s in scorer([(query, item.text) for item in head])]
                finally:
                    inference_ms = max(0, int((time.monotonic() - inference_started) * 1000))
        except Exception as exc:
            logger.warning("cross-encoder rerank failed; keeping original order: %s", exc)
            return RerankResult(
                items=items,
                invocation_count=invocation_count,
                queue_wait_ms=queue_wait_ms,
                inference_ms=inference_ms,
            )
        order = sorted(range(len(head)), key=lambda i: scores[i], reverse=True)
        reranked = [head[i].model_copy(update={"score": scores[i]}) for i in order]
        return RerankResult(
            items=reranked + tail,
            invocation_count=invocation_count,
            queue_wait_ms=queue_wait_ms,
            inference_ms=inference_ms,
        )

    def _load_scorer(self) -> Scorer:
        from sentence_transformers import CrossEncoder

        model = CrossEncoder(
            self._config.model_path,
            device=self._config.device,
            max_length=self._config.max_length,
            local_files_only=True,
            trust_remote_code=False,
        )
        batch_size = self._config.batch_size

        def scorer(pairs: list[tuple[str, str]]) -> Sequence[float]:
            return model.predict(pairs, batch_size=batch_size)

        self._scorer = scorer
        return scorer
