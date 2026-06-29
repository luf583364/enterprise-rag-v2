"""Answer orchestration (P3): retrieve → ground → generate, with refusal.

No evidence ⇒ explicit refusal (never a fabricated answer — V1's no-answer
discipline). With evidence, build the grounded prompt and call the generator;
the default `ExtractiveGenerator` answers from the evidence verbatim (no LLM),
and a real LLM generator drops in behind the same protocol. The returned
`AnswerResult` carries the EvidencePack so the API builds citations from the
same single source (iron law #9).
"""

from __future__ import annotations

from pydantic import BaseModel

from app.application.retrieval_service import RetrievalService
from app.domain.generation.generator import ExtractiveGenerator, Generator
from app.domain.generation.grounded_prompt import build_grounded_prompt
from app.domain.retrieval.evidence import EvidencePack


class AnswerResult(BaseModel):
    answer: str
    evidence: EvidencePack
    refused: bool = False


class AnswerService:
    def __init__(self, retrieval: RetrievalService, generator: Generator | None = None) -> None:
        self._retrieval = retrieval
        self._generator = generator or ExtractiveGenerator()

    def answer(self, query: str, kb_id: str, *, company: str | None = None) -> AnswerResult:
        pack = self._retrieval.retrieve(query, kb_id, company=company)
        if not pack.items:
            return AnswerResult(answer="未在知识库中找到相关信息。", evidence=pack, refused=True)
        prompt = build_grounded_prompt(query, pack)
        text = self._generator.generate(prompt, pack)
        return AnswerResult(answer=text, evidence=pack, refused=False)
