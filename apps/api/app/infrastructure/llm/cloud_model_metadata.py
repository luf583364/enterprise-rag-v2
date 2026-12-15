"""Anonymous model documentation for exact cloud provider and endpoint identities."""

import re
import time
from collections.abc import Callable

from app.domain.model_access.contracts import CatalogEntryV1, ModelCapabilitiesV1
from app.domain.network_policy.targets import DestinationDenied, DestinationPolicy
from app.infrastructure.governed_http import GovernedHttpClient, ProviderRequestFailed
from app.infrastructure.llm.glm_catalog_documentation import (
    OVERVIEW_DESTINATION,
    OVERVIEW_URL,
    parse_chat_limits,
)

DEEPSEEK_URL = "https://api-docs.deepseek.com/zh-cn/quick_start/pricing.md"
DEEPSEEK_DESTINATION = DestinationPolicy(
    destination_id="deepseek-public-model-versions",
    destination_revision=1,
    display_name="DeepSeek 官方模型版本",
    network_mode="connected",
    base_url=DEEPSEEK_URL,
)


def deepseek_versions(document: bytes) -> dict[str, str]:
    """Join IDs and versions by table column, ignoring repeated labels and footnotes."""
    header = []
    for line in document.decode("utf-8").splitlines():
        if not line.strip().startswith("|"):
            header = []
            continue
        cells = [cell.strip().strip("`") for cell in line.strip().strip("|").split("|")]
        if cells[0] == "模型":
            header = [re.sub(r"\(\d+\)$", "", cell).strip("`") for cell in cells]
        elif cells[0] == "模型版本" and len(header) == len(cells):
            versions = {}
            for model_id, version in zip(header, cells):
                if not re.fullmatch(r"deepseek-[a-z0-9.-]{1,100}", model_id):
                    continue
                if (
                    not re.fullmatch(r"DeepSeek-[A-Za-z0-9.-]{1,100}", version)
                    or model_id in versions
                ):
                    return {}
                versions[model_id] = version
            return versions
    return {}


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
    if (
        not isinstance(limit, dict)
        or not isinstance(modalities, dict)
        or modalities.get("output") != ["text"]
    ):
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
    policy = DestinationPolicy(
        destination_id="public-model-metadata",
        destination_revision=1,
        display_name="Models.dev 公开模型参数",
        network_mode="connected",
        base_url=url,
    )
    data = client.request_json(
        policy, url, method="GET", authorize=authorize, timeout=timeout, max_bytes=1_048_576
    )
    if (
        data.get("id") != shard
        or not isinstance(data.get("models"), dict)
        or len(data["models"]) > 1000
    ):
        raise ProviderRequestFailed()
    return url, data["models"]


def enrich_cloud_catalog(
    entries: dict[str, CatalogEntryV1],
    connection: dict,
    client: GovernedHttpClient,
    authorize: Callable[[], None],
    deadline: float,
) -> None:
    shard = PROVIDER_SHARDS.get((connection["provider_key"], connection["base_url"].rstrip("/")))
    if not shard:
        return
    limits = {}
    versions = {}
    if shard in ("zhipuai", "deepseek"):
        target = DEEPSEEK_DESTINATION if shard == "deepseek" else OVERVIEW_DESTINATION
        remaining = deadline - time.monotonic()
        if remaining > 0:
            try:
                document = client.request_bytes(
                    target,
                    target.base_url,
                    method="GET",
                    authorize=authorize,
                    headers={"Accept": "text/markdown"},
                    timeout=remaining / 2,
                    max_bytes=262_144,
                )
                if shard == "deepseek":
                    versions = deepseek_versions(document)
                else:
                    limits = parse_chat_limits(document)
            except (ProviderRequestFailed, DestinationDenied, UnicodeDecodeError):
                authorize()
    # Public documentation can suggest a model, never confirm access to it.
    existing_ids = {key.lower() for key in entries} if shard == "zhipuai" else set(entries)
    for model_id in versions or limits:
        if model_id not in existing_ids and len(entries) < 1000:
            entries[model_id] = CatalogEntryV1(
                provider_key=connection["provider_key"],
                model_id=model_id,
                display_name=model_id,
                source="official",
                account_listed=False,
                needs_review=True,
            )
    rows = {}
    source = ""
    remaining = deadline - time.monotonic()
    if remaining > 0 and any(
        not e.metadata
        or None
        in (
            e.metadata.context_tokens,
            e.metadata.max_output_tokens,
            e.metadata.structured_output,
            e.metadata.vision,
            e.metadata.tool_calls,
        )
        for e in entries.values()
        if e.account_listed
    ):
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
        if entry.account_listed and isinstance(row, dict) and row.get("id") == model_id:
            extra = {key: value for key, value in community_fields(row).items() if key not in known}
            combined = known | extra
            if (
                combined.get("context_tokens")
                and combined.get("max_output_tokens")
                and combined["max_output_tokens"] >= combined["context_tokens"]
            ):
                extra = {}
            if extra:
                known.update(extra)
                sources.append(source)
        caps = ModelCapabilitiesV1(**known) if known else None
        version = versions.get(model_id) if not entry.model_version else None
        entries[model_id] = entry.model_copy(
            update={
                "model_version": entry.model_version or version,
                "version_source": "deepseek_official" if version else entry.version_source,
                "documentation_unavailable": shard in ("zhipuai", "deepseek")
                and not (limits or versions),
                "metadata": caps,
                "metadata_source_ref": "; ".join(sources) or None,
                "model_kind": "chat"
                if budgets or (caps and source and source in sources)
                else entry.model_kind,
                "needs_review": not entry.account_listed
                or not (caps and caps.context_tokens and caps.max_output_tokens),
            }
        )
