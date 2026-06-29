"""Answer generator seam (P3).

`Generator` turns a grounded prompt into answer text. The real LLM provider
(GLM + Ollama fallback, like V1's llm_executor: timeout/retry/fallback) is a
Tier-3 experiment-core component wired from config — NOT built here, because the
model/provider is the owner's decision (same pattern as embedding).
`ExtractiveGenerator` is the deterministic no-LLM baseline so the answer pipeline
runs and is testable today: it returns the grounded evidence verbatim rather than
inventing prose. Swap in the real generator without touching the answer service.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.domain.retrieval.evidence import EvidencePack


@runtime_checkable
class Generator(Protocol):
    def generate(self, prompt: str, evidence: EvidencePack) -> str: ...


class ExtractiveGenerator:
    """Deterministic baseline — composes an answer from the evidence itself, never
    beyond it. Replaced by a real LLM generator behind the same protocol."""

    def __init__(self, max_items: int = 3) -> None:
        self._max_items = max_items

    def generate(self, prompt: str, evidence: EvidencePack) -> str:
        if not evidence.items:
            return "未在知识库中找到相关信息。"
        top = evidence.items[: self._max_items]
        return "根据知识库证据:\n" + "\n".join(f"- {item.text}" for item in top)
