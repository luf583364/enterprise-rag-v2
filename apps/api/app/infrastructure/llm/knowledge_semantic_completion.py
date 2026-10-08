"""Knowledge Analysis adapter over the shared bounded GLM JSON transport."""

from app.domain.agent_run.knowledge_semantic_analysis_ports import (
    KnowledgeSemanticCompletionRequest,
)
from app.infrastructure.llm.attachment_semantic_completion import complete_analysis_json
from app.infrastructure.llm.generator import GLMConfig


class GLMKnowledgeSemanticCompletion:
    provider_id = "glm"

    def __init__(self, config: GLMConfig, *, max_prompt_chars: int) -> None:
        if max_prompt_chars < 1:
            raise ValueError("knowledge semantic prompt budget must be positive")
        self._config = config
        self._max_prompt_chars = max_prompt_chars
        self.provider_version = config.model

    def complete(self, request: KnowledgeSemanticCompletionRequest) -> str:
        return complete_analysis_json(
            self._config,
            request,
            max_prompt_chars=self._max_prompt_chars,
            trace_category="knowledge-semantic",
        )
