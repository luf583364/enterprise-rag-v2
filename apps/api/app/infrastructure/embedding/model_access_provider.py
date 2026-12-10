"""Published embedding bindings use the existing provider and governed HTTP ports.

Protocol references: https://docs.ollama.com/api/embed and
https://developers.openai.com/api/reference/resources/embeddings/methods/create .
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from collections.abc import Callable

from app.domain.model_access.catalog import provider_for
from app.domain.model_access.contracts import ConnectionDraftV1, ModelEntryV1, PurposeBindingV1
from app.domain.network_policy.targets import DestinationPolicy
from app.domain.tokens.estimator import estimate_messages_tokens
from app.domain.tokens.embedding_budget import EmbeddingInputBudget, zhipu_input_budget
from app.infrastructure.embedding.base import EmbeddingError, PUBLISHED_EMBEDDING_FINGERPRINT_PREFIX
from app.infrastructure.embedding.providers import DEFAULT_EMBEDDING_BATCH_SIZE
from app.infrastructure.governed_http import GovernedHttpClient, ProviderRequestFailed


def published_embedding_fingerprint(
    connection: ConnectionDraftV1,
    model: ModelEntryV1,
) -> str:
    """Return vector-space identity without credentials or a provider request."""

    identity = (
        connection.adapter_id,
        connection.base_url.rstrip("/"),
        model.model_id,
        model.capabilities.embedding_space_id,
        model.capabilities.embedding_dimensions,
    )
    return (
        PUBLISHED_EMBEDDING_FINGERPRINT_PREFIX
        + hashlib.sha256(json.dumps(identity, separators=(",", ":")).encode()).hexdigest()
    )


class PublishedEmbeddingProvider:
    def __init__(
        self,
        connection: ConnectionDraftV1,
        model: ModelEntryV1,
        binding: PurposeBindingV1,
        destination: DestinationPolicy,
        *,
        secret: Callable[[], str | None],
        authorize: Callable[[str], None],
        client: GovernedHttpClient | None = None,
    ) -> None:
        caps = model.capabilities
        if (
            connection.service_kind != "model"
            or model.model_kind != "embedding"
            or binding.purpose_id != "embedding"
            or connection.adapter_id not in {"glm", "ollama", "openai_compatible"}
            or connection.adapter_id not in provider_for(connection.provider_key).adapter_ids
            or model.connection_id != connection.connection_id
            or binding.model_entry_id != model.model_entry_id
            or binding.model_revision != model.revision
            or destination.destination_id != connection.destination_id
            or destination.destination_revision != connection.destination_revision
            or (binding.network_mode == "intranet" and destination.network_mode != "intranet")
            or connection.state == "disabled"
            or not caps.context_tokens
            or not caps.embedding_dimensions
            or not caps.embedding_space_id
        ):
            raise EmbeddingError("MODEL_CONFIG_INVALID")
        destination.check_url(connection.base_url)
        self._connection, self._model, self._binding = connection, model, binding
        self._destination, self._secret, self._authorize = destination, secret, authorize
        self._client = client or GovernedHttpClient()
        self._deadline = time.monotonic() + binding.timeout_seconds

    @property
    def fingerprint(self) -> str:
        # Credential rotation and display names do not change the vector space.
        return published_embedding_fingerprint(self._connection, self._model)

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]

    @property
    def input_budget(self) -> EmbeddingInputBudget | None:
        if self._connection.adapter_id == "glm":
            return zhipu_input_budget(self._model.model_id, self._model.capabilities.context_tokens)
        return None

    def _validate_input_size(self, text: str) -> None:
        budget = self.input_budget
        if (budget is not None and not budget.fits(text)) or (
            estimate_messages_tokens([self._input([text])])
            > self._model.capabilities.context_tokens
        ):
            raise EmbeddingError("MODEL_INPUT_TOO_LARGE")

    def authorize_cached_query(self, text: str) -> None:
        """Revalidate a request-scoped cache hit without repeating provider inference."""

        if not isinstance(text, str) or not text.strip():
            raise EmbeddingError("MODEL_INPUT_INVALID")
        prompt = self._input([text])
        self._validate_input_size(text)
        self._authorize(prompt)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if any(not isinstance(text, str) or not text.strip() for text in texts):
            raise EmbeddingError("MODEL_INPUT_INVALID")
        limit = self._model.capabilities.context_tokens
        # Validate every input before sending any part of a rejected operation.
        for text in texts:
            self._validate_input_size(text)
        batches: list[list[str]] = []
        batch: list[str] = []
        for text in texts:
            candidate = [*batch, text]
            if batch and (
                len(candidate) > DEFAULT_EMBEDDING_BATCH_SIZE
                or estimate_messages_tokens([self._input(candidate)]) > limit
            ):
                batches.append(batch)
                batch = []
            batch.append(text)
        batches.append(batch)
        result: list[list[float]] = []
        for batch in batches:
            result.extend(self._request_batch(batch))
        return result

    @staticmethod
    def _input(texts: list[str]) -> str:
        return json.dumps(texts, ensure_ascii=False, separators=(",", ":"))

    def _request_batch(self, texts: list[str]) -> list[list[float]]:
        prompt = self._input(texts)
        self._authorize(prompt)
        secret = self._secret()
        ollama = self._connection.adapter_id == "ollama"
        if not ollama and (not secret or not secret.strip()):
            raise EmbeddingError("MODEL_SECRET_UNAVAILABLE")
        timeout = self._deadline - time.monotonic()
        if timeout <= 0:
            raise EmbeddingError("MODEL_PROVIDER_TIMEOUT")
        payload = {"model": self._model.model_id, "input": texts}
        if ollama:
            # Ollama defaults to truncation; an index must never conceal lost text.
            payload["truncate"] = False
        else:
            payload["encoding_format"] = "float"
        try:
            response = self._client.request_json(
                self._destination,
                self._connection.base_url.rstrip("/") + ("/api/embed" if ollama else "/embeddings"),
                authorize=lambda: self._authorize(prompt),
                headers={"Authorization": f"Bearer {secret}"} if secret else {},
                payload=payload,
                timeout=timeout,
            )
        except ProviderRequestFailed as exc:
            raise EmbeddingError(exc.code) from None
        try:
            if "error" in response:
                raise ValueError()
            if ollama:
                vectors = response["embeddings"]
            else:
                rows = response["data"]
                if not isinstance(rows, list) or len(rows) != len(texts):
                    raise ValueError()
                by_index = {}
                for row in rows:
                    index = row.get("index") if isinstance(row, dict) else None
                    if type(index) is not int or not 0 <= index < len(texts) or index in by_index:
                        raise ValueError()
                    by_index[index] = row["embedding"]
                vectors = [by_index[index] for index in range(len(texts))]
            if not isinstance(vectors, list) or len(vectors) != len(texts):
                raise ValueError()
            for vector in vectors:
                if (
                    not isinstance(vector, list)
                    or len(vector) != self._model.capabilities.embedding_dimensions
                    or not all(
                        type(value) in {int, float} and math.isfinite(value) for value in vector
                    )
                    or not any(vector)
                ):
                    raise ValueError()
            return [[float(value) for value in vector] for vector in vectors]
        except (KeyError, TypeError, ValueError, OverflowError):
            raise EmbeddingError("MODEL_PROVIDER_REJECTED") from None
