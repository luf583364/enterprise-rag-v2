"""Grounded prompt assembly (P3).

Deterministic string assembly only — no model call. The instruction forces the
answer to stay inside the evidence and refuse when it is insufficient (the V1
no-answer-refusal + scope-limiting discipline). The actual generation is a seam
(see generator.py); the prompt's exact wording is owner-tunable and version it
when it changes (prompt_version in the experiment ledger).
"""

from __future__ import annotations

import re

from app.domain.generation.answer_presentation import CHAT_PRESENTATION_GUIDANCE
from app.domain.retrieval.identifiers import extract_identifiers
from app.domain.retrieval.evidence import EvidencePack

_SYSTEM = (
    "你是企业知识库问答助手。只能依据下面提供的证据回答；"
    "证据只覆盖部分问题或部分时间范围时，必须先回答已证实的部分，再明确列出未覆盖范围；"
    "不得把局部缺失表述成整个知识库都没有相关信息。"
    "不得编造企业、型号、规格或参数。"
    "回答末尾标注引用来源。"
    "比较、图示和计算中的关系必须有证据支持，不声称生成了文件。\n" + CHAT_PRESENTATION_GUIDANCE
)
_COMPARISON_RE = re.compile(r"(比较|对比|相比|区别|差异|谁更|哪个更)")


def build_grounded_prompt(
    query: str,
    evidence: EvidencePack,
    *,
    current_query: str | None = None,
) -> str:
    lines = [f"[{i + 1}] {item.text}" for i, item in enumerate(evidence.items)]
    evidence_block = "\n".join(lines) if lines else "(无证据)"
    requirements = _answer_requirements(query)
    presentation = (
        "\n本轮用户原话（仅用于落实与此问题相关的表达要求，不扩大证据范围）：" + current_query
        if current_query and current_query != query
        else ""
    )
    return (
        f"{_SYSTEM}{requirements}\n\n证据:\n{evidence_block}\n\n问题: {query}{presentation}\n回答:"
    )


def _answer_requirements(query: str) -> str:
    instructions: list[str] = []
    identifiers = extract_identifiers(query)
    if _COMPARISON_RE.search(query) and len(identifiers) >= 2:
        targets = "、".join(identifiers)
        instructions.append(
            f"问题要求对比 {targets}：必须逐个覆盖所有对象，按统一指标维度并列展示差异；"
            "任一对象证据不足时必须单独指出，不得只回答第一个对象。"
        )
    return "\n" + "\n".join(instructions) if instructions else ""
