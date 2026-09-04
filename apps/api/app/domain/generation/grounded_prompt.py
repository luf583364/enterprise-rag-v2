"""Grounded prompt assembly (P3).

Deterministic string assembly only — no model call. The instruction forces the
answer to stay inside the evidence and refuse when it is insufficient (the V1
no-answer-refusal + scope-limiting discipline). The actual generation is a seam
(see generator.py); the prompt's exact wording is owner-tunable and version it
when it changes (prompt_version in the experiment ledger).
"""

from __future__ import annotations

import re

from app.domain.retrieval.identifiers import extract_identifiers
from app.domain.retrieval.evidence import EvidencePack

_SYSTEM = (
    "你是企业知识库问答助手。只能依据下面提供的证据回答；"
    "证据只覆盖部分问题或部分时间范围时，必须先回答已证实的部分，再明确列出未覆盖范围；"
    "不得把局部缺失表述成整个知识库都没有相关信息。"
    "不得编造企业、型号、规格或参数。"
    "回答末尾标注引用来源。"
    "使用清晰的 Markdown 输出：先以“结论：”给出一句可验证的直接回答；"
    "随后按需要使用“文件概览”“核心发现”“行动建议”等二级标题，并用项目符号逐条展开。"
    "只有证据支持时才展示表格或建议；没有内容的栏目不得凑数。"
)
_COMPARISON_RE = re.compile(r"(比较|对比|相比|区别|差异|谁更|哪个更)")
_ANALYSIS_RE = re.compile(r"(分析|研判|评估|技术路线|竞争格局|竞争态势|优劣势)")


def build_grounded_prompt(query: str, evidence: EvidencePack) -> str:
    lines = [f"[{i + 1}] {item.text}" for i, item in enumerate(evidence.items)]
    evidence_block = "\n".join(lines) if lines else "(无证据)"
    requirements = _answer_requirements(query)
    return f"{_SYSTEM}{requirements}\n\n证据:\n{evidence_block}\n\n问题: {query}\n回答:"


def _answer_requirements(query: str) -> str:
    instructions: list[str] = []
    identifiers = extract_identifiers(query)
    if _COMPARISON_RE.search(query) and len(identifiers) >= 2:
        targets = "、".join(identifiers)
        instructions.append(
            f"问题要求对比 {targets}：必须逐个覆盖所有对象，按统一指标维度并列展示差异；"
            "任一对象证据不足时必须单独指出，不得只回答第一个对象。"
        )
    if _ANALYSIS_RE.search(query):
        instructions.append(
            "问题要求分析：先给出分析框架，再按对象或路线逐项说明证据，最后形成有依据的归纳；"
            "不要以罗列材料代替结论。"
        )
    return "\n" + "\n".join(instructions) if instructions else ""
