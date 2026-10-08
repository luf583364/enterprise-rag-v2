from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.core.app_config import AppConfig
from app.domain.agent_run.knowledge_semantic_analysis_ports import (
    KnowledgeSemanticCompletionRequest,
)
from app.infrastructure.llm.factory import build_knowledge_semantic_completion
from app.infrastructure.llm.generator import GLMConfig, LLMGenerationError
from app.infrastructure.llm.knowledge_semantic_completion import GLMKnowledgeSemanticCompletion
from app.infrastructure.llm.model_runtime_scope import PurposeModelProxy
from app.tests.test_attachment_semantic_completion_adapter import _CapturingGenerator


def test_knowledge_completion_preserves_prompt_and_budget_without_retries():
    _CapturingGenerator.configs = []
    _CapturingGenerator.calls = []
    completion = GLMKnowledgeSemanticCompletion(
        GLMConfig(
            api_key="synthetic-test-key", model="configured-model", max_chars=5, retry_times=2
        ),
        max_prompt_chars=500,
    )
    request = KnowledgeSemanticCompletionRequest(
        operation="knowledge_answer",
        prompt="Evidence beginning " + "middle " * 20 + " end",
        max_output_tokens=250,
        timeout_ms=1750,
    )
    with patch(
        "app.infrastructure.llm.attachment_semantic_completion.GLMGenerator", _CapturingGenerator
    ):
        completion.complete(request)
    assert _CapturingGenerator.calls[0][0] == request.prompt
    assert _CapturingGenerator.calls[0][1].query == "knowledge-semantic:knowledge_answer"
    assert _CapturingGenerator.configs[0].max_chars == 500
    assert _CapturingGenerator.configs[0].max_tokens == 250
    assert _CapturingGenerator.configs[0].retry_times == 0
    assert _CapturingGenerator.configs[0].timeout_seconds == 1.75


def test_knowledge_completion_rejects_oversize_before_creating_provider():
    completion = GLMKnowledgeSemanticCompletion(GLMConfig(api_key="synthetic"), max_prompt_chars=4)
    with patch("app.infrastructure.llm.attachment_semantic_completion.GLMGenerator") as provider:
        with pytest.raises(LLMGenerationError, match="no-truncation"):
            completion.complete(
                KnowledgeSemanticCompletionRequest(
                    operation="knowledge_verify",
                    prompt="12345",
                    max_output_tokens=20,
                    timeout_ms=1000,
                )
            )
    provider.assert_not_called()


@pytest.mark.parametrize(
    "glm,expected",
    [
        ({"model": "configured-default"}, "configured-default"),
        (
            {"model": "configured-default", "understanding_model": "configured-understanding"},
            "configured-understanding",
        ),
        (
            {
                "model": "configured-default",
                "understanding_model": "configured-understanding",
                "knowledge_semantic_model": "configured-knowledge",
            },
            "configured-knowledge",
        ),
    ],
)
def test_factory_uses_existing_glm_configuration_without_attachment_settings(glm, expected):
    completion = build_knowledge_semantic_completion(
        SimpleNamespace(app_env="local"),
        AppConfig.model_validate(
            {
                "llm": {
                    "provider_order": ["glm", "ollama"],
                    "glm": {
                        "api_key": "synthetic-key",
                        "attachment_semantic_model": "wrong-attachment-model",
                        "knowledge_semantic_max_prompt_chars": 32000,
                        "knowledge_semantic_timeout_seconds": 45,
                        **glm,
                    },
                }
            }
        ),
    )
    assert isinstance(completion, PurposeModelProxy)
    assert completion.purpose == "knowledge_analysis"
    assert isinstance(completion.legacy, GLMKnowledgeSemanticCompletion)
    assert completion.legacy.provider_version == expected
    assert completion.legacy._max_prompt_chars == 32000
    assert completion.legacy._config.timeout_seconds == 45
    assert completion.legacy._config.response_format == "json_object"


@pytest.mark.parametrize(
    "environment,provider_order,glm",
    [
        ("test", ["glm"], {"api_key": "synthetic", "model": "configured"}),
        ("local", ["ollama"], {"api_key": "synthetic", "model": "configured"}),
        ("local", ["glm"], {"model": "configured"}),
        ("local", ["glm"], {"api_key": "synthetic"}),
    ],
)
def test_factory_does_not_substitute_missing_provider_or_model(environment, provider_order, glm):
    assert (
        build_knowledge_semantic_completion(
            SimpleNamespace(app_env=environment),
            AppConfig.model_validate({"llm": {"provider_order": provider_order, "glm": glm}}),
        )
        is None
    )
