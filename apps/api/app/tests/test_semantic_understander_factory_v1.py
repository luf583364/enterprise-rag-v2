from app.core.app_config import AppConfig
from app.core.config import Settings
from app.domain.context.rewriter import LlmSemanticUnderstander
from app.infrastructure.llm.factory import build_semantic_understander
from app.infrastructure.llm.generator import GLMGenerator


def test_query_understanding_uses_a_dedicated_glm_51_instance():
    understander = build_semantic_understander(
        Settings(app_env="dev", _env_file=None),
        _app_config(
            model="glm-answer-model",
            temperature=0.35,
            thinking_type="enabled",
        ),
    )

    assert isinstance(understander, LlmSemanticUnderstander)
    generator = understander._generator.legacy
    assert isinstance(generator, GLMGenerator)
    assert generator._config.model == "glm-5.1"
    assert generator._config.timeout_seconds == 45
    assert generator._config.retry_times == 0
    assert generator._config.retry_delay_seconds == 0.5
    assert generator._config.temperature == 0.0
    assert generator._config.max_tokens == 1024
    assert generator._config.max_chars == 16_000
    assert generator._config.thinking_type == "disabled"
    assert generator._config.response_format == "json_object"


def test_query_understanding_accepts_independent_budget_overrides():
    understander = build_semantic_understander(
        Settings(app_env="dev", _env_file=None),
        _app_config(
            understanding_model="glm-5.1-custom",
            understanding_timeout_seconds=19,
            understanding_retry_times=0,
            understanding_retry_delay_seconds=0.0,
            understanding_temperature=0.1,
            understanding_max_tokens=1024,
            understanding_max_chars=9000,
            understanding_thinking_type="disabled",
        ),
    )

    assert isinstance(understander, LlmSemanticUnderstander)
    config = understander._generator.legacy._config
    assert config.model == "glm-5.1-custom"
    assert config.timeout_seconds == 19
    assert config.retry_times == 0
    assert config.retry_delay_seconds == 0.0
    assert config.temperature == 0.1
    assert config.max_tokens == 1024
    assert config.max_chars == 9000


def test_query_understanding_is_not_built_in_test_environment():
    assert (
        build_semantic_understander(
            Settings(app_env="test", _env_file=None),
            _app_config(),
        )
        is None
    )


def test_query_understanding_fails_closed_without_glm_or_api_key():
    settings = Settings(app_env="dev", _env_file=None)

    assert build_semantic_understander(settings, _app_config(provider_order=["ollama"])) is None
    assert build_semantic_understander(settings, _app_config(api_key="")) is None


def _app_config(*, provider_order: list[str] | None = None, **glm_overrides) -> AppConfig:
    glm = {
        "api_key": "test-key",
        "base_url": "https://example.invalid/api/paas/v4",
    }
    glm.update(glm_overrides)
    return AppConfig(
        llm={
            "provider_order": provider_order or ["glm", "ollama"],
            "glm": glm,
        }
    )
