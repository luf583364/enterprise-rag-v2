"""Answer generator seam (P3).

`Generator` turns a grounded prompt into answer text. Concrete providers may
also expose token streaming through `stream_generate`; callers can fall back to
`generate` when a provider only supports synchronous full-text generation.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Protocol, runtime_checkable

from app.domain.retrieval.evidence import EvidencePack


@runtime_checkable
class Generator(Protocol):
    def generate(
        self,
        prompt: str,
        evidence: EvidencePack,
        *,
        max_tokens: int | None = None,
        usage_sink: dict | None = None,
    ) -> str: ...

    def stream_generate(
        self,
        prompt: str,
        evidence: EvidencePack,
        *,
        max_tokens: int | None = None,
        usage_sink: dict | None = None,
    ) -> Iterator[str]: ...


class ExtractiveGenerator:
    """Deterministic baseline: composes an answer from the evidence itself."""

    def __init__(self, max_items: int = 3) -> None:
        self._max_items = max_items

    def generate(
        self,
        prompt: str,
        evidence: EvidencePack,
        *,
        max_tokens: int | None = None,
        usage_sink: dict | None = None,
    ) -> str:
        del max_tokens, usage_sink
        del prompt
        if not evidence.items:
            return "未在知识库中找到相关信息。"
        top = evidence.items[: self._max_items]
        return "根据知识库证据：\n" + "\n".join(f"- {item.text}" for item in top)

    def stream_generate(
        self,
        prompt: str,
        evidence: EvidencePack,
        *,
        max_tokens: int | None = None,
        usage_sink: dict | None = None,
    ) -> Iterator[str]:
        yield self.generate(
            prompt,
            evidence,
            max_tokens=max_tokens,
            usage_sink=usage_sink,
        )
