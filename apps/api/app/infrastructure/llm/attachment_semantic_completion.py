"""Dedicated GLM adapter for governed attachment semantic Analysis.

This adapter intentionally does not reuse the legacy answer/map-reduce path.
Every invocation is an independent, bounded JSON completion over a prompt that
the Analysis layer has already scope-checked.  The configured prompt ceiling is
enforced *before* the GLM generator is constructed, and then installed as that
generator's ``max_chars`` ceiling.  Consequently the generator's defensive
``_shrink`` helper is a no-op for every accepted request: losing the middle of a
governed attachment-analysis prompt would be an unsafe, silent degradation.
"""

from __future__ import annotations

from dataclasses import replace
from math import ceil

from app.domain.agent_run.attachment_semantic_analysis_ports import (
    AttachmentSemanticCompletionRequest,
)
from app.domain.retrieval.evidence import EvidencePack
from app.infrastructure.llm.generator import GLMConfig, GLMGenerator, LLMGenerationError


class GLMAttachmentSemanticCompletion:
    """One-request-at-a-time GLM implementation of the Analysis completion port."""

    provider_id = "glm"

    def __init__(self, config: GLMConfig, *, max_prompt_chars: int) -> None:
        if max_prompt_chars < 1:
            raise ValueError("attachment semantic max prompt chars must be positive")
        self._config = config
        self._max_prompt_chars = max_prompt_chars
        self.provider_version = config.model

    def complete(self, request: AttachmentSemanticCompletionRequest) -> str:
        prompt = request.prompt
        if len(prompt) > self._max_prompt_chars:
            raise LLMGenerationError(
                "attachment semantic prompt exceeds configured no-truncation limit"
            )

        # The domain port carries a per-call wall-clock budget.  Configuring a
        # fresh immutable provider for each call prevents a proposal/reduction
        # request from inheriting a looser generic-answer timeout or char limit.
        # When the dedicated provider has a bounded retry policy, split the
        # request-owned wall-clock budget across all attempts.  Otherwise one
        # slow first attempt could consume the entire Analysis budget before a
        # transient retry has any chance to run.  This remains one identical,
        # scope-closed prompt per attempt; it is not a fallback to another
        # provider or a different attachment projection.
        call_config = replace(
            self._config,
            timeout_seconds=_per_attempt_timeout_seconds(self._config, request.timeout_ms),
            max_tokens=request.max_output_tokens,
            max_chars=self._max_prompt_chars,
        )
        generator = GLMGenerator(call_config)
        return generator.generate(
            prompt,
            EvidencePack(query=f"attachment-semantic:{request.operation}"),
            max_tokens=request.max_output_tokens,
        )


def _per_attempt_timeout_seconds(config: GLMConfig, request_timeout_ms: int) -> int:
    """Reserve retry delay inside the caller's immutable request budget."""

    attempts = max(1, config.retry_times + 1)
    retry_delay_ms = max(0, ceil(config.retry_delay_seconds * 1_000))
    available_ms = max(1, request_timeout_ms - retry_delay_ms * (attempts - 1))
    return max(1, min(config.timeout_seconds, available_ms // (attempts * 1_000)))


__all__ = ["GLMAttachmentSemanticCompletion"]
