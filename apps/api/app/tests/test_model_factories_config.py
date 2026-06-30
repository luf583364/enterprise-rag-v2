from app.core.app_config import AppConfig
from app.core.config import Settings
from app.infrastructure.embedding.factory import build_embedding_provider
from app.infrastructure.embedding.providers import (
    FallbackEmbeddingProvider,
    SentenceTransformerEmbeddingProvider,
    ZhipuEmbeddingProvider,
)
from app.infrastructure.llm.factory import build_llm_generator
from app.infrastructure.llm.generator import FallbackGenerator, GLMGenerator, OllamaGenerator


def test_embedding_factory_uses_unified_config_cloud_primary_local_fallback():
    config = AppConfig(
        embedding={
            "provider_order": ["zhipu", "sentence_transformer"],
            "zhipu": {
                "api_key": "cloud-key",
                "model": "embedding-3",
                "base_url": "https://example.test/embeddings",
            },
            "sentence_transformer": {
                "model_name": "local-model",
                "device": "cpu",
                "local_files_only": True,
            },
        }
    )

    provider = build_embedding_provider(Settings(app_env="dev"), config)

    assert isinstance(provider, FallbackEmbeddingProvider)
    assert isinstance(provider._primary, ZhipuEmbeddingProvider)
    assert isinstance(provider._fallback, SentenceTransformerEmbeddingProvider)
    assert provider._primary._config.api_key == "cloud-key"
    assert provider._fallback._config.model_name == "local-model"


def test_embedding_factory_can_use_local_fallback_when_cloud_key_missing():
    config = AppConfig(
        embedding={
            "provider_order": ["zhipu", "sentence_transformer"],
            "zhipu": {"api_key": ""},
            "sentence_transformer": {"model_name": "local-model"},
        }
    )

    provider = build_embedding_provider(Settings(app_env="dev"), config)

    assert isinstance(provider, SentenceTransformerEmbeddingProvider)
    assert provider._config.model_name == "local-model"


def test_llm_factory_uses_unified_config_glm_primary_ollama_fallback():
    config = AppConfig(
        llm={
            "provider_order": ["glm", "ollama"],
            "enable_fallback": True,
            "glm": {
                "api_key": "glm-key",
                "model": "glm-4-flash",
                "base_url": "https://example.test/api/paas/v4",
            },
            "ollama": {"model": "qwen:7b-chat", "base_url": "http://127.0.0.1:11434"},
        }
    )

    generator = build_llm_generator(Settings(app_env="dev"), config)

    assert isinstance(generator, FallbackGenerator)
    assert isinstance(generator._primary, GLMGenerator)
    assert isinstance(generator._fallback, OllamaGenerator)
    assert generator._primary._config.api_key == "glm-key"
    assert generator._fallback._config.model == "qwen:7b-chat"


def test_llm_factory_stays_disabled_without_cloud_key():
    config = AppConfig(
        llm={
            "provider_order": ["glm", "ollama"],
            "enable_fallback": True,
            "glm": {"api_key": ""},
            "ollama": {"model": "qwen:7b-chat"},
        }
    )

    assert build_llm_generator(Settings(app_env="dev"), config) is None
