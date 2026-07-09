"""LLM follow-up query rewriter (2026-07-08): prompt, parsing, degradation."""

from app.domain.context.rewriter import (
    LlmQueryRewriter,
    build_rewrite_prompt,
    parse_rewrite,
)
from app.domain.retrieval.evidence import EvidencePack
from app.schemas.chat import ChatTurn


def _history() -> list[ChatTurn]:
    return [
        ChatTurn(role="user", content="日本东丽主要生产哪些产品"),
        ChatTurn(role="assistant", content="日本东丽主要生产T300-T1100, M30-M60。"),
    ]


def test_prompt_carries_history_and_query():
    prompt = build_rewrite_prompt("在建产能有多少", _history())
    assert "user: 日本东丽主要生产哪些产品" in prompt
    assert "assistant: 日本东丽主要生产T300-T1100, M30-M60。" in prompt
    assert "当前输入：在建产能有多少" in prompt
    assert "standalone_query" in prompt


def test_prompt_truncates_long_turns():
    long_turn = ChatTurn(role="assistant", content="证" * 500)
    prompt = build_rewrite_prompt("多少钱", [long_turn])
    assert "证" * 201 not in prompt
    assert "…" in prompt


def test_parse_rewrite_accepts_rewritten_json():
    raw = '{"rewritten": true, "standalone_query": "日本东丽在建产能有多少"}'
    assert parse_rewrite(raw, original="在建产能有多少") == "日本东丽在建产能有多少"


def test_parse_rewrite_json_embedded_in_prose():
    raw = '好的。{"rewritten": true, "standalone_query": "日本东丽在建产能有多少"} 以上。'
    assert parse_rewrite(raw, original="在建产能有多少") == "日本东丽在建产能有多少"


def test_parse_rewrite_not_rewritten_returns_none():
    raw = '{"rewritten": false, "standalone_query": "贵州能源生产什么型号"}'
    assert parse_rewrite(raw, original="贵州能源生产什么型号") is None


def test_parse_rewrite_identity_or_garbage_returns_none():
    assert (
        parse_rewrite('{"rewritten": true, "standalone_query": "同一句"}', original="同一句")
        is None
    )
    assert parse_rewrite("not json at all", original="q") is None
    assert parse_rewrite('{"rewritten": true, "standalone_query": ""}', original="q") is None
    assert parse_rewrite("", original="q") is None


class _FakeGenerator:
    def __init__(self, raw: str | Exception) -> None:
        self._raw = raw
        self.prompts: list[str] = []

    def generate(self, prompt: str, evidence: EvidencePack) -> str:
        self.prompts.append(prompt)
        if isinstance(self._raw, Exception):
            raise self._raw
        return self._raw

    def stream_generate(self, prompt: str, evidence: EvidencePack):
        yield self.generate(prompt, evidence)


def test_llm_rewriter_returns_rewritten_query():
    generator = _FakeGenerator('{"rewritten": true, "standalone_query": "日本东丽在建产能有多少"}')
    rewriter = LlmQueryRewriter(generator)
    assert rewriter.rewrite("在建产能有多少", _history()) == "日本东丽在建产能有多少"
    assert "在建产能有多少" in generator.prompts[0]


def test_llm_rewriter_self_contained_question_skips_llm():
    # Own subject + production verb ⇒ self-contained; the LLM must not even be
    # consulted (it tended to "polish" wording, mislabeling the turn as follow_up).
    generator = _FakeGenerator('{"rewritten": true, "standalone_query": "改写后"}')
    rewriter = LlmQueryRewriter(generator)
    assert rewriter.rewrite("贵州能源生产什么型号的碳纤维？", _history()) is None
    assert generator.prompts == []


def test_llm_rewriter_no_history_skips_llm():
    generator = _FakeGenerator('{"rewritten": true, "standalone_query": "x"}')
    rewriter = LlmQueryRewriter(generator)
    assert rewriter.rewrite("在建产能有多少", []) is None
    assert generator.prompts == []


def test_llm_rewriter_generator_failure_degrades_to_none():
    rewriter = LlmQueryRewriter(_FakeGenerator(RuntimeError("boom")))
    assert rewriter.rewrite("在建产能有多少", _history()) is None
