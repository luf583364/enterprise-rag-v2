"""Build configured LLM Generator from the unified V2 application config."""

from __future__ import annotations

from app.core.app_config import AppConfig, get_app_config
from app.core.config import Settings
from app.domain.agent_run.attachment_semantic_analysis_ports import (
    AttachmentSemanticCompletionPort,
)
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
from app.infrastructure.llm.workspace_intent import GeneratorWorkspaceIntentFallback


def build_llm_generator(
    settings: Settings, app_config: AppConfig | None = None
) -> Generator | None:
    """Return GLM-primary/Ollama-fallback generator when configured."""

    if settings.app_env == "test":
        return None

    cfg = (app_config or get_app_config()).llm
    provider_order = [str(item).lower() for item in cfg.get("provider_order", [])]
    primary = _build_glm(cfg.get("glm", {})) if "glm" in provider_order else None
    if primary is None:
        return None

    fallback = None
    if bool(cfg.get("enable_fallback", True)) and "ollama" in provider_order:
        fallback = _build_ollama(cfg.get("ollama", {}))
    if fallback:
        return FallbackGenerator(primary, fallback)
    return primary


def build_question_decomposer(
    settings: Settings, app_config: AppConfig | None = None
) -> QuestionDecomposer | None:
    """Return a GLM-backed multi-question decomposer when configured.

    Uses a (typically stronger) model than the answer generator — `decompose_model`
    under the glm config, default glm-4.5 — so compound-question splitting is
    reliable. Returns None in test env or when GLM is not configured, in which case
    chat_service keeps the single-question path.
    """

    if settings.app_env == "test":
        return None
    cfg = (app_config or get_app_config()).llm
    provider_order = [str(item).lower() for item in cfg.get("provider_order", [])]
    if "glm" not in provider_order:
        return None
    glm_cfg = dict(cfg.get("glm", {}))
    glm_cfg["model"] = str(glm_cfg.get("decompose_model") or "glm-4.5")
    generator = _build_glm(glm_cfg)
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
    if generator is None:
        return None
    return LlmQueryRewriter(generator)


def build_conversation_title_generator(
    settings: Settings, app_config: AppConfig | None = None
) -> Generator | None:
    """Build the existing small GLM model with a tight title-only budget."""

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
    return _build_glm(glm_cfg)


def build_attachment_semantic_completion(
    settings: Settings, app_config: AppConfig | None = None
) -> AttachmentSemanticCompletionPort | None:
    """Build the dedicated, no-truncation completion port for attachment Analysis.

    This is deliberately GLM-only: unlike grounded answer generation, a silent
    provider fallback could use a smaller context window and invalidate the
    no-truncation guarantee.  A missing dedicated provider is surfaced to the
    caller so the attachment primary chain can fail closed.
    """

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
        timeout_seconds=int(_configured_value(glm_cfg, "attachment_semantic_timeout_seconds", 45)),
        # Attachment semantic calls are deterministic, scope-closed JSON
        # requests. One bounded same-provider retry handles transient GLM
        # transport/provider failures without introducing a legacy or
        # cross-provider fallback.
        retry_times=int(_configured_value(glm_cfg, "attachment_semantic_retry_times", 1)),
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
    return GLMAttachmentSemanticCompletion(config, max_prompt_chars=max_prompt_chars)


def build_semantic_understander(
    settings: Settings, app_config: AppConfig | None = None
) -> SemanticUnderstander | None:
    """Build the dedicated, non-executable Query Routing understanding brain."""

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
    if generator is None:
        return None
    return LlmSemanticUnderstander(generator)


def build_knowledge_base_rerank_generator(
    settings: Settings, app_config: AppConfig | None = None
) -> Generator | None:
    """Build the dedicated JSON-only model used after authorized Profile recall."""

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
    return _build_glm(glm_cfg)


def build_knowledge_base_profile_generator(
    settings: Settings, app_config: AppConfig | None = None
) -> Generator | None:
    """Build the bounded JSON-only model for an unapproved profile suggestion."""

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
    return _build_glm(glm_cfg)


def build_workspace_intent_fallback(
    settings: Settings, app_config: AppConfig | None = None
) -> GeneratorWorkspaceIntentFallback | None:
    """Build the small JSON-only workspace classifier used after strong rules."""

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
            model=str(cfg.get("model") or "glm-4-flash"),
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
            model=str(cfg.get("model") or "qwen:7b-chat"),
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
