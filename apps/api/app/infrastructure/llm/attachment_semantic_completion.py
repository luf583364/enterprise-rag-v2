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
from typing import Protocol

from app.domain.agent_run.attachment_semantic_analysis_ports import (
    AttachmentSemanticCompletionRequest,
)
from app.domain.retrieval.evidence import EvidencePack
from app.infrastructure.llm.generator import GLMConfig, GLMGenerator, LLMGenerationError


class BoundedAnalysisCompletionRequest(Protocol):
    """Shared transport shape; each Analysis capability owns its typed request."""

    operation: str
    prompt: str
    timeout_ms: int
    max_output_tokens: int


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
        return complete_analysis_json(
            self._config,
            request,
            max_prompt_chars=self._max_prompt_chars,
            trace_category="attachment-semantic",
        )


def complete_analysis_json(
    config: GLMConfig,
    request: BoundedAnalysisCompletionRequest,
    *,
    max_prompt_chars: int,
    trace_category: str,
) -> str:
    """One bounded, untruncated provider call shared by Analysis adapters."""
    prompt = request.prompt
    if len(prompt) > max_prompt_chars:
        raise LLMGenerationError("semantic prompt exceeds configured no-truncation limit")

    # Configure the existing provider for this call; no generic-answer limits,
    # prompt truncation or hidden retries may loosen the Analysis request.
    call_config = replace(
        config,
        timeout_seconds=max(
            0.001,
            min(float(config.timeout_seconds), request.timeout_ms / 1_000),
        ),
        retry_times=0,
        max_tokens=request.max_output_tokens,
        max_chars=max_prompt_chars,
    )
    generator = GLMGenerator(call_config)
    return generator.generate(
        prompt,
        EvidencePack(query=f"{trace_category}:{request.operation}"),
        max_tokens=request.max_output_tokens,
    )


__all__ = ["GLMAttachmentSemanticCompletion"]
