"""Build configured LLM Generator from the unified V2 application config."""

from __future__ import annotations

from typing import Literal

from app.core.app_config import AppConfig, get_app_config
from app.core.config import Settings
from app.domain.agent_run.attachment_semantic_analysis_ports import (
    AttachmentSemanticCompletionPort,
)
from app.domain.agent_run.knowledge_semantic_analysis_ports import KnowledgeSemanticCompletionPort
from app.domain.agent_run.understanding import SemanticUnderstander
from app.domain.context.decomposer import LlmQuestionDecomposer, QuestionDecomposer
from app.domain.context.rewriter import (
    LlmQueryRewriter,
    LlmSemanticUnderstander,
    QueryRewriter,
)
from app.domain.generation.generator import Generator
from app.infrastructure.llm.generator import (
    FallbackGenerator,
    GLMConfig,
    GLMGenerator,
    OllamaConfig,
    OllamaGenerator,
)
from app.infrastructure.llm.attachment_semantic_completion import (
    GLMAttachmentSemanticCompletion,
)
from app.infrastructure.llm.knowledge_semantic_completion import GLMKnowledgeSemanticCompletion
from app.infrastructure.llm.workspace_intent import GeneratorWorkspaceIntentFallback
from app.infrastructure.llm.model_runtime_scope import PurposeModelProxy
from app.domain.model_access.contracts import (
    EnvironmentAnswerModelV1,
    EnvironmentModelConfigurationV1,
)


def _answer_provider_configs(cfg: dict) -> tuple[tuple[str, dict], ...]:
    """The environment display and compatibility generator share provider selection."""
    order = [str(item).lower() for item in cfg.get("provider_order", [])]
    glm = cfg.get("glm", {})
    if "glm" not in order or not str(glm.get("api_key") or "").strip():
        return ()
    result = [("glm", glm)]
    if bool(cfg.get("enable_fallback", True)) and "ollama" in order:
        result.append(("ollama", cfg.get("ollama", {})))
    return tuple(result)


def environment_model_configuration(
    settings: Settings,
    app_config: AppConfig,
) -> EnvironmentModelConfigurationV1:
    """Public metadata only: no endpoint URLs, key values, tests or persistence."""
    if not settings.flags.model_environment_sync_v1:
        return EnvironmentModelConfigurationV1()
    return EnvironmentModelConfigurationV1(
        enabled=True,
        runtime_mode=(
            "test"
            if settings.app_env == "test"
            else "managed"
            if settings.flags.network_modes_v1
            else "compatibility"
        ),
        models=tuple(
            EnvironmentAnswerModelV1(
                provider_key=provider,
                model_id=str(
                    config.get("model")
                    or (GLMConfig.model if provider == "glm" else OllamaConfig.model)
                ),
                role="primary" if index == 0 else "fallback",
                credential_configured=provider == "glm",
            )
            for index, (provider, config) in enumerate(_answer_provider_configs(app_config.llm))
        ),
    )


def build_llm_generator(
    settings: Settings, app_config: AppConfig | None = None
) -> Generator | None:
    """Return GLM-primary/Ollama-fallback generator when configured."""

    if settings.flags.network_modes_v1:
        return PurposeModelProxy("answer")
    if settings.app_env == "test":
        return None

    cfg = (app_config or get_app_config()).llm
    providers = _answer_provider_configs(cfg)
    if not providers:
        return None
    primary = _build_glm(providers[0][1])

    fallback = None
    if len(providers) > 1:
        fallback = _build_ollama(providers[1][1])
    if fallback:
        return PurposeModelProxy("answer", FallbackGenerator(primary, fallback))
    return PurposeModelProxy("answer", primary)


def build_question_decomposer(
    settings: Settings, app_config: AppConfig | None = None
) -> QuestionDecomposer | None:
    """Return a GLM-backed multi-question decomposer when configured.

    Uses a (typically stronger) model than the answer generator — `decompose_model`
    under the glm config, default glm-4.5 — so compound-question splitting is
    reliable. Returns None in test env or when GLM is not configured, in which case
    chat_service keeps the single-question path.
    """

    if settings.flags.network_modes_v1:
        return LlmQuestionDecomposer(PurposeModelProxy("question_decompose"))
    if settings.app_env == "test":
        return None
    cfg = (app_config or get_app_config()).llm
    provider_order = [str(item).lower() for item in cfg.get("provider_order", [])]
    if "glm" not in provider_order:
        return None
    glm_cfg = dict(cfg.get("glm", {}))
    glm_cfg["model"] = str(glm_cfg.get("decompose_model") or "glm-4.5")
    generator = _build_glm(glm_cfg)
    if generator is not None:
        generator = PurposeModelProxy("question_decompose", generator)
    if generator is None:
        return None
    return LlmQuestionDecomposer(generator)


def build_query_rewriter(
    settings: Settings, app_config: AppConfig | None = None
) -> QueryRewriter | None:
    """Return a GLM-backed follow-up query rewriter when configured.

    Uses a *small/fast* model (`rewrite_model`, default glm-4-flash) with a short
    timeout and tight output budget — the rewrite is one short line, and it sits
    on the latency-critical chat path. Returns None in test env or when GLM is
    not configured, in which case the deterministic resolver rules stand alone.
    """

    if settings.flags.network_modes_v1:
        return LlmQueryRewriter(PurposeModelProxy("query_rewrite"))
    if settings.app_env == "test":
        return None
    cfg = (app_config or get_app_config()).llm
    provider_order = [str(item).lower() for item in cfg.get("provider_order", [])]
    if "glm" not in provider_order:
        return None
    glm_cfg = dict(cfg.get("glm", {}))
    glm_cfg["model"] = str(glm_cfg.get("rewrite_model") or "glm-4-flash")
    glm_cfg["max_tokens"] = int(glm_cfg.get("rewrite_max_tokens") or 256)
    glm_cfg["timeout_seconds"] = int(glm_cfg.get("rewrite_timeout_seconds") or 15)
    generator = _build_glm(glm_cfg)
    if generator is not None:
        generator = PurposeModelProxy("query_rewrite", generator)
    if generator is None:
        return None
    return LlmQueryRewriter(generator)


def build_conversation_title_generator(
    settings: Settings, app_config: AppConfig | None = None
) -> Generator | None:
    """Build the existing small GLM model with a tight title-only budget."""

    if settings.flags.network_modes_v1:
        return PurposeModelProxy("conversation_title")
    if settings.app_env == "test":
        return None
    cfg = (app_config or get_app_config()).llm
    provider_order = [str(item).lower() for item in cfg.get("provider_order", [])]
    if "glm" not in provider_order:
        return None
    glm_cfg = dict(cfg.get("glm", {}))
    glm_cfg["model"] = str(glm_cfg.get("rewrite_model") or "glm-4-flash")
    glm_cfg["timeout_seconds"] = 5
    glm_cfg["retry_times"] = 0
    glm_cfg["temperature"] = 0.0
    glm_cfg["max_tokens"] = 64
    glm_cfg["max_chars"] = 4_000
    glm_cfg["thinking_type"] = "disabled"
    glm_cfg["response_format"] = "json_object"
    generator = _build_glm(glm_cfg)
    return PurposeModelProxy("conversation_title", generator) if generator is not None else None


def build_attachment_semantic_completion(
    settings: Settings, app_config: AppConfig | None = None
) -> AttachmentSemanticCompletionPort | None:
    """Build the dedicated, no-truncation completion port for attachment Analysis.

    This is deliberately GLM-only: unlike grounded answer generation, a silent
    provider fallback could use a smaller context window and invalidate the
    no-truncation guarantee.  A missing dedicated provider is surfaced to the
    caller so the attachment primary chain can fail closed.
    """

    flags = getattr(settings, "flags", None)
    if flags is not None and getattr(flags, "network_modes_v1", False):
        return PurposeModelProxy("attachment_analysis")
    if settings.app_env == "test":
        return None
    cfg = (app_config or get_app_config()).llm
    provider_order = [str(item).lower() for item in cfg.get("provider_order", [])]
    if "glm" not in provider_order:
        return None

    glm_cfg = dict(cfg.get("glm", {}))
    api_key = str(glm_cfg.get("api_key") or "").strip()
    if not api_key:
        return None
    max_prompt_chars = int(
        _configured_value(glm_cfg, "attachment_semantic_max_prompt_chars", 65_536)
    )
    if max_prompt_chars < 1:
        raise ValueError("attachment semantic max prompt chars must be positive")
    config = GLMConfig(
        api_key=api_key,
        model=str(
            glm_cfg.get("attachment_semantic_model")
            or glm_cfg.get("understanding_model")
            or glm_cfg.get("model")
            or "glm-5.1"
        ),
        base_url=str(glm_cfg.get("base_url") or "https://open.bigmodel.cn/api/paas/v4"),
        timeout_seconds=int(_configured_value(glm_cfg, "attachment_semantic_timeout_seconds", 60)),
        # Preserve one complete provider window. Short internal retries caused
        # valid 30s+ attachment completions to be timed out repeatedly.
        retry_times=int(_configured_value(glm_cfg, "attachment_semantic_retry_times", 0)),
        retry_delay_seconds=float(
            _configured_value(glm_cfg, "attachment_semantic_retry_delay_seconds", 0.5)
        ),
        temperature=float(_configured_value(glm_cfg, "attachment_semantic_temperature", 0.0)),
        # The port supplies each actual output budget.  Keep a positive config
        # value for provider construction only.
        max_tokens=1,
        max_chars=max_prompt_chars,
        thinking_type=str(glm_cfg.get("attachment_semantic_thinking_type") or "disabled"),
        response_format="json_object",
    )
    return PurposeModelProxy(
        "attachment_analysis",
        GLMAttachmentSemanticCompletion(config, max_prompt_chars=max_prompt_chars),
    )


def build_knowledge_semantic_completion(
    settings: Settings,
    app_config: AppConfig | None = None,
) -> KnowledgeSemanticCompletionPort | None:
    """Use the configured GLM endpoint for bounded knowledge proposal/verification.

    Test mode never constructs a real provider. Provider absence is explicit;
    neither another model provider nor the legacy generator is tried.
    """
    if bool(getattr(getattr(settings, "flags", None), "network_modes_v1", False)):
        return PurposeModelProxy("knowledge_analysis")
    if settings.app_env == "test":
        return None
    cfg = (app_config or get_app_config()).llm
    if "glm" not in [str(item).lower() for item in cfg.get("provider_order", [])]:
        return None
    glm_cfg = dict(cfg.get("glm", {}))
    api_key = str(glm_cfg.get("api_key") or "").strip()
    model = (
        glm_cfg.get("knowledge_semantic_model")
        or glm_cfg.get("understanding_model")
        or glm_cfg.get("model")
    )
    if not api_key or not model:
        return None
    max_prompt_chars = int(
        _configured_value(glm_cfg, "knowledge_semantic_max_prompt_chars", 65_536)
    )
    config = GLMConfig(
        api_key=api_key,
        model=str(model),
        base_url=str(glm_cfg.get("base_url") or "https://open.bigmodel.cn/api/paas/v4"),
        timeout_seconds=int(_configured_value(glm_cfg, "knowledge_semantic_timeout_seconds", 60)),
        retry_times=0,
        temperature=0.0,
        max_tokens=1,
        max_chars=max_prompt_chars,
        thinking_type="disabled",
        response_format="json_object",
    )
    return PurposeModelProxy(
        "knowledge_analysis",
        GLMKnowledgeSemanticCompletion(config, max_prompt_chars=max_prompt_chars),
    )


def build_semantic_understander(
    settings: Settings,
    app_config: AppConfig | None = None,
    *,
    contract_version: Literal["v1", "v2"] = "v1",
) -> SemanticUnderstander | None:
    """Build the dedicated, non-executable Query Routing understanding brain."""

    if settings.flags.network_modes_v1:
        return LlmSemanticUnderstander(
            PurposeModelProxy("query_understanding"),
            contract_version=contract_version,
            record_range_lookup_v1=settings.flags.record_range_lookup_v1,
            lf_detail_enabled=settings.flags.lf_order_shipment_detail_v1,
            order_calculation_enabled=settings.flags.attachment_order_calculation_v1,
            analysis_clarification_enabled=settings.flags.supervisor_analysis_clarification_v1,
            max_output_tokens=8192,  # Allow a full multi-goal DTO without reserving the entire model window.
        )
    if settings.app_env == "test":
        return None
    cfg = (app_config or get_app_config()).llm
    provider_order = [str(item).lower() for item in cfg.get("provider_order", [])]
    if "glm" not in provider_order:
        return None

    glm_cfg = dict(cfg.get("glm", {}))
    glm_cfg["model"] = str(glm_cfg.get("understanding_model") or "glm-5.1")
    glm_cfg["timeout_seconds"] = _configured_value(glm_cfg, "understanding_timeout_seconds", 45)
    glm_cfg["retry_times"] = _configured_value(glm_cfg, "understanding_retry_times", 0)
    glm_cfg["retry_delay_seconds"] = _configured_value(
        glm_cfg, "understanding_retry_delay_seconds", 0.5
    )
    glm_cfg["temperature"] = _configured_value(glm_cfg, "understanding_temperature", 0.0)
    glm_cfg["max_tokens"] = _configured_value(glm_cfg, "understanding_max_tokens", 1024)
    glm_cfg["max_chars"] = _configured_value(glm_cfg, "understanding_max_chars", 16_000)
    glm_cfg["thinking_type"] = str(glm_cfg.get("understanding_thinking_type") or "disabled")
    glm_cfg["response_format"] = "json_object"
    generator = _build_glm(glm_cfg)
    if generator is not None:
        generator = PurposeModelProxy("query_understanding", generator)
    if generator is None:
        return None
    return LlmSemanticUnderstander(
        generator,
        contract_version=contract_version,
        record_range_lookup_v1=settings.flags.record_range_lookup_v1,
        lf_detail_enabled=settings.flags.lf_order_shipment_detail_v1,
        order_calculation_enabled=settings.flags.attachment_order_calculation_v1,
        analysis_clarification_enabled=settings.flags.supervisor_analysis_clarification_v1,
    )


def build_knowledge_base_rerank_generator(
    settings: Settings, app_config: AppConfig | None = None
) -> Generator | None:
    """Build the dedicated JSON-only model used after authorized Profile recall."""

    if settings.flags.network_modes_v1:
        return PurposeModelProxy("knowledge_base_rerank")
    if settings.app_env == "test":
        return None
    cfg = (app_config or get_app_config()).llm
    provider_order = [str(item).lower() for item in cfg.get("provider_order", [])]
    if "glm" not in provider_order:
        return None
    glm_cfg = dict(cfg.get("glm", {}))
    glm_cfg["model"] = str(
        glm_cfg.get("knowledge_base_rerank_model") or glm_cfg.get("rewrite_model") or "glm-4-flash"
    )
    glm_cfg["timeout_seconds"] = _configured_value(
        glm_cfg, "knowledge_base_rerank_timeout_seconds", 15
    )
    glm_cfg["retry_times"] = _configured_value(glm_cfg, "knowledge_base_rerank_retry_times", 0)
    glm_cfg["temperature"] = _configured_value(glm_cfg, "knowledge_base_rerank_temperature", 0.0)
    glm_cfg["max_tokens"] = _configured_value(glm_cfg, "knowledge_base_rerank_max_tokens", 512)
    glm_cfg["max_chars"] = _configured_value(glm_cfg, "knowledge_base_rerank_max_chars", 16_000)
    glm_cfg["thinking_type"] = "disabled"
    glm_cfg["response_format"] = "json_object"
    generator = _build_glm(glm_cfg)
    return PurposeModelProxy("knowledge_base_rerank", generator) if generator is not None else None


def build_knowledge_base_profile_generator(
    settings: Settings, app_config: AppConfig | None = None
) -> Generator | None:
    """Build the bounded JSON-only model for an unapproved profile suggestion."""

    if settings.flags.network_modes_v1:
        return PurposeModelProxy("knowledge_base_profile")
    if settings.app_env == "test":
        return None
    cfg = (app_config or get_app_config()).llm
    provider_order = [str(item).lower() for item in cfg.get("provider_order", [])]
    if "glm" not in provider_order:
        return None
    glm_cfg = dict(cfg.get("glm", {}))
    glm_cfg["model"] = str(
        glm_cfg.get("knowledge_base_profile_model")
        or glm_cfg.get("understanding_model")
        or glm_cfg.get("rewrite_model")
        or "glm-4-flash"
    )
    glm_cfg["timeout_seconds"] = _configured_value(
        glm_cfg, "knowledge_base_profile_timeout_seconds", 30
    )
    glm_cfg["retry_times"] = _configured_value(glm_cfg, "knowledge_base_profile_retry_times", 0)
    glm_cfg["temperature"] = _configured_value(glm_cfg, "knowledge_base_profile_temperature", 0.0)
    glm_cfg["max_tokens"] = _configured_value(glm_cfg, "knowledge_base_profile_max_tokens", 1_200)
    glm_cfg["max_chars"] = _configured_value(glm_cfg, "knowledge_base_profile_max_chars", 24_000)
    glm_cfg["thinking_type"] = "disabled"
    glm_cfg["response_format"] = "json_object"
    generator = _build_glm(glm_cfg)
    return PurposeModelProxy("knowledge_base_profile", generator) if generator is not None else None


def build_workspace_intent_fallback(
    settings: Settings, app_config: AppConfig | None = None
) -> GeneratorWorkspaceIntentFallback | None:
    """Build the small JSON-only workspace classifier used after strong rules."""

    if settings.flags.network_modes_v1:
        return GeneratorWorkspaceIntentFallback(PurposeModelProxy("workspace_intent"))
    if settings.app_env == "test":
        return None
    app_cfg = app_config or get_app_config()
    route_cfg = app_cfg.workspace_routing
    if not bool(route_cfg.get("enabled", True)) or not bool(
        route_cfg.get("llm_fallback_enabled", True)
    ):
        return None
    llm_cfg = app_cfg.llm
    provider_order = [str(item).lower() for item in llm_cfg.get("provider_order", [])]
    if "glm" not in provider_order:
        return None
    glm_cfg = dict(llm_cfg.get("glm", {}))
    glm_cfg["model"] = str(
        route_cfg.get("llm_model") or glm_cfg.get("rewrite_model") or "glm-4-flash"
    )
    glm_cfg["max_tokens"] = int(route_cfg.get("llm_max_tokens") or 192)
    glm_cfg["timeout_seconds"] = int(route_cfg.get("llm_timeout_seconds") or 3)
    generator = _build_glm(glm_cfg)
    if generator is not None:
        generator = PurposeModelProxy("workspace_intent", generator)
    if generator is None:
        return None
    return GeneratorWorkspaceIntentFallback(
        generator,
        max_tokens=int(route_cfg.get("llm_max_tokens") or 192),
    )


def _build_glm(cfg: dict) -> Generator | None:
    api_key = str(cfg.get("api_key") or "").strip()
    if not api_key:
        return None
    return GLMGenerator(
        GLMConfig(
            api_key=api_key,
            model=str(cfg.get("model") or GLMConfig.model),
            base_url=str(cfg.get("base_url") or "https://open.bigmodel.cn/api/paas/v4"),
            timeout_seconds=int(cfg.get("timeout_seconds") or 60),
            retry_times=int(_configured_value(cfg, "retry_times", 2)),
            retry_delay_seconds=float(_configured_value(cfg, "retry_delay_seconds", 1.0)),
            temperature=float(_configured_value(cfg, "temperature", 0.05)),
            max_tokens=int(cfg.get("max_tokens") or cfg.get("num_predict") or 512),
            max_chars=int(cfg.get("max_chars") or 8000),
            thinking_type=str(cfg.get("thinking_type") or ""),
            response_format=str(cfg.get("response_format") or ""),
        )
    )


def _configured_value(cfg: dict, key: str, default: object) -> object:
    value = cfg.get(key)
    return default if value is None else value


def _build_ollama(cfg: dict) -> Generator | None:
    return OllamaGenerator(
        OllamaConfig(
            model=str(cfg.get("model") or OllamaConfig.model),
            base_url=str(cfg.get("base_url") or "http://127.0.0.1:11434"),
            timeout_seconds=int(cfg.get("timeout_seconds") or 60),
            retry_times=int(cfg.get("retry_times") or 2),
            retry_delay_seconds=float(cfg.get("retry_delay_seconds") or 1.0),
            temperature=float(cfg.get("temperature") or 0.05),
            num_ctx=int(cfg.get("num_ctx") or 4096),
            num_predict=int(cfg.get("num_predict") or 512),
            max_chars=int(cfg.get("max_chars") or 8000),
        )
    )
