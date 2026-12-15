"""Synthetic model/connection probes through the same bounded HTTP transport."""

from __future__ import annotations

import json
import math
import time
import base64
from collections.abc import Callable
from io import BytesIO
from urllib.parse import urlencode, urlsplit
from pydantic import ValidationError

from app.domain.model_access.catalog import (
    STRUCTURED_PURPOSES,
    documented_model_defaults,
    provider_for,
    supports_catalog,
)
from app.domain.model_access.contracts import CatalogEntryV1, ModelCapabilitiesV1
from app.domain.network_policy.targets import DestinationPolicy
from app.infrastructure.governed_http import GovernedHttpClient, ProviderRequestFailed
from app.infrastructure.llm.generator import _apply_chat_protocol
from app.infrastructure.llm.cloud_model_metadata import enrich_cloud_catalog


class ModelAccessProbe:
    def __init__(
        self, client: GovernedHttpClient | None = None, *, cloud_catalog_metadata: bool = False
    ) -> None:
        self.client = client or GovernedHttpClient()
        self.cloud_catalog_metadata = cloud_catalog_metadata

    def test(
        self,
        connection: dict,
        policy: DestinationPolicy,
        secret: str | None,
        model_id: str | None,
        purpose_id: str | None,
        authorize: Callable[[], None],
    ) -> None:
        adapter = connection["adapter_id"]
        base = connection["base_url"].rstrip("/")
        headers = {"Authorization": f"Bearer {secret}"} if secret else {}
        if adapter == "brave_search":
            response = self.client.request_json(
                policy,
                base + "/res/v1/web/search?" + urlencode({"q": "example domain", "count": 1}),
                authorize=authorize,
                method="GET",
                headers={"X-Subscription-Token": secret or ""},
            )
            try:
                results = response["web"]["results"]
                if not isinstance(results, list) or len(results) > 10:
                    raise ValueError()
                for item in results:
                    if not isinstance(item, dict):
                        raise ValueError()
                    title, url = item.get("title"), item.get("url")
                    description = item.get("description", "")
                    if (
                        not isinstance(title, str)
                        or not title.strip()
                        or len(title) > 2048
                        or not isinstance(url, str)
                        or not 0 < len(url) <= 2048
                        or not isinstance(description, str)
                        or len(description) > 16384
                    ):
                        raise ValueError()
                    parsed = urlsplit(url)
                    if (
                        parsed.scheme not in {"http", "https"}
                        or not parsed.hostname
                        or parsed.username is not None
                        or parsed.password is not None
                    ):
                        raise ValueError()
            except (KeyError, TypeError, ValueError):
                raise ProviderRequestFailed() from None
            return
        if adapter in {"bing_browser", "so_browser"}:
            from app.domain.web_search.ports import WebSearchQueryV1
            from app.infrastructure.web_search.bing_browser import BingBrowserSearchProvider
            from app.infrastructure.web_search.browser_common import BrowserSearchBlocked
            from app.infrastructure.web_search.so_browser import SoBrowserSearchProvider

            provider = (
                BingBrowserSearchProvider()
                if adapter == "bing_browser"
                else SoBrowserSearchProvider()
            )
            try:
                result = provider.search(
                    WebSearchQueryV1(query="Python official documentation", limit=1),
                    authorize=authorize,
                )
            except BrowserSearchBlocked as exc:
                # Preserve the search failure in the existing audited test result.
                raise ProviderRequestFailed(exc.code) from None
            if not result.hits:
                raise ProviderRequestFailed("SEARCH_RESULTS_EMPTY")
            return
        if not model_id:
            raise ProviderRequestFailed("MODEL_CONFIG_INVALID")
        if adapter == "jina_rerank" and purpose_id != "document_rerank":
            raise ProviderRequestFailed("MODEL_CAPABILITY_MISSING")
        if purpose_id == "ocr":
            if adapter != "glm" or connection["provider_key"] != "glm":
                raise ProviderRequestFailed("MODEL_CAPABILITY_MISSING")
            try:
                from PIL import Image, ImageDraw
            except ImportError:
                raise ProviderRequestFailed("MODEL_CAPABILITY_MISSING") from None
            from app.infrastructure.ocr.model_access_engine import (
                glm_ocr_payload,
                send_glm_ocr_image,
            )

            # Public, fixed pixels only: never a caller file, URL or OCR body.
            image = Image.new("RGB", (128, 32), "white")
            ImageDraw.Draw(image).text((4, 6), "OCR TEST 123", fill="black")
            output = BytesIO()
            image.resize((512, 128)).save(output, format="PNG")
            data_uri = "data:image/png;base64," + base64.b64encode(output.getvalue()).decode(
                "ascii"
            )
            pages = send_glm_ocr_image(
                self.client,
                policy,
                base + "/layout_parsing",
                glm_ocr_payload(model_id, data_uri),
                secret=lambda: secret,
                authorize=authorize,
                # The fixed-image cloud probe has taken over 40s; keep a bounded minute.
                timeout=60,
                page_number=1,
            )
            recognized = "".join(
                char for page in pages for char in page.text if char.isalnum()
            ).lower()
            if recognized != "ocrtest123":
                raise ProviderRequestFailed()
            return
        structured = purpose_id in STRUCTURED_PURPOSES
        messages = [
            {"role": "user", "content": 'Return JSON {"ok":true}.' if structured else "Reply OK."}
        ]
        if purpose_id == "embedding":
            path = "/api/embed" if adapter == "ollama" else "/embeddings"
            response = self.client.request_json(
                policy,
                base + path,
                authorize=authorize,
                headers=headers,
                payload={"model": model_id, "input": ["Synthetic connection test."]},
            )
            try:
                if adapter == "ollama":
                    vectors = response["embeddings"]
                else:
                    rows = response["data"]
                    if (
                        not isinstance(rows, list)
                        or len(rows) != 1
                        or not isinstance(rows[0], dict)
                    ):
                        raise ValueError()
                    vectors = [rows[0]["embedding"]]
                if not isinstance(vectors, list) or len(vectors) != 1:
                    raise ValueError()
                vector = vectors[0]
                if (
                    not isinstance(vector, list)
                    or not vector
                    or not all(
                        type(number) in {int, float} and math.isfinite(number) for number in vector
                    )
                ):
                    raise ValueError()
            except (KeyError, TypeError, ValueError, OverflowError):
                raise ProviderRequestFailed() from None
            return
        if purpose_id == "document_rerank":
            if adapter != "jina_rerank":
                raise ProviderRequestFailed("MODEL_CAPABILITY_MISSING")
            from app.infrastructure.rerank.model_access_provider import rerank_payload, send_rerank

            send_rerank(
                self.client,
                policy,
                base + "/rerank",
                rerank_payload(
                    model_id,
                    "A public synthetic question",
                    ["A synthetic document", "Another public document"],
                ),
                secret=lambda: secret,
                authorize=authorize,
                deadline=time.monotonic() + 10,
            )
            return
        payload = {"model": model_id, "messages": messages, "stream": False}
        if adapter == "ollama":
            payload["options"] = {"num_predict": 64}
            payload["think"] = False
            if structured:
                payload["format"] = "json"
            path = "/api/chat"
        else:
            payload["max_tokens"] = 64
            if structured:
                payload["response_format"] = {"type": "json_object"}
            _apply_chat_protocol(payload, connection["provider_key"])
            path = "/chat/completions"
        response = self.client.request_json(
            policy,
            base + path,
            authorize=authorize,
            headers=headers,
            payload=payload,
        )
        try:
            content = (
                response["message"]["content"]
                if adapter == "ollama"
                else response["choices"][0]["message"]["content"]
            )
            if not isinstance(content, str) or not content.strip():
                raise ValueError()
            if structured:
                value = json.loads(content)
                if not isinstance(value, dict) or value.get("ok") is not True:
                    raise ValueError()
        except (KeyError, IndexError, TypeError, ValueError):
            if structured:
                raise ProviderRequestFailed("MODEL_PROBE_INVALID_JSON_REPLY") from None
            raise ProviderRequestFailed() from None

    def discover(
        self,
        connection: dict,
        policy: DestinationPolicy,
        secret: str | None,
        authorize: Callable[[], None],
    ) -> list[CatalogEntryV1] | None:
        provider = provider_for(connection["provider_key"])
        if not supports_catalog(provider, connection["adapter_id"]):
            return None
        ollama = connection["adapter_id"] == "ollama"
        deadline = time.monotonic() + 10
        endpoint = {"ollama": "/api/tags", "openrouter": "/models/user"}.get(
            provider.provider_key, "/models"
        )
        catalog_url = connection["base_url"].rstrip("/") + endpoint
        response = self.client.request_json(
            policy,
            catalog_url,
            authorize=authorize,
            method="GET",
            headers={"Authorization": f"Bearer {secret}"} if secret else {},
        )
        rows = response.get("models" if ollama else "data")
        if not ollama and "data" not in response and isinstance(response.get("models"), list):
            rows = response["models"]
        if not ollama and "data" not in response and isinstance(response.get("models"), dict):
            mapping = response["models"]
            if len(mapping) > 1000 or any(
                not isinstance(item, dict) or item.get("id", key) != key
                for key, item in mapping.items()
            ):
                raise ProviderRequestFailed()
            rows = [dict(item, id=key) for key, item in mapping.items()]
        if not isinstance(rows, list) or len(rows) > 1000:
            raise ProviderRequestFailed()
        entries: dict[str, CatalogEntryV1] = {}
        for row in rows:
            name = row.get("name" if ollama else "id") if isinstance(row, dict) else None
            if not isinstance(name, str) or not 0 < len(name) <= 256 or not name.strip():
                raise ProviderRequestFailed()
            if any(ord(char) < 32 or ord(char) == 127 for char in name):
                raise ProviderRequestFailed()
            label = None if ollama else row.get("display_name")
            if not ollama and (label is None or isinstance(label, str) and not label.strip()):
                label = row.get("name")
            if label is not None and (
                not isinstance(label, str)
                or len(label) > 120
                or any(ord(char) < 32 or ord(char) == 127 for char in label)
            ):
                raise ProviderRequestFailed()
            if name not in entries:
                defaults = documented_model_defaults(connection["provider_key"], name)
                if provider.provider_key == "doubao" and row.get("domain") in (
                    "LLM",
                    "VLM",
                    "Embedding",
                ):
                    defaults["model_kind"] = "embedding" if row["domain"] == "Embedding" else "chat"
                metadata = dict(defaults.pop("metadata", {}))
                fields = {} if ollama else _catalog_fields(row, provider.provider_key)
                if fields:
                    metadata.update(fields)
                    defaults["metadata_source_ref"] = "; ".join(
                        filter(None, (catalog_url, defaults.get("metadata_source_ref")))
                    )
                if len(defaults.get("metadata_source_ref", "")) > 2048:
                    raise ProviderRequestFailed()
                try:
                    capabilities = (
                        ModelCapabilitiesV1.model_validate(metadata) if metadata else None
                    )
                except ValidationError:
                    raise ProviderRequestFailed() from None
                if (
                    capabilities
                    and capabilities.context_tokens
                    and capabilities.max_output_tokens
                    and capabilities.max_output_tokens >= capabilities.context_tokens
                ):
                    if provider.provider_key == "deepseek":
                        raise ProviderRequestFailed()
                    # Some catalogs allow the full window for output; publication needs room for input.
                    capabilities = capabilities.model_copy(update={"max_output_tokens": None})
                version = next(
                    (
                        value.strip()
                        for value in (row.get("model_version"), row.get("version"))
                        if isinstance(value, str)
                        and len(value) <= 120
                        and value.isprintable()
                        and value.strip()
                    ),
                    None,
                )
                entries[name] = CatalogEntryV1(
                    provider_key=connection["provider_key"],
                    model_id=name,
                    model_version=version,
                    version_source="account" if version else None,
                    display_name=(label.strip() if label else "") or name[:120],
                    source="discovered",
                    account_listed=True,
                    needs_review=not bool(
                        capabilities
                        and capabilities.context_tokens
                        and capabilities.max_output_tokens
                    ),
                    metadata=capabilities,
                    **defaults,
                )
        if self.cloud_catalog_metadata and policy.network_mode == "connected":
            enrich_cloud_catalog(entries, connection, self.client, authorize, deadline)
        return list(entries.values())


def _catalog_fields(row: dict, provider: str) -> dict:
    # Normalize documented wire fields without using the model name to infer capacity.
    fields = {}
    for container, names, target in (
        (row, ("context_window", "context_length", "contextWindow"), "context_tokens"),
        (row, ("max_output_tokens", "maxOutputTokens"), "max_output_tokens"),
        (row.get("top_provider"), ("context_length",), "context_tokens"),
        (row.get("top_provider"), ("max_completion_tokens",), "max_output_tokens"),
        (row.get("limit"), ("context",), "context_tokens"),
        (row.get("limit"), ("output",), "max_output_tokens"),
        (row.get("token_limits"), ("context_window",), "context_tokens"),
        (row.get("token_limits"), ("max_output_token_length",), "max_output_tokens"),
    ):
        if not isinstance(container, dict) or target in fields:
            continue
        for key in names:
            if key not in container:
                continue
            value = container[key]
            if provider == "doubao" and type(value) is int and value == 0:
                continue
            if value is not None and (type(value) is not int or not 0 < value <= 2**53 - 1):
                raise ProviderRequestFailed()
            fields[target] = value
            break
    modalities = row.get("architecture") or row.get("modalities") or row
    if isinstance(modalities, dict) and "input_modalities" in modalities:
        inputs = modalities["input_modalities"]
        if (
            not isinstance(inputs, list)
            or not inputs
            or not all(isinstance(value, str) for value in inputs)
        ):
            raise ProviderRequestFailed()
        if provider == "deepseek" and (
            len(inputs) > 2 or any(value not in ("text", "image") for value in inputs)
        ):
            raise ProviderRequestFailed()
        fields["vision"] = "image" in inputs
    params = row.get("supported_parameters")
    if (
        provider == "openrouter"
        and isinstance(params, list)
        and all(isinstance(p, str) for p in params)
    ):
        fields.update(tool_calls="tools" in params, structured_output="response_format" in params)
    features = row.get("features")
    if provider == "doubao" and isinstance(features, dict):
        for group, key, target in (
            ("tools", "function_calling", "tool_calls"),
            ("structured_outputs", "json_object", "structured_output"),
        ):
            options = features.get(group)
            if isinstance(options, dict) and type(options.get(key)) is bool:
                fields[target] = options[key]
    declared = row.get("capabilities")
    if isinstance(declared, dict):
        for key in ("streaming", "vision", "tool_calls", "structured_output"):
            if type(declared.get(key)) is bool:
                fields.setdefault(key, declared[key])
    return fields
