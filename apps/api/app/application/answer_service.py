"""Answer orchestration: retrieve -> ground -> generate, with refusal.

The synchronous `answer()` API remains for non-stream callers. Streaming chat
uses `stream_answer()` so model tokens can be forwarded as `answer_delta`
without waiting for a full completion first.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from pydantic import BaseModel, Field

from app.application.retrieval_service import RetrievalService
from app.domain.generation.generator import ExtractiveGenerator, Generator
from app.domain.generation.grounded_prompt import build_grounded_prompt
from app.domain.retrieval.identifiers import extract_identifiers, identifier_match_fraction
from app.domain.retrieval.evidence import EvidencePack
from app.domain.tokens.budget import GenerationBudget, build_generation_budget


class AnswerResult(BaseModel):
    answer: str
    evidence: EvidencePack
    refused: bool = False
    usage: dict = Field(default_factory=dict)
    max_output_tokens: int = 0
    # This stays inside the application layer; it is deliberately not added to
    # the frozen SSE contract.  Callers use it to preserve a reviewable trace
    # when a model contradicts evidence that was actually retrieved.
    evidence_answer_conflict: bool = False


@dataclass
class AnswerStream:
    evidence: EvidencePack
    chunks: Iterator[str]
    refused: bool = False
    max_output_tokens: int = 0
    prompt_tokens_estimate: int = 0
    usage: dict = field(default_factory=dict)
    evidence_answer_conflict: bool = False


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
        period_start: date | None = None,
        period_end: date | None = None,
    ) -> AnswerResult:
        pack = self._retrieval.retrieve(
            query,
            kb_id,
            company=company,
            period_start=period_start,
            period_end=period_end,
        )
        if not pack.items:
            return AnswerResult(answer="未在知识库中找到相关信息。", evidence=pack, refused=True)
        prompt = build_grounded_prompt(
            query_with_resolved_period(
                query,
                period_start=period_start,
                period_end=period_end,
            ),
            pack,
        )
        budget = self._budget(query_type=query_type, prompt=prompt)
        usage: dict = {}
        text = _generate_text(
            self._generator,
            prompt,
            pack,
            budget=budget,
            usage_sink=usage,
        )
        evidence_answer_conflict = has_evidence_answer_conflict(text)
        return AnswerResult(
            answer=_evidence_fallback(pack) if evidence_answer_conflict else text,
            evidence=pack,
            refused=False,
            usage=usage,
            max_output_tokens=budget.max_output_tokens if budget else 0,
            evidence_answer_conflict=evidence_answer_conflict,
        )

    def stream_answer(
        self,
        query: str,
        kb_id: str,
        *,
        company: str | None = None,
        query_type: str = "unknown",
        period_start: date | None = None,
        period_end: date | None = None,
    ) -> AnswerStream:
        pack = self._retrieval.retrieve(
            query,
            kb_id,
            company=company,
            period_start=period_start,
            period_end=period_end,
        )
        if not pack.items:
            return AnswerStream(
                evidence=pack,
                chunks=iter(["未在知识库中找到相关信息。"]),
                refused=True,
            )
        prompt = build_grounded_prompt(
            query_with_resolved_period(
                query,
                period_start=period_start,
                period_end=period_end,
            ),
            pack,
        )
        budget = self._budget(query_type=query_type, prompt=prompt)
        usage: dict = {}
        stream = AnswerStream(
            evidence=pack,
            chunks=iter(()),
            refused=False,
            max_output_tokens=budget.max_output_tokens if budget else 0,
            prompt_tokens_estimate=budget.prompt_tokens_estimate if budget else 0,
            usage=usage,
        )
        stream.chunks = _validated_stream(
            _stream_generator_text(
                self._generator,
                prompt,
                pack,
                budget=budget,
                usage_sink=usage,
            ),
            pack,
            stream,
        )
        return stream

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


def query_with_resolved_period(
    query: str,
    *,
    period_start: date | None,
    period_end: date | None,
) -> str:
    """Expose the governed date resolution to generation without rewriting retrieval."""

    if period_start is None and period_end is None:
        return query
    if period_start is None or period_end is None or period_end < period_start:
        raise ValueError("answer period must be a complete ordered range")
    if period_start == period_end:
        resolved = period_start.isoformat()
    else:
        resolved = f"{period_start.isoformat()} 至 {period_end.isoformat()}"
    return f"{query}\n系统已解析的时间范围：{resolved}。回答中的相对日期必须以此范围为准。"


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
            # Preserve the original public sink identity for provider adapters
            # and existing callers; continuation attempts use a separate sink
            # and are merged into this one afterwards.
            first_usage = usage_sink
            first_chunks: list[str] = []
            for chunk in stream_generate(
                prompt,
                pack,
                max_tokens=budget.max_output_tokens,
                usage_sink=first_usage,
            ):
                if not chunk:
                    continue
                text = str(chunk)
                first_chunks.append(text)
                yield text
            if not _is_length_finish(first_usage):
                return
            if budget.continuation_output_tokens > 0:
                continuation_usage: dict = {}
                continuation_chunks = [
                    str(chunk)
                    for chunk in stream_generate(
                        _continuation_prompt(prompt, "".join(first_chunks)),
                        pack,
                        max_tokens=budget.continuation_output_tokens,
                        usage_sink=continuation_usage,
                    )
                    if chunk
                ]
                usage_sink["initial_finish_reason"] = "length"
                usage_sink["continuation_count"] = 1
                _merge_generation_usage(usage_sink, continuation_usage)
                if continuation_chunks:
                    yield "\n"
                    yield from continuation_chunks
                if _is_length_finish(continuation_usage):
                    usage_sink["truncation_unresolved"] = True
                    yield _truncation_notice()
            else:
                usage_sink["truncation_unresolved"] = True
                yield _truncation_notice()
            return
        except TypeError:
            yield from stream_generate(prompt, pack)
        return
    yield from _chunk_text(
        _generate_text(generator, prompt, pack, budget=budget, usage_sink=usage_sink)
    )


def _continuation_prompt(prompt: str, partial_answer: str) -> str:
    bounded_partial = partial_answer[-12000:]
    return (
        f"{prompt}\n\n"
        "上一段回答因输出长度上限中止。请只续写尚未完成的内容，不要重复已经给出的段落，"
        "并确保最终结论完整。\n"
        f"上一段回答末尾：\n{bounded_partial}\n"
        "续写："
    )


def _is_length_finish(usage: Mapping[str, Any]) -> bool:
    return str(usage.get("finish_reason") or "").lower() in {
        "length",
        "max_tokens",
    }


def _truncation_notice() -> str:
    return "\n\n（回答已达到系统安全输出上限，仍有未展开内容；请缩小分析范围或继续追问。）"


def _merge_generation_usage(target: dict, update: Mapping[str, Any]) -> None:
    for key in ("prompt_tokens", "completion_tokens", "reasoning_tokens"):
        value = update.get(key)
        if isinstance(value, bool):
            continue
        try:
            parsed = int(value)
        except (TypeError, ValueError, OverflowError):
            continue
        if parsed >= 0:
            target[key] = int(target.get(key) or 0) + parsed
    for key in ("finish_reason", "model"):
        value = update.get(key)
        if isinstance(value, str) and value:
            target[key] = value


def _chunk_text(text: str, *, chunk_size: int = 64) -> Iterator[str]:
    for start in range(0, len(text), chunk_size):
        yield text[start : start + chunk_size]


# A model may ignore the grounded prompt and declare that no information was
# found even though retrieval produced evidence.  Those phrases are a direct
# contradiction, not a legitimate refusal.  Detecting this deterministic class
# of error prevents the UI from showing a false negative while retaining the
# cited evidence for review.
_EVIDENCE_ANSWER_CONFLICT_RE = re.compile(
    r"^\s*(?:抱歉[，,：:\s]*)?(?:"
    r"未在知识库中找到|"
    r"知识库中(?:没有|未找到)(?:相关|对应)|"
    r"未找到(?:相关|对应)(?:信息|内容)|"
    r"无法(?:从|依据).{0,24}(?:知识库|资料|证据).{0,24}(?:回答|确定|提供)"
    r")"
)


def has_evidence_answer_conflict(text: str) -> bool:
    return bool(_EVIDENCE_ANSWER_CONFLICT_RE.search(text.replace("\n", "")))


def _evidence_fallback(pack: EvidencePack) -> str:
    identifiers = extract_identifiers(pack.query)
    matching = [item for item in pack.items if identifier_match_fraction(pack.query, item.text) > 0]
    if identifiers and matching:
        labels = "、".join(identifiers)
        excerpts = [
            _bounded_identifier_excerpt(item.text, identifiers)
            for item in matching[:2]
        ]
        excerpts = [excerpt for excerpt in excerpts if excerpt]
        suffix = "\n" + "\n".join(f"- {excerpt}" for excerpt in excerpts) if excerpts else ""
        return (
            f"自动生成结果与知识库证据不一致，暂时不能给出可靠结论。"
            f"以下是与 {labels} 直接匹配的核对片段：{suffix}"
        )
    if pack.items:
        excerpt = _bounded_identifier_excerpt(pack.items[0].text, ())
        return (
            "检索到了相关资料，但自动生成结果与知识库证据不一致，暂时不能可靠作答。"
            f"以下仅展示最相关的核对片段：\n- {excerpt}"
        )
    return "自动生成结果与知识库证据不一致，暂时不能可靠作答。"


def _bounded_identifier_excerpt(
    text: str, identifiers: tuple[str, ...], *, max_chars: int = 240
) -> str:
    compact = " ".join(str(text).split())
    if not compact:
        return ""
    normalized = compact.upper()
    positions = [normalized.find(identifier) for identifier in identifiers]
    positions = [position for position in positions if position >= 0]
    start = max(0, min(positions, default=0) - 40)
    excerpt = compact[start : start + max_chars]
    if start > 0:
        excerpt = "…" + excerpt
    if start + max_chars < len(compact):
        excerpt += "…"
    return excerpt


def _validated_stream(
    chunks: Iterator[str], evidence: EvidencePack, stream: AnswerStream
) -> Iterator[str]:
    """Validate a generated completion before it becomes visible to a user.

    A response is buffered only through this evidence-consistency boundary. If
    it claims no evidence exists while evidence does exist, it is replaced by a
    deterministic extractive answer.  This deliberately trades token-by-token
    delivery for a hard safety guarantee in that path; the surrounding SSE
    progress events continue to show retrieval and generation progress.
    """

    generated = [str(chunk) for chunk in chunks if chunk]
    text = "".join(generated)
    if has_evidence_answer_conflict(text):
        stream.evidence_answer_conflict = True
        yield from _chunk_text(_evidence_fallback(evidence))
        return
    yield from generated
