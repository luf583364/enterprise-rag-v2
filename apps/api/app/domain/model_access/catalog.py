"""Small maintained catalogue; entries are candidates, never account entitlements."""

from typing import Final

from app.domain.model_access.contracts import ProviderDescriptorV1


PROVIDERS: Final = (
    ProviderDescriptorV1(
        provider_key="glm",
        display_name="智谱 AI",
        adapter_ids=("glm",),
        catalog_discovery="unsupported",
    ),
    ProviderDescriptorV1(
        provider_key="ollama",
        display_name="Ollama",
        adapter_ids=("ollama",),
        catalog_discovery="public",
    ),
    ProviderDescriptorV1(
        provider_key="openai",
        display_name="OpenAI",
        adapter_ids=("openai_compatible",),
        catalog_discovery="authenticated",
    ),
    # Compatibility entries reuse the existing adapter; they grant no destination access.
    *(
        ProviderDescriptorV1(
            provider_key=key,
            display_name=name,
            adapter_ids=("openai_compatible",),
            catalog_discovery="unsupported",
        )
        for key, name in (
            ("deepseek", "DeepSeek"),
            ("qwen", "通义千问 · 百炼"),
            ("doubao", "豆包 · 火山方舟"),
            ("moonshot", "Kimi · Moonshot"),
            ("minimax", "MiniMax"),
            ("siliconflow", "硅基流动"),
            ("gemini", "Google Gemini"),
            ("openrouter", "OpenRouter"),
        )
    ),
    ProviderDescriptorV1(
        provider_key="custom",
        display_name="自定义兼容服务",
        adapter_ids=("openai_compatible", "jina_rerank"),
        catalog_discovery="unsupported",
    ),
    ProviderDescriptorV1(
        provider_key="jina",
        display_name="Jina AI",
        adapter_ids=("jina_rerank",),
        catalog_discovery="unsupported",
    ),
    ProviderDescriptorV1(
        provider_key="bing",
        display_name="Bing 网页搜索",
        adapter_ids=("bing_browser",),
        catalog_discovery="unsupported",
    ),
    ProviderDescriptorV1(
        provider_key="so",
        display_name="360 网页搜索",
        adapter_ids=("so_browser",),
        catalog_discovery="unsupported",
    ),
)

# Kept only so old synthetic drafts/tests can still be validated while the
# browser-based free search path is being completed. Prototype providers are
# deliberately not returned by the public /providers endpoint.
_PROTOTYPE_PROVIDERS: Final = (
    ProviderDescriptorV1(
        provider_key="brave",
        display_name="Brave Search（旧测试项）",
        adapter_ids=("brave_search",),
        catalog_discovery="unsupported",
    ),
)

# Sources checked 2026-09-14. No context/output/capability numbers are inferred.
BUILTIN_MODELS: Final = {
    "glm": ("glm-4.5",),  # https://docs.bigmodel.cn/cn/guide/models/text/glm-4.5
    "ollama": ("qwen3:8b",),  # https://ollama.com/library/qwen3:8b
    "openai": ("gpt-4.1",),  # https://developers.openai.com/api/docs/models/gpt-4.1
}
CATALOG_VERSION = "model-catalog.2026-10-16.v1"
STRUCTURED_PURPOSES: Final = frozenset(
    {
        "query_understanding",
        "conversation_title",
        "workspace_intent",
        "attachment_analysis",
        "knowledge_analysis",
        "knowledge_base_rerank",
        "knowledge_base_profile",
    }
)
PURPOSE_KINDS: Final = {"document_rerank": "rerank", "embedding": "embedding", "ocr": "ocr"}


def provider_for(key: str) -> ProviderDescriptorV1:
    for provider in (*PROVIDERS, *_PROTOTYPE_PROVIDERS):
        if provider.provider_key == key:
            return provider
    raise ValueError("MODEL_CONFIG_INVALID")


def builtin_catalog(provider_key: str) -> dict:
    provider_for(provider_key)
    return {
        "catalog_version": CATALOG_VERSION,
        "entries": [
            {
                "provider_key": provider_key,
                "model_id": model_id,
                "display_name": model_id,
                "source": "builtin",
                "metadata": None,
                "account_listed": False,
                "last_seen_at": None,
                "needs_review": True,
            }
            for model_id in BUILTIN_MODELS.get(provider_key, ())
        ],
        "updated_at": None,
        "refresh_state": "never",
        "last_success_at": None,
        "error_code": None,
    }
