"""Unverified knowledge candidates submitted by a model, never delivery authority."""

import re
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.query_routing.query_envelope import ContractId, ContractModel


KNOWLEDGE_BOUNDARY_GUIDANCE = (
    "Check source requirements against cited text, not topic similarity. Check units, exceptions, polarity and bounds. "
    "By default 以上/以下 include equality, 超过/不满 exclude it. Excerpt gaps do not prove absence. "
)

PAIRED_FIELDS_GUIDANCE = KNOWLEDGE_BOUNDARY_GUIDANCE + (
    "两份资料共同回答一个分项问题。先区分所问对象、字段和关系，每个有据的值写一条简短事实。"
    "各条都填写本任务的 subject_id 和自己的 evidence_ids，只写此来源直接支持的答案。"
    "不同对象分别取值时，每条写清对象全名、所问字段及值。仅在要求每份文件都给出同一字段时才逐份列值。"
    "所问关系在有明确依据的那份中单独陈述一次，写全双方和关系，禁止从共同出现推断。"
    "仅有片段。省略旁支背景、其他相似对象、跨来源重复以及任何关于本文件未记载什么的断言。"
    "不得隐去矛盾。有实质依据但只覆盖部分字段时只提交已支持的事实，完全无依据的任务返回 insufficient。"
)

KNOWLEDGE_READING_GUIDANCE = KNOWLEDGE_BOUNDARY_GUIDANCE + (
    "Separate independent facts. Cite exact evidence_ids for each. Keep conditions with outcomes. "
    "For a concrete case give only the applicable result after exceptions. Label general rules separately. "
    "Silence in excerpts cannot establish document-wide absence. "
    "If asked about a relationship independently supported for every subject, end each draft "
    "with the identical standalone claim naming all parties and the relation once, with a short "
    "### heading in the user's language and one line. Cite each task's own IDs. Omit inverse repeats. "
    "Lead with the user's practical question. For multiple topics, group adjacent claims under "
    "one short ### heading per topic in the user's language. Use text for prose, procedures and "
    "explicit plain text or list requests. Preserve procedure order, bullet unnumbered steps, "
    "and put exceptions beside their rules. "
    "For comparable categories, values or units, submit one claim per row with columns (field names), "
    "cells (values) and optional title instead of text. Keep titles and columns identical on adjacent rows "
    "of one table. Use plain single-line strings. Cite support for the full row including column meanings. "
    "Only if rows would exceed eight claims, combine adjacent rows fully supported by identical evidence IDs "
    "into a Markdown table with headers in one text claim. Keep evidence groups separate. "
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
