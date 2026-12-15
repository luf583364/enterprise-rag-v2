"""Small maintained catalogue; entries are candidates, never account entitlements."""

from typing import Final

from app.domain.model_access.contracts import ProviderDescriptorV1


PROVIDERS: Final = (
    ProviderDescriptorV1(
        provider_key="glm",
        display_name="智谱 AI",
        adapter_ids=("glm",),
        catalog_discovery="authenticated",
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
            # https://api-docs.deepseek.com/api/list-models/
            # https://platform.kimi.com/docs/api/list-models
            catalog_discovery="authenticated"
            if key in {"deepseek", "moonshot", "gemini", "siliconflow", "openrouter", "doubao"}
            else "unsupported",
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
        catalog_discovery="authenticated",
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
    # Official text-model candidates; not account entitlements.
    # https://docs.bigmodel.cn/cn/guide/start/model-overview
    "glm": (
        "glm-5.4",
        "glm-5.3",
        "glm-5.3-flash",
        "glm-5.3-flashx",
        "glm-5.3-flashx-legal",
        "glm-5.2",
        "glm-5.1",
        "glm-5",
        "glm-5-turbo",
        "glm-4.7",
        "glm-4.7-flashx",
        "glm-4.7-flash",
        "glm-4.6",
        "glm-4.5",
        "glm-4.5-air",
        "glm-4.5-airx",
        "glm-4.5-flash",
        "glm-4-long",
        "glm-4-flashx-250414",
        "glm-4-flash-250414",
    ),
    "ollama": ("qwen3:8b",),  # https://ollama.com/library/qwen3:8b
    "openai": ("gpt-4.1",),  # https://developers.openai.com/api/docs/models/gpt-4.1
    "deepseek": ("deepseek-flash", "deepseek-v4-pro"),
    "moonshot": ("kimi-k2.6",),
}
CATALOG_VERSION = "model-catalog.2026-12-15.v1"
# Conservative decimal K/M budgets from the official overview above. Other
# capabilities stay unknown; a catalogue entry never proves a successful call.
GLM_TEXT_BUDGETS: Final = {
    **dict.fromkeys(("glm-5.3", "glm-5.2"), (1_000_000, 128_000)),
    **dict.fromkeys(
        (
            "glm-5.1",
            "glm-5",
            "glm-5-turbo",
            "glm-4.7",
            "glm-4.7-flashx",
            "glm-4.7-flash",
            "glm-4.6",
        ),
        (200_000, 128_000),
    ),
    **dict.fromkeys(("glm-4.5-air", "glm-4.5-airx", "glm-4.5-flash"), (128_000, 96_000)),
    "glm-4-long": (1_000_000, 4_000),
    "glm-4-flashx-250414": (128_000, 16_000),
    "glm-4-flash-250414": (128_000, 16_000),
}
# https://api-docs.deepseek.com/quick_start/pricing/ and /api/create-chat-completion/, checked 2026-10-25.
# shortcut: documented fallbacks need review when aliases change; live declared values take precedence.
DEEPSEEK_DEFAULTS: Final = {
    model_id: {
        "context_tokens": 1048576,
        "max_output_tokens": 393216,
        "streaming": True,
        "structured_output": True,
        "tool_calls": True,
        "vision": model_id == "deepseek-flash",
    }
    for model_id in ("deepseek-flash", "deepseek-v4-pro")
}


def documented_model_defaults(provider_key: str, model_id: str) -> dict:
    if provider_key == "glm" and model_id == "glm-5.4":
        return {
            "metadata": {
                "context_tokens": 1_000_000,
                "max_output_tokens": 128_000,
                "vision": True,
                "streaming": True,
                "structured_output": True,
                "tool_calls": True,
            },
            "model_kind": "chat",
            "metadata_source_ref": "https://docs.bigmodel.cn/cn/guide/models/glm-5.4 (checked 2026-12-09)",
        }
    if provider_key == "moonshot" and model_id == "kimi-k2.6":
        # The documented 32768 default is not a verified maximum output capacity.
        return {
            "metadata": {
                "context_tokens": 262144,
                "streaming": True,
                "vision": True,
                "structured_output": True,
                "tool_calls": True,
            },
            "model_kind": "chat",
            "metadata_source_ref": "https://platform.kimi.com/docs/guide/kimi-k2-6-quickstart ; https://platform.kimi.com/docs/pricing/chat (checked 2026-10-26)",
        }
    if provider_key == "deepseek" and model_id in DEEPSEEK_DEFAULTS:
        return {
            "metadata": dict(DEEPSEEK_DEFAULTS[model_id]),
            "model_kind": "chat",
            "metadata_source_ref": "https://api-docs.deepseek.com/quick_start/pricing/ (checked 2026-10-25)",
        }
    if provider_key == "glm" and model_id in GLM_TEXT_BUDGETS:
        context, output = GLM_TEXT_BUDGETS[model_id]
        return {
            "metadata": {"context_tokens": context, "max_output_tokens": output},
            "model_kind": "chat",
            "metadata_source_ref": "https://docs.bigmodel.cn/cn/guide/start/model-overview (checked 2026-10-22)",
        }
    return {}


STRUCTURED_PURPOSES: Final = frozenset(
    {
        "analysis_planning",
        "query_understanding",
        "conversation_title",
        "workspace_intent",
        "attachment_analysis",
        "knowledge_analysis",
        "knowledge_base_rerank",
        "knowledge_base_profile",
        "document_topics",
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
                **documented_model_defaults(provider_key, model_id),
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


def supports_catalog(provider: ProviderDescriptorV1, adapter_id: str) -> bool:
    return provider.catalog_discovery != "unsupported" and adapter_id in {
        "openai_compatible",
        "glm",
        "ollama",
    }
