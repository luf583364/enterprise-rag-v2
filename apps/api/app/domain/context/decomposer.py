"""Multi-question decomposition (2026-07-08).

A single user turn can carry several questions ("永成新材生产哪些型号的碳纤维产品，
分别有哪些牌号"). Feeding the whole blob to retrieval + generation as one string
produced empty/partial answers. This module splits such a turn into independent,
self-contained sub-questions so each can be retrieved and answered on its own —
guaranteeing every asked question maps to an answer.

Two stages:
1. `looks_multi_question` — a cheap deterministic gate so we only pay for an LLM
   call when the turn actually looks compound.
2. `LlmQuestionDecomposer` — asks a stronger model (GLM-4.5) to rewrite the turn
   into a JSON array of standalone sub-questions, each carrying its own
   subject/object. Any parsing/LLM failure degrades gracefully to `[query]`.

The decomposer must NEVER answer, invent facts, or drop the subject — it only
restructures the question. Callers treat a single-element result as "not
compound" and keep the existing single-answer path.
"""

from __future__ import annotations

import json
import re
from typing import Protocol, runtime_checkable

from app.domain.generation.generator import Generator
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.retrieval.evidence import EvidencePack

_MAX_SUBQUESTIONS = 5

# Deterministic gate. Real compound signals: an explicit "分别" (respectively),
# a connective joining clauses (以及/；), two question marks, or a comma/enum
# separator whose tail is itself an attribute/enumeration question.
_MULTI_TAIL_RE = re.compile(
    r"[，,、；;].{0,40}(哪些|哪几|哪个|哪种|什么|多少|几种|几款|几个"
    r"|牌号|型号|规格|参数|价格|报价|性能|尺寸|材质|系列|种类|类型|款式)"
)


def looks_multi_question(query: str) -> bool:
    text = query.strip()
    if not text:
        return False
    if "分别" in text or "以及" in text:
        return True
    if (text.count("？") + text.count("?")) >= 2:
        return True
    return bool(_MULTI_TAIL_RE.search(text))


@runtime_checkable
class QuestionDecomposer(Protocol):
    def decompose(self, query: str) -> list[str]: ...


_DECOMPOSE_SYSTEM = (
    "你是问题拆解器。把用户的一句话拆解成相互独立、可以分别检索的子问题。"
    "要求：\n"
    "1. 每个子问题必须自带主语和对象，能脱离原句独立理解"
    "（例如把“分别有哪些牌号”补全为“永成新材的碳纤维产品有哪些牌号”）。\n"
    "2. 忠实于原意，不要新增信息，不要回答问题。\n"
    "3. 只输出一个 JSON 字符串数组，不要输出任何多余文字或解释。\n"
    "4. 如果原句本来只有一个问题，返回只含一个元素的数组。\n"
    "句子：{query}\n"
    "JSON 数组："
)


def build_decomposition_prompt(query: str) -> str:
    return _DECOMPOSE_SYSTEM.format(query=query)


def parse_subquestions(raw: str, *, fallback: str) -> list[str]:
    """Extract a JSON string array from the model output; degrade to [fallback]."""

    text = (raw or "").strip()
    start = text.find("[")
    end = text.rfind("]")
    if start != -1 and end > start:
        try:
            parsed = json.loads(text[start : end + 1])
        except (json.JSONDecodeError, ValueError):
            parsed = None
        if isinstance(parsed, list):
            cleaned = [str(item).strip() for item in parsed if str(item).strip()]
            if cleaned:
                return cleaned[:_MAX_SUBQUESTIONS]
    return [fallback]


class LlmQuestionDecomposer:
    """Splits compound questions via a (stronger) LLM generator."""

    def __init__(self, generator: Generator) -> None:
        self._generator = generator

    def decompose(self, query: str) -> list[str]:
        if not looks_multi_question(query):
            return [query]
        prompt = build_decomposition_prompt(query)
        evidence = EvidencePack(query=query, items=[])
        try:
            raw = self._generator.generate(prompt, evidence)
        except EgressPolicyDenied:
            raise
        except Exception:
            return [query]
        return parse_subquestions(str(raw), fallback=query)
