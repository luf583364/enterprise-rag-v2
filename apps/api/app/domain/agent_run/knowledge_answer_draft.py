"""Unverified knowledge candidates submitted by a model, never delivery authority."""

import re
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.query_routing.query_envelope import ContractId, ContractModel


KNOWLEDGE_READING_GUIDANCE = (
    "Submit answer claims in reading order, with exact evidence_ids on each. "
    "For a multi-topic document answer, start with the user's practical question. "
    "Within claim.text, introduce each distinct topic with a short ### heading in the user's language. "
    "Keep related claims adjacent under one heading. Present an evidenced procedure in order "
    "(use bullets when the source has no step numbers), "
    "and put exceptions beside the rule they qualify. For comparable categories, values or units, "
    "submit each evidenced table row as one claim with columns (the field names), cells (the corresponding "
    "values), and an optional title, instead of text. Repeat the same title and columns on adjacent "
    "rows of the same table. Use single-line plain strings in the table; cite the evidence establishing "
    "each complete row, including its column meanings. Each row counts toward the claim budget. "
    "If separate rows would exceed the eight-claim budget, adjacent rows fully supported by the same "
    "Evidence IDs may share one Markdown table in a text claim with its headers. Keep different "
    "supporting Evidence groups separate; retain applicable procedures and exceptions. "
    "Use text for prose, procedures, and explicit plain-text or list requests. "
)

KNOWLEDGE_OVERVIEW_GUIDANCE = (
    "Address the original subject as a whole. Cover the planned overview_points when supported, "
    "using complementary facts from the retained Evidence. Attribute project or subsidiary details "
    "to their own scope. Keep plans distinct from established operations. Do not add dates, amounts, capacities, percentages "
    "or other numerical detail unless USER_QUESTION explicitly asks for it. "
    "When one complete Evidence sentence already supports a useful point, copy "
    "that sentence verbatim and cite only that minimal Evidence item; do not add "
    "related sources merely for breadth. "
)


def subject_label_is_bound(label: str, text: str, source_names: tuple[str | None, ...]) -> bool:
    """A document label binds its source without requiring repetition in every claim."""
    return label in text or bool(source_names) and all(name == label for name in source_names)


class _KnowledgeClaimBinding(ContractModel):
    evidence_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=32)
    risk_level: Literal["low", "high"] = "high"
    dimension_id: str | None = Field(default=None, max_length=40)
    subject_id: ContractId | None = None

    @model_validator(mode="after")
    def _closed(self):
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("knowledge claim requires unique Evidence IDs")
        return self


class KnowledgeAnswerClaim(_KnowledgeClaimBinding):
    text: str = Field(min_length=1, max_length=1800)

    @field_validator("text")
    @classmethod
    def _nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("knowledge claim requires non-empty text")
        return value


_TABLE_MARKUP = re.compile(
    r"[|\\\x00-\x1f\x7f-\x9f\u2028\u2029*`]|~~|(?<!\w)_(?=\S)|(?<=\S)_(?!\w)"
    r"|\]\s*[(\[]|</?[a-zA-Z][^<>]*>|<[^<>\s]+(?:@|:)[^<>]*>|<!--|&(?:#\w+|\w+);"
    r"|〔\d{1,3}〕|\$\$|\$(?=\S)[^$]*?\S\$"
)


def is_plain_knowledge_table_value(value: str) -> bool:
    """Only inline literals can be projected unchanged into a plain data table."""
    return (
        bool(value.strip())
        and not _TABLE_MARKUP.search(value)
        and not re.fullmatch(r":?-{3,}:?", value.strip())
    )


class KnowledgeTableRowClaim(_KnowledgeClaimBinding):
    """Input form for one independently verifiable row in an ordinary knowledge answer."""

    title: str | None = Field(default=None, max_length=512)
    columns: tuple[str, ...] = Field(min_length=2, max_length=256)
    cells: tuple[str, ...] = Field(min_length=2, max_length=256)

    @property
    def text(self) -> str:
        lines = [f"### {self.title.strip()}"] if self.title is not None else []
        for values in (self.columns, ("---",) * len(self.columns), self.cells):
            lines.append("| " + " | ".join(value.strip() for value in values) + " |")
        return "\n".join(lines)

    @model_validator(mode="after")
    def _row_shape(self):
        headers = {column.strip() for column in self.columns}
        if len(self.columns) != len(self.cells) or len(headers) != len(self.columns):
            raise ValueError("knowledge row requires matching cells and distinct column names")
        values = (
            (*self.columns, *self.cells)
            if self.title is None
            else (self.title, *self.columns, *self.cells)
        )
        if not all(is_plain_knowledge_table_value(value) for value in values):
            raise ValueError("knowledge table entries must be non-empty, single-line plain text")
        return self

    def to_text_claim(self) -> KnowledgeAnswerClaim:
        return KnowledgeAnswerClaim(
            text=self.text,
            evidence_ids=self.evidence_ids,
            risk_level=self.risk_level,
            subject_id=self.subject_id,
            dimension_id=self.dimension_id,
        )


class KnowledgeAnswerDraft(ContractModel):
    answer_kind: Literal["direct_answer", "clarification", "insufficient"]
    missing_conditions: tuple[str, ...] = Field(max_length=8)
    claims: tuple[KnowledgeAnswerClaim | KnowledgeTableRowClaim, ...] = Field(max_length=8)
    insufficient_reason: (
        Literal[
            "missing_fact", "conflicting_evidence", "time_unverified", "unresolved_subject", "other"
        ]
        | None
    ) = None

    @field_validator("claims")
    @classmethod
    def _normalize_rows(cls, claims):
        return tuple(
            claim.to_text_claim() if isinstance(claim, KnowledgeTableRowClaim) else claim
            for claim in claims
        )

    @model_validator(mode="after")
    def _closed(self):
        if self.insufficient_reason is not None and self.answer_kind != "insufficient":
            raise ValueError("only insufficient answers may give an insufficiency reason")
        if any(not value.strip() or len(value) > 128 for value in self.missing_conditions):
            raise ValueError("missing conditions must be short non-empty labels")
        if self.answer_kind == "clarification":
            if not self.missing_conditions or not self.claims:
                raise ValueError("clarification requires missing conditions and claims")
        elif self.missing_conditions or bool(self.claims) != (self.answer_kind == "direct_answer"):
            raise ValueError("answer kind must match its claims and missing conditions")
        return self


class KnowledgeGoalDraft(ContractModel):
    requirement_id: ContractId
    subject_id: ContractId | None = None
    answer: KnowledgeAnswerDraft
