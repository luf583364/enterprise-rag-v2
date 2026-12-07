"""Unverified knowledge candidates submitted by a model, never delivery authority."""
from typing import Literal

from pydantic import Field, model_validator

from app.domain.query_routing.query_envelope import ContractId, ContractModel


KNOWLEDGE_OVERVIEW_GUIDANCE = (
    "This is a broad introduction request. Return at most 3 high-level "
    "descriptive claims. Do not add dates, amounts, capacities, percentages "
    "or other numerical detail unless USER_QUESTION explicitly asks for it. "
    "When one complete Evidence sentence already supports a useful point, copy "
    "that sentence verbatim and cite only that minimal Evidence item; do not add "
    "related sources merely for breadth. "
)


def subject_label_is_bound(label: str, text: str, source_names: tuple[str | None, ...]) -> bool:
    """A document label binds its source without requiring repetition in every claim."""
    return label in text or bool(source_names) and all(name == label for name in source_names)


class KnowledgeAnswerClaim(ContractModel):
    text: str = Field(min_length=1, max_length=1800)
    evidence_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=32)
    risk_level: Literal['low', 'high'] = 'high'
    dimension_id: str | None = Field(default=None, max_length=40)
    subject_id: ContractId | None = None

    @model_validator(mode='after')
    def _closed(self):
        if not self.text.strip() or len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError('knowledge claim requires text and unique Evidence IDs')
        return self


class KnowledgeAnswerDraft(ContractModel):
    answer_kind: Literal['direct_answer', 'clarification', 'insufficient']
    missing_conditions: tuple[str, ...] = Field(max_length=8)
    claims: tuple[KnowledgeAnswerClaim, ...] = Field(max_length=8)
    insufficient_reason: Literal['missing_fact', 'conflicting_evidence', 'time_unverified', 'unresolved_subject', 'other'] | None = None

    @model_validator(mode='after')
    def _closed(self):
        if self.insufficient_reason is not None and self.answer_kind != 'insufficient':
            raise ValueError('only insufficient answers may give an insufficiency reason')
        if any(not value.strip() or len(value) > 128 for value in self.missing_conditions):
            raise ValueError('missing conditions must be short non-empty labels')
        if self.answer_kind == 'clarification':
            if not self.missing_conditions or not self.claims:
                raise ValueError('clarification requires missing conditions and claims')
        elif self.missing_conditions or bool(self.claims) != (self.answer_kind == 'direct_answer'):
            raise ValueError('answer kind must match its claims and missing conditions')
        return self


class KnowledgeGoalDraft(ContractModel):
    requirement_id: ContractId
    subject_id: ContractId | None = None
    answer: KnowledgeAnswerDraft
