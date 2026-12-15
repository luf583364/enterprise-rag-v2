"""Cloud-primary embedding providers with local SentenceTransformer fallback.

Owner decision for P2: Zhipu/GLM cloud embeddings are primary, a local
SentenceTransformer model is the fallback. The local model dependency is lazy so
dev/test can run without downloading a model; production must provide the model
path/name and install the optional embedding dependency.
"""

from __future__ import annotations

from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.tokens.embedding_budget import EmbeddingInputBudget, zhipu_input_budget
from app.infrastructure.llm.model_runtime_scope import require_legacy_model_access

import json
import logging
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from app.infrastructure.embedding.base import (
    EmbeddingError,
    EmbeddingProvider,
    ensure_embedding_count,
)

logger = logging.getLogger(__name__)

DEFAULT_ZHIPU_EMBEDDING_URL = "https://open.bigmodel.cn/api/paas/v4/embeddings"
DEFAULT_ZHIPU_EMBEDDING_MODEL = "embedding-3"
DEFAULT_EMBEDDING_BATCH_SIZE = 16
DEFAULT_EMBEDDING_TIMEOUT_SECONDS = 60


def _batches(items: list[str], size: int) -> list[list[str]]:
    batch_size = max(1, size)
    return [items[index : index + batch_size] for index in range(0, len(items), batch_size)]


@dataclass(frozen=True)
class ZhipuEmbeddingConfig:
    api_key: str
    model: str = DEFAULT_ZHIPU_EMBEDDING_MODEL
    base_url: str = DEFAULT_ZHIPU_EMBEDDING_URL
    timeout_seconds: int = DEFAULT_EMBEDDING_TIMEOUT_SECONDS
    batch_size: int = DEFAULT_EMBEDDING_BATCH_SIZE


class ZhipuEmbeddingProvider:
    def __init__(self, config: ZhipuEmbeddingConfig) -> None:
        if not config.api_key.strip():
            raise ValueError("ZHIPU embedding api key is required")
        self._config = config

    @property
    def fingerprint(self) -> str:
        return f"zhipu:{self._config.model}"

    @property
    def input_budget(self) -> EmbeddingInputBudget | None:
        return zhipu_input_budget(self._config.model)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        clean_texts = [str(text or "") for text in texts]
        if not clean_texts:
            return []

        budget = self.input_budget
        if budget is not None and any(not budget.fits(text) for text in clean_texts):
            raise EmbeddingError("MODEL_INPUT_TOO_LARGE")

        embeddings: list[list[float]] = []
        for batch in _batches(clean_texts, min(64, self._config.batch_size)):
            embeddings.extend(self._request_batch(batch))

        ensure_embedding_count(clean_texts, embeddings, provider="zhipu")
        return embeddings

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([str(text or "")])[0]

    def _request_batch(self, texts: list[str]) -> list[list[float]]:
        request = urllib.request.Request(
            self._config.base_url,
            data=json.dumps({"model": self._config.model, "input": texts}).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self._config.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        require_legacy_model_access()
        try:
            with urllib.request.urlopen(request, timeout=self._config.timeout_seconds) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (OSError, urllib.error.HTTPError, json.JSONDecodeError) as exc:
            raise EmbeddingError(f"zhipu embedding request failed: {exc}") from exc

        return _parse_zhipu_embeddings(payload)


def _parse_zhipu_embeddings(payload: dict[str, Any]) -> list[list[float]]:
    items = payload.get("data")
    if not isinstance(items, list):
        raise EmbeddingError("zhipu embedding response missing data list")

    vectors: list[list[float]] = []
    for item in sorted(items, key=lambda value: value.get("index", 0)):
        vector = item.get("embedding") if isinstance(item, dict) else None
        if not isinstance(vector, list):
            raise EmbeddingError("zhipu embedding response missing vector")
        vectors.append([float(value) for value in vector])
    return vectors


@dataclass(frozen=True)
class SentenceTransformerConfig:
    model_name: str
    device: str = "cpu"
    normalize_embeddings: bool = True
    local_files_only: bool = True


class SentenceTransformerEmbeddingProvider:
    def __init__(self, config: SentenceTransformerConfig) -> None:
        if not config.model_name.strip():
            raise ValueError("local embedding model name/path is required")
        self._config = config
        self._model = None
        # Lazy model construction and encode share mutable framework state.
        # Cross-KB retrieval can call one provider from several worker threads.
        self._inference_lock = threading.Lock()

    @property
    def fingerprint(self) -> str:
        normalized = "normalized" if self._config.normalize_embeddings else "raw"
        return f"sentence-transformer:{self._config.model_name}:{normalized}"

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        clean_texts = [str(text or "") for text in texts]
        if not clean_texts:
            return []
        require_legacy_model_access()
        with self._inference_lock:
            embeddings = self._model_instance().encode(
                clean_texts,
                convert_to_numpy=True,
                normalize_embeddings=self._config.normalize_embeddings,
            )
        vectors = embeddings.tolist() if hasattr(embeddings, "tolist") else embeddings
        ensure_embedding_count(clean_texts, vectors, provider="sentence-transformer")
        return vectors

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([str(text or "")])[0]

    def _model_instance(self):
        if self._model is not None:
            return self._model
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise EmbeddingError(
                "sentence-transformers is not installed; install apps/api[embedding]"
            ) from exc

        try:
            self._model = SentenceTransformer(
                self._config.model_name,
                device=self._config.device,
                local_files_only=self._config.local_files_only,
            )
        except EgressPolicyDenied:
            raise
        except Exception as exc:
            raise EmbeddingError(f"local embedding model load failed: {exc}") from exc
        return self._model


class FallbackEmbeddingProvider:
    def __init__(self, primary: EmbeddingProvider, fallback: EmbeddingProvider) -> None:
        self._primary = primary
        self._fallback = fallback

    @property
    def input_budget(self) -> EmbeddingInputBudget | None:
        return getattr(self._primary, "input_budget", None)

    def _validate_input_size(self, texts: list[str]) -> None:
        budget = self.input_budget
        if budget is not None and any(not budget.fits(text) for text in texts):
            raise EmbeddingError("MODEL_INPUT_TOO_LARGE")

    @property
    def fingerprint(self) -> str:
        primary = getattr(self._primary, "fingerprint", "unknown")
        fallback = getattr(self._fallback, "fingerprint", "unknown")
        return f"fallback:{primary}|{fallback}"

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self._validate_input_size(texts)
        try:
            return self._primary.embed_documents(texts)
        except EgressPolicyDenied:
            raise
        except Exception as exc:
            logger.warning("embedding primary failed; falling back to local provider: %s", exc)
            return self._fallback.embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        self._validate_input_size([text])
        try:
            return self._primary.embed_query(text)
        except EgressPolicyDenied:
            raise
        except Exception as exc:
            logger.warning("embedding primary failed; falling back to local provider: %s", exc)
            return self._fallback.embed_query(text)
