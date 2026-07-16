"""Adapter from the existing Generator seam to a constrained intent candidate."""

from __future__ import annotations

from app.domain.generation.generator import Generator
from app.domain.retrieval.evidence import EvidencePack
from app.domain.workspace.intent_router import WorkspaceIntentCandidate
from app.domain.workspace.semantic_fallback import (
    build_workspace_intent_prompt,
    parse_workspace_intent_candidate,
)


class GeneratorWorkspaceIntentFallback:
    def __init__(self, generator: Generator, *, max_tokens: int = 192) -> None:
        self._generator = generator
        self._max_tokens = max_tokens

    def __call__(self, query: str) -> WorkspaceIntentCandidate:
        prompt = build_workspace_intent_prompt(query)
        response = self._generator.generate(
            prompt,
            EvidencePack(query=query),
            max_tokens=self._max_tokens,
        )
        return parse_workspace_intent_candidate(response)
