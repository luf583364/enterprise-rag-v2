"""Published text reranking through the existing Reranker and HTTP ports.

Protocol: https://jina.ai/ (POST /v1/rerank). Only scores and input indices
are consumed; provider-returned documents never replace governed evidence.
"""

from __future__ import annotations

import json
import math
import time
from collections.abc import Callable
from datetime import UTC, datetime

from app.domain.model_access.catalog import provider_for
from app.domain.model_access.contracts import ConnectionDraftV1, ModelEntryV1, PurposeBindingV1
from app.domain.network_policy.contracts import MAX_EGRESS_WIRE_BYTES
from app.domain.network_policy.targets import DestinationPolicy
from app.domain.retrieval.evidence import EvidenceItem
from app.domain.retrieval.rerank import RerankResult
from app.domain.tokens.estimator import estimate_messages_tokens
from app.infrastructure.governed_http import GovernedHttpClient, ProviderRequestFailed


def rerank_payload(model_id: str, query: str, documents: list[str]) -> dict:
    return {
        "model": model_id,
        "query": query,
        "documents": documents,
        "top_n": len(documents),
        "return_documents": False,
    }


def send_rerank(client, destination, url, payload, *, secret, authorize, deadline):
    authorize()
    key = secret()
    if not key or not key.strip():
        raise ProviderRequestFailed("MODEL_SECRET_UNAVAILABLE")
    timeout = deadline - time.monotonic()
    if timeout <= 0:
        raise ProviderRequestFailed("MODEL_PROVIDER_TIMEOUT")
    response = client.request_json(
        destination,
        url,
        payload=payload,
        timeout=timeout,
        headers={"Authorization": f"Bearer {key}", "Accept": "application/json"},
        authorize=authorize,
    )
    count = len(payload["documents"])
    if time.monotonic() >= deadline:
        raise ProviderRequestFailed("MODEL_PROVIDER_TIMEOUT")
    try:
        if "error" in response or response.get("model", payload["model"]) != payload["model"]:
            raise ValueError()
        rows = response["results"]
        if not isinstance(rows, list) or len(rows) != count:
            raise ValueError()
        scores = {}
        for row in rows:
            index, score = row["index"], row["relevance_score"]
            if (
                type(index) is not int
                or not 0 <= index < count
                or index in scores
                or type(score) not in {int, float}
                or not math.isfinite(score)
                or not 0 <= score <= 1
            ):
                raise ValueError()
            scores[index] = float(score)
        return [(index, scores[index]) for index in sorted(scores, key=lambda i: (-scores[i], i))]
    except (KeyError, TypeError, ValueError, OverflowError):
        raise ProviderRequestFailed() from None


class PublishedReranker:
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
        deadline: datetime | None = None,
    ):
        if (
            connection.service_kind != "model"
            or connection.adapter_id != "jina_rerank"
            or connection.adapter_id not in provider_for(connection.provider_key).adapter_ids
            or model.model_kind != "rerank"
            or binding.purpose_id != "document_rerank"
            or model.connection_id != connection.connection_id
            or model.model_entry_id != binding.model_entry_id
            or model.revision != binding.model_revision
            or connection.destination_id != destination.destination_id
            or connection.destination_revision != destination.destination_revision
            or (binding.network_mode == "intranet" and destination.network_mode != "intranet")
            or connection.state == "disabled"
            or not model.capabilities.context_tokens
            or (deadline is not None and deadline.utcoffset() is None)
        ):
            raise ProviderRequestFailed("MODEL_CONFIG_INVALID")
        destination.check_url(connection.base_url)
        self.connection, self.model, self.binding, self.destination = (
            connection,
            model,
            binding,
            destination,
        )
        self.secret, self.authorize, self.client = secret, authorize, client or GovernedHttpClient()
        remaining = binding.timeout_seconds
        if deadline is not None:
            remaining = min(remaining, (deadline - datetime.now(UTC)).total_seconds())
        self.deadline = time.monotonic() + remaining

    def rerank(self, query: str, items: list[EvidenceItem]) -> list[EvidenceItem]:
        if not items:
            return []
        if not query.strip() or len(items) > 1000 or any(not item.text.strip() for item in items):
            raise ProviderRequestFailed("MODEL_INPUT_INVALID")
        payload = rerank_payload(self.model.model_id, query, [item.text for item in items])
        # Validate the complete wire input before any secret read or send. No
        # local truncation, implicit document drop, retry or alternate model.
        prompt = json.dumps(payload, ensure_ascii=False, allow_nan=False)
        if (
            len(prompt.encode()) > MAX_EGRESS_WIRE_BYTES
            or estimate_messages_tokens([prompt]) > self.model.capabilities.context_tokens
        ):
            raise ProviderRequestFailed("MODEL_INPUT_TOO_LARGE")
        timeout = self.deadline - time.monotonic()
        if timeout <= 0:
            raise ProviderRequestFailed("MODEL_PROVIDER_TIMEOUT")
        order = send_rerank(
            self.client,
            self.destination,
            self.connection.base_url.rstrip("/") + "/rerank",
            payload,
            secret=self.secret,
            authorize=lambda: self.authorize(prompt),
            deadline=self.deadline,
        )
        return [items[index].model_copy(update={"score": score}) for index, score in order]

    def rerank_candidates(self, query: str, items: list[EvidenceItem]) -> list[EvidenceItem]:
        return self.rerank(query, items)

    def rerank_candidates_with_trace(self, query: str, items: list[EvidenceItem]) -> RerankResult:
        started = time.monotonic()
        reranked = self.rerank(query, items)
        return RerankResult(
            items=reranked,
            invocation_count=1 if items else 0,
            inference_ms=max(0, int((time.monotonic() - started) * 1000)),
            applied=bool(items),
        )
