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
        # The governed Analysis budget owns the whole call.  Do not split that
        # budget into short retries: GLM attachment completions commonly need
        # more than half the budget and would otherwise be timed out twice.
        # A later request may retry at the orchestration boundary with a fresh
        # budget; this provider invocation remains single-attempt and bounded.
        call_config = replace(
            self._config,
            timeout_seconds=max(
                0.001,
                min(float(self._config.timeout_seconds), request.timeout_ms / 1_000),
            ),
            retry_times=0,
            max_tokens=request.max_output_tokens,
            max_chars=self._max_prompt_chars,
        )
        generator = GLMGenerator(call_config)
        return generator.generate(
            prompt,
            EvidencePack(query=f"attachment-semantic:{request.operation}"),
            max_tokens=request.max_output_tokens,
        )


__all__ = ["GLMAttachmentSemanticCompletion"]
