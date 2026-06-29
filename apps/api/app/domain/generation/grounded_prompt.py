"""Grounded prompt assembly (P3).

Deterministic string assembly only — no model call. The instruction forces the
answer to stay inside the evidence and refuse when it is insufficient (the V1
no-answer-refusal + scope-limiting discipline). The actual generation is a seam
(see generator.py); the prompt's exact wording is owner-tunable and version it
when it changes (prompt_version in the experiment ledger).
"""

from __future__ import annotations

from app.domain.retrieval.evidence import EvidencePack

_SYSTEM = (
    "你是企业知识库问答助手。只能依据下面提供的证据回答；"
    "证据不足时必须明确说“未在知识库中找到”，不得编造企业、型号、规格或参数。"
    "回答末尾标注引用来源。"
)


def build_grounded_prompt(query: str, evidence: EvidencePack) -> str:
    lines = [f"[{i + 1}] {item.text}" for i, item in enumerate(evidence.items)]
    evidence_block = "\n".join(lines) if lines else "(无证据)"
    return f"{_SYSTEM}\n\n证据:\n{evidence_block}\n\n问题: {query}\n回答:"
