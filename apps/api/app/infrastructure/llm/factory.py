"""Build configured LLM Generator from V2 settings + frozen V1 config."""

from __future__ import annotations

from app.core.config import Settings
from app.domain.generation.generator import Generator
from app.infrastructure.llm.generator import (
    FallbackGenerator,
    GLMConfig,
    GLMGenerator,
    OllamaConfig,
    OllamaGenerator,
)
from app.infrastructure.v1_config import env_or_v1, load_v1_section


def build_llm_generator(settings: Settings) -> Generator | None:
    """Return GLM-primary/Ollama-fallback generator when configured.

    V1 `config/llm.yaml` supplies provider/model/base-url defaults. Secrets are
    read from process env or V1 `.env`, never copied into this repo. In tests we
    return None so the deterministic ExtractiveGenerator remains the default.
    """

    if settings.app_env == "test":
        return None

    cfg = load_v1_section("llm.yaml", "llm")
    enable_fallback = bool(cfg.get("enable_fallback", True))
    primary = _build_glm(cfg)
    if primary is None:
        return None
    fallback = _build_ollama(cfg) if enable_fallback else None
    if primary and fallback:
        return FallbackGenerator(primary, fallback)
    return primary


def _build_glm(cfg: dict) -> Generator | None:
    api_key_env = str(cfg.get("glm_api_key_env") or "GLM_API_KEY")
    api_key = env_or_v1(api_key_env, str(cfg.get("glm_api_key") or ""))
    if not api_key:
        return None
    return GLMGenerator(
        GLMConfig(
            api_key=api_key,
            model=str(cfg.get("glm_model") or cfg.get("model") or "glm-4-flash"),
            base_url=str(cfg.get("glm_base_url") or "https://open.bigmodel.cn/api/paas/v4"),
            timeout_seconds=int(cfg.get("timeout") or 60),
            retry_times=int(cfg.get("retry_times") or 2),
            retry_delay_seconds=float(cfg.get("delay") or 1.0),
            temperature=float(cfg.get("temperature") or 0.05),
            max_tokens=int(cfg.get("num_predict") or 512),
            max_chars=int(cfg.get("max_chars") or 8000),
        )
    )


def _build_ollama(cfg: dict) -> Generator | None:
    if str(cfg.get("fallback_provider") or "ollama").lower() != "ollama":
        return None
    return OllamaGenerator(
        OllamaConfig(
            model=str(cfg.get("ollama_model") or "qwen:7b-chat"),
            base_url=str(cfg.get("ollama_base_url") or "http://127.0.0.1:11434"),
            timeout_seconds=int(cfg.get("timeout") or 60),
            retry_times=int(cfg.get("retry_times") or 2),
            retry_delay_seconds=float(cfg.get("delay") or 1.0),
            temperature=float(cfg.get("temperature") or 0.05),
            num_ctx=int(cfg.get("num_ctx") or 4096),
            num_predict=int(cfg.get("num_predict") or 512),
            max_chars=int(cfg.get("max_chars") or 8000),
        )
    )
