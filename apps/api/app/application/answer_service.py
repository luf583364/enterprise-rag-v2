"""Answer orchestration: retrieve -> ground -> generate, with refusal.

The synchronous `answer()` API remains for non-stream callers. Streaming chat
uses `stream_answer()` so model tokens can be forwarded as `answer_delta`
without waiting for a full completion first.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from app.application.retrieval_service import RetrievalService
from app.domain.generation.generator import ExtractiveGenerator, Generator
from app.domain.generation.grounded_prompt import build_grounded_prompt
from app.domain.retrieval.evidence import EvidencePack
from app.domain.tokens.budget import GenerationBudget, build_generation_budget


class AnswerResult(BaseModel):
    answer: str
    evidence: EvidencePack
    refused: bool = False
    usage: dict = Field(default_factory=dict)
    max_output_tokens: int = 0


@dataclass
class AnswerStream:
    evidence: EvidencePack
    chunks: Iterator[str]
    refused: bool = False
    max_output_tokens: int = 0
    prompt_tokens_estimate: int = 0
    usage: dict = field(default_factory=dict)


class AnswerService:
    def __init__(
        self,
        retrieval: RetrievalService,
        generator: Generator | None = None,
        *,
        generation_config: Mapping[str, Any] | None = None,
        context_config: Mapping[str, Any] | None = None,
        query_policy: Mapping[str, Any] | None = None,
    ) -> None:
        self._retrieval = retrieval
        self._generator = generator or ExtractiveGenerator()
        self._generation_config = generation_config
        self._context_config = context_config
        self._query_policy = query_policy

    def answer(
        self,
        query: str,
        kb_id: str,
        *,
        company: str | None = None,
        query_type: str = "unknown",
    ) -> AnswerResult:
        pack = self._retrieval.retrieve(query, kb_id, company=company)
        if not pack.items:
            return AnswerResult(answer="未在知识库中找到相关信息。", evidence=pack, refused=True)
        prompt = build_grounded_prompt(query, pack)
        budget = self._budget(query_type=query_type, prompt=prompt)
        usage: dict = {}
        text = _generate_text(
            self._generator,
            prompt,
            pack,
            budget=budget,
            usage_sink=usage,
        )
        return AnswerResult(
            answer=text,
            evidence=pack,
            refused=False,
            usage=usage,
            max_output_tokens=budget.max_output_tokens if budget else 0,
        )

    def stream_answer(
        self,
        query: str,
        kb_id: str,
        *,
        company: str | None = None,
        query_type: str = "unknown",
    ) -> AnswerStream:
        pack = self._retrieval.retrieve(query, kb_id, company=company)
        if not pack.items:
            return AnswerStream(
                evidence=pack,
                chunks=iter(["未在知识库中找到相关信息。"]),
                refused=True,
            )
        prompt = build_grounded_prompt(query, pack)
        budget = self._budget(query_type=query_type, prompt=prompt)
        usage: dict = {}
        return AnswerStream(
            evidence=pack,
            chunks=_stream_generator_text(
                self._generator,
                prompt,
                pack,
                budget=budget,
                usage_sink=usage,
            ),
            refused=False,
            max_output_tokens=budget.max_output_tokens if budget else 0,
            prompt_tokens_estimate=budget.prompt_tokens_estimate if budget else 0,
            usage=usage,
        )

    def _budget(self, *, query_type: str, prompt: str) -> GenerationBudget | None:
        if (
            self._generation_config is None
            or self._context_config is None
            or self._query_policy is None
        ):
            return None
        return build_generation_budget(
            query_type=query_type,
            prompt=prompt,
            query_policy=self._query_policy,
            generation=self._generation_config,
            context=self._context_config,
        )


def _generate_text(
    generator: Generator,
    prompt: str,
    pack: EvidencePack,
    *,
    budget: GenerationBudget | None,
    usage_sink: dict,
) -> str:
    if budget is None:
        return generator.generate(prompt, pack)
    try:
        return generator.generate(
            prompt,
            pack,
            max_tokens=budget.max_output_tokens,
            usage_sink=usage_sink,
        )
    except TypeError:
        return generator.generate(prompt, pack)


def _stream_generator_text(
    generator: Generator,
    prompt: str,
    pack: EvidencePack,
    *,
    budget: GenerationBudget | None,
    usage_sink: dict,
) -> Iterator[str]:
    stream_generate = getattr(generator, "stream_generate", None)
    if callable(stream_generate):
        if budget is None:
            yield from stream_generate(prompt, pack)
            return
        try:
            yield from stream_generate(
                prompt,
                pack,
                max_tokens=budget.max_output_tokens,
                usage_sink=usage_sink,
            )
        except TypeError:
            yield from stream_generate(prompt, pack)
        return
    yield from _chunk_text(
        _generate_text(generator, prompt, pack, budget=budget, usage_sink=usage_sink)
    )


def _chunk_text(text: str, *, chunk_size: int = 64) -> Iterator[str]:
    for start in range(0, len(text), chunk_size):
        yield text[start : start + chunk_size]
