from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.core.app_config import AppConfig
from app.domain.agent_run.attachment_semantic_analysis_ports import (
    AttachmentSemanticCompletionPort,
    AttachmentSemanticCompletionRequest,
)
from app.infrastructure.llm.attachment_semantic_completion import (
    GLMAttachmentSemanticCompletion,
)
from app.infrastructure.llm.model_runtime_scope import PurposeModelProxy
from app.infrastructure.llm.factory import build_attachment_semantic_completion
from app.infrastructure.llm.generator import GLMConfig, LLMGenerationError


class _CapturingGenerator:
    configs: list[GLMConfig] = []
    calls: list[tuple[str, object, int | None]] = []

    def __init__(self, config: GLMConfig) -> None:
        self.configs.append(config)

    def generate(self, prompt, evidence, *, max_tokens=None, usage_sink=None):
        del usage_sink
        self.calls.append((prompt, evidence, max_tokens))
        return '{"claims":[]}'


def _request(*, prompt: str = "x" * 128, timeout_ms: int = 1_501):
    return AttachmentSemanticCompletionRequest(
        operation="proposal_map",
        prompt=prompt,
        max_output_tokens=321,
        timeout_ms=timeout_ms,
    )


def test_adapter_preserves_accepted_prompt_and_request_budgets_without_shrinking():
    _CapturingGenerator.configs = []
    _CapturingGenerator.calls = []
    adapter = GLMAttachmentSemanticCompletion(
        GLMConfig(api_key="key", model="glm-semantic", max_chars=8, retry_times=0),
        max_prompt_chars=256,
    )
    prompt = "start-" + ("middle-" * 25) + "end"

    with patch(
        "app.infrastructure.llm.attachment_semantic_completion.GLMGenerator",
        _CapturingGenerator,
    ):
        result = adapter.complete(_request(prompt=prompt))

    assert result == '{"claims":[]}'
    assert _CapturingGenerator.calls[0][0] == prompt
    assert _CapturingGenerator.calls[0][2] == 321
    assert _CapturingGenerator.configs[0].max_chars == 256
    assert _CapturingGenerator.configs[0].max_tokens == 321
    assert _CapturingGenerator.configs[0].timeout_seconds == 1.501
    assert _CapturingGenerator.configs[0].retry_times == 0


def test_adapter_preserves_one_complete_request_budget_without_internal_retries():
    _CapturingGenerator.configs = []
    _CapturingGenerator.calls = []
    adapter = GLMAttachmentSemanticCompletion(
        GLMConfig(
            api_key="key",
            timeout_seconds=45,
            retry_times=1,
            retry_delay_seconds=0.5,
        ),
        max_prompt_chars=256,
    )

    with patch(
        "app.infrastructure.llm.attachment_semantic_completion.GLMGenerator",
        _CapturingGenerator,
    ):
        adapter.complete(_request(timeout_ms=45_000))

    assert _CapturingGenerator.configs[0].timeout_seconds == 45
    assert _CapturingGenerator.configs[0].retry_times == 0


def test_adapter_rejects_over_limit_prompt_before_provider_construction():
    adapter = GLMAttachmentSemanticCompletion(GLMConfig(api_key="key"), max_prompt_chars=4)

    with patch("app.infrastructure.llm.attachment_semantic_completion.GLMGenerator") as generator:
        with pytest.raises(LLMGenerationError, match="no-truncation"):
            adapter.complete(_request(prompt="12345"))

    generator.assert_not_called()


def test_factory_builds_glm_only_no_truncation_port_from_dedicated_config():
    settings = SimpleNamespace(app_env="local")
    app_config = AppConfig.model_validate(
        {
            "llm": {
                "provider_order": ["glm", "ollama"],
                "glm": {
                    "api_key": "key",
                    "model": "glm-default",
                    "attachment_semantic_model": "glm-attachment",
                    "attachment_semantic_max_prompt_chars": 77777,
                },
            }
        }
    )

    completion = build_attachment_semantic_completion(settings, app_config)

    assert isinstance(completion, PurposeModelProxy)
    assert isinstance(completion, AttachmentSemanticCompletionPort)
    assert completion.provider_id == "glm"
    assert completion.provider_version == "glm-attachment"
    assert isinstance(completion.legacy, GLMAttachmentSemanticCompletion)
    assert completion.legacy._max_prompt_chars == 77777
    assert completion.legacy._config.retry_times == 0
    assert completion.legacy._config.timeout_seconds == 60
    assert completion.legacy._config.response_format == "json_object"


@pytest.mark.parametrize(
    "settings, config",
    [
        (SimpleNamespace(app_env="test"), {"provider_order": ["glm"], "glm": {"api_key": "key"}}),
        (
            SimpleNamespace(app_env="local"),
            {"provider_order": ["ollama"], "glm": {"api_key": "key"}},
        ),
        (SimpleNamespace(app_env="local"), {"provider_order": ["glm"], "glm": {}}),
    ],
)
def test_factory_returns_none_when_a_dedicated_glm_port_is_not_available(settings, config):
    assert (
        build_attachment_semantic_completion(settings, AppConfig.model_validate({"llm": config}))
        is None
    )
