"""Anonymous capacity suggestions for exact cloud provider and model identities."""

import time
from collections.abc import Callable

from app.domain.model_access.contracts import CatalogEntryV1, ModelCapabilitiesV1
from app.domain.network_policy.targets import DestinationDenied, DestinationPolicy
from app.infrastructure.governed_http import GovernedHttpClient, ProviderRequestFailed
from app.infrastructure.llm.glm_catalog_documentation import OVERVIEW_DESTINATION, OVERVIEW_URL, parse_chat_limits


# Regional and subscription endpoints can serve different models under the same ID.
PROVIDER_SHARDS = {
    ("glm", "https://open.bigmodel.cn/api/paas/v4"): "zhipuai",
    ("openai", "https://api.openai.com/v1"): "openai",
    ("deepseek", "https://api.deepseek.com"): "deepseek",
    ("deepseek", "https://api.deepseek.com/v1"): "deepseek",
    ("moonshot", "https://api.moonshot.cn/v1"): "moonshotai-cn",
    ("moonshot", "https://api.moonshot.ai/v1"): "moonshotai",
    ("gemini", "https://generativelanguage.googleapis.com/v1beta/openai"): "google",
    ("siliconflow", "https://api.siliconflow.cn/v1"): "siliconflow-cn",
    ("siliconflow", "https://api.siliconflow.com/v1"): "siliconflow",
    ("openrouter", "https://openrouter.ai/api/v1"): "openrouter",
    ("doubao", "https://ark.cn-beijing.volces.com/api/v3"): "volcengine",
}


def community_fields(row: dict) -> dict:
    limit = row.get("limit")
    modalities = row.get("modalities")
    if not isinstance(limit, dict) or not isinstance(modalities, dict) or modalities.get("output") != ["text"]:
        return {}
    if row.get("type") != "chat":
        return {}
    fields = {}
    for key, field in (("context", "context_tokens"), ("output", "max_output_tokens")):
        value = limit.get(key)
        if type(value) is int and 0 < value <= 2**53 - 1:
            fields[field] = value
    capabilities = row.get("capabilities")
    if isinstance(capabilities, dict):
        tools = capabilities.get("tools")
        if isinstance(tools, dict) and type(tools.get("supported")) is bool:
            fields["tool_calls"] = tools["supported"]
        if type(capabilities.get("structured_output")) is bool:
            fields["structured_output"] = capabilities["structured_output"]
    inputs = modalities.get("input")
    if isinstance(inputs, list) and inputs and all(isinstance(item, str) for item in inputs):
        fields["vision"] = any(value == "image" or value.startswith("image/") for value in inputs)
    return fields


def read_provider_shard(client, shard: str, authorize, timeout: float) -> tuple[str, dict]:
    url = f"https://models.dev/experimental/v2.0/providers/{shard}.json"
    policy = DestinationPolicy(destination_id="public-model-metadata", destination_revision=1,
                               display_name="Models.dev 公开模型参数", network_mode="connected", base_url=url)
    data = client.request_json(policy, url, method="GET", authorize=authorize, timeout=timeout, max_bytes=1_048_576)
    if data.get("id") != shard or not isinstance(data.get("models"), dict) or len(data["models"]) > 1000:
        raise ProviderRequestFailed()
    return url, data["models"]


def enrich_cloud_catalog(entries: dict[str, CatalogEntryV1], connection: dict, client: GovernedHttpClient,
                         authorize: Callable[[], None], deadline: float) -> None:
    shard = PROVIDER_SHARDS.get((connection["provider_key"], connection["base_url"].rstrip("/")))
    if not entries or not shard:
        return
    limits = {}
    if shard == "zhipuai" and any(not e.metadata or not e.metadata.max_output_tokens or not e.metadata.context_tokens for e in entries.values()):
        remaining = deadline - time.monotonic()
        if remaining > 0:
            try:
                document = client.request_bytes(OVERVIEW_DESTINATION, OVERVIEW_URL, method="GET", authorize=authorize,
                                                headers={"Accept": "text/markdown"}, timeout=remaining / 2, max_bytes=262_144)
                limits = parse_chat_limits(document)
            except (ProviderRequestFailed, DestinationDenied, UnicodeDecodeError):
                authorize()
    rows = {}
    source = ""
    remaining = deadline - time.monotonic()
    if remaining > 0 and any(not e.metadata or None in (e.metadata.context_tokens, e.metadata.max_output_tokens,
                                                         e.metadata.structured_output, e.metadata.vision, e.metadata.tool_calls)
                             for e in entries.values()):
        try:
            source, rows = read_provider_shard(client, shard, authorize, remaining)
        except (ProviderRequestFailed, DestinationDenied):
            authorize()
    for model_id, entry in entries.items():
        if entry.model_kind not in (None, "chat"):
            continue
        known = entry.metadata.model_dump(exclude_none=True) if entry.metadata else {}
        sources = [entry.metadata_source_ref] if entry.metadata_source_ref else []
        budgets = limits.get(model_id.lower())
        if budgets and ("context_tokens" not in known or "max_output_tokens" not in known):
            if known.get("context_tokens", budgets[0]) > known.get("max_output_tokens", budgets[1]):
                known.setdefault("context_tokens", budgets[0])
                known.setdefault("max_output_tokens", budgets[1])
                sources.append(OVERVIEW_URL)
        row = rows.get(model_id)
        if isinstance(row, dict) and row.get("id") == model_id:
            extra = {key: value for key, value in community_fields(row).items() if key not in known}
            combined = known | extra
            if (combined.get("context_tokens") and combined.get("max_output_tokens") and
                    combined["max_output_tokens"] >= combined["context_tokens"]):
                extra = {}
            if extra:
                known.update(extra)
                sources.append(source)
        caps = ModelCapabilitiesV1(**known) if known else None
        entries[model_id] = entry.model_copy(update={
            "metadata": caps, "metadata_source_ref": "; ".join(sources) or None,
            "model_kind": "chat" if budgets or (caps and source and source in sources) else entry.model_kind,
            "needs_review": not bool(caps and caps.context_tokens and caps.max_output_tokens),
        })
