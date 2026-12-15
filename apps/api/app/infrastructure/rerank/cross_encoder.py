"""Rank authorized candidates using a local cross-encoder child process."""

from __future__ import annotations

import logging
import math
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from app.domain.retrieval.evidence import EvidenceItem
from app.domain.retrieval.rerank import RerankResult
from app.infrastructure.rerank.cross_encoder_worker import CrossEncoderWorker

logger = logging.getLogger(__name__)

_REQUEST_TIMEOUT_SECONDS = 6.0
_WARMUP_TIMEOUT_SECONDS = 45.0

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
        self._scorer = scorer
        self._worker = CrossEncoderWorker(config)
        self._warmup_complete = False
        self._warmup_failed = False
        self._recovering = False
        # The worker accepts one request at a time.
        self._inference_lock = threading.Lock()

    def warmup(self) -> None:
        """Pay local model initialization once, before request execution budgets start."""

        with self._inference_lock:
            if not self._warmup_complete:
                self._warmup_locked()

    def _warmup_locked(self) -> None:
        try:
            # Fixed synthetic input exercises first inference without reading user data.
            self._score([("warmup", "warmup")], timeout=_WARMUP_TIMEOUT_SECONDS)
        except Exception as exc:
            self._worker.close()
            self._warmup_failed = True
            logger.warning(
                "cross-encoder warmup failed (%s); keeping original order until restart",
                type(exc).__name__,
            )
        self._warmup_complete = True

    def _recover_worker(self) -> None:
        with self._inference_lock:
            if self._recovering:
                try:
                    self._warmup_locked()
                finally:
                    self._recovering = False

    def close(self) -> None:
        with self._inference_lock:
            self._recovering = False
            self._worker.close()
            self._warmup_complete = self._warmup_failed = False

    def rerank(self, query: str, items: list[EvidenceItem]) -> list[EvidenceItem]:
        return self.rerank_with_trace(query, items).items

    def rerank_with_trace(self, query: str, items: list[EvidenceItem]) -> RerankResult:
        return self._rerank_head_with_trace(query, items, self._config.top_n)

    def rerank_candidates(self, query: str, items: list[EvidenceItem]) -> list[EvidenceItem]:
        """Rerank an already policy-bounded candidate list in full."""

        return self.rerank_candidates_with_trace(query, items).items

    def rerank_candidates_with_trace(self, query: str, items: list[EvidenceItem]) -> RerankResult:
        return self._rerank_head_with_trace(query, items, len(items))

    def _rerank_head_with_trace(
        self, query: str, items: list[EvidenceItem], top_n: int
    ) -> RerankResult:
        if not items or self._recovering:
            return RerankResult(items=items)
        head = items[: max(1, top_n)]
        tail = items[len(head) :]
        queued_at = time.monotonic()
        deadline = queued_at + _REQUEST_TIMEOUT_SECONDS
        inference_ms = 0
        invocation_count = 0
        acquired = self._inference_lock.acquire(timeout=_REQUEST_TIMEOUT_SECONDS)
        inference_started = time.monotonic()
        queue_wait_ms = max(0, int((inference_started - queued_at) * 1000))
        try:
            if not acquired or inference_started >= deadline:
                raise TimeoutError("local rerank queue deadline exceeded")
            if self._warmup_failed or self._recovering:
                return RerankResult(items=items, queue_wait_ms=queue_wait_ms)
            invocation_count = 1
            scores = self._score(
                [(query, item.text) for item in head],
                timeout=deadline - inference_started,
            )
            inference_ms = max(0, int((time.monotonic() - inference_started) * 1000))
        except Exception as exc:
            if invocation_count:
                inference_ms = max(0, int((time.monotonic() - inference_started) * 1000))
                if self._scorer is None and isinstance(exc, OSError):
                    self._recovering = True
                    try:
                        threading.Thread(
                            target=self._recover_worker, name="cross-encoder-recovery", daemon=True
                        ).start()
                    except RuntimeError:
                        self._recovering = False
                        self._warmup_failed = True
                        logger.warning("could not start local rerank recovery")
            logger.warning(
                "cross-encoder rerank failed (%s); keeping original order",
                type(exc).__name__,
            )
            return RerankResult(
                items=items,
                invocation_count=invocation_count,
                queue_wait_ms=queue_wait_ms,
                inference_ms=inference_ms,
            )
        finally:
            if acquired:
                self._inference_lock.release()
        order = sorted(range(len(head)), key=lambda i: scores[i], reverse=True)
        reranked = [head[i].model_copy(update={"score": scores[i]}) for i in order]
        return RerankResult(
            items=reranked + tail,
            invocation_count=invocation_count,
            queue_wait_ms=queue_wait_ms,
            inference_ms=inference_ms,
            applied=True,
        )

    def _score(self, pairs: list[tuple[str, str]], *, timeout: float) -> list[float]:
        raw = (
            self._scorer(pairs)
            if self._scorer is not None
            else self._worker.score(pairs, timeout=timeout)
        )
        scores = [float(score) for score in raw]
        if len(scores) != len(pairs) or not all(math.isfinite(score) for score in scores):
            raise ValueError("invalid reranker score vector")
        return scores
