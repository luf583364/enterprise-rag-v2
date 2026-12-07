"""Versioned, closed content profile carried by a verified attachment Claim.

The entire canonical value is verified, including titles and audience. Delivery
may format these fields but cannot supply missing business content.
"""

from __future__ import annotations

import json
from typing import Literal

from pydantic import Field, ValidationError, field_validator, model_validator

from app.domain.query_routing.query_envelope import ContractModel

ATTACHMENT_TEMPLATE_VERSION = "attachment-document.v2"
ATTACHMENT_OUTPUT_POLICY_VERSION = "attachment-demand-output.v1"
ATTACHMENT_EXACT_QUOTE_TITLE = "原文摘录"
ATTACHMENT_EXACT_OVERVIEW_TITLE = "已读原文提要"


class AttachmentOutlineItemV2(ContractModel):
    text: str = Field(min_length=1, max_length=1200)
    children: tuple[str, ...] = Field(default=(), max_length=16)

    @model_validator(mode="after")
    def _bounded_children(self):
        if not self.text.strip() or any(
            not value.strip() or len(value) > 1200 for value in self.children
        ):
            raise ValueError("outline items must be bounded nonempty text")
        return self


class AttachmentDocumentContentV2(ContractModel):
    schema_version: Literal["attachment-document.v2"] = ATTACHMENT_TEMPLATE_VERSION
    slot: Literal["conclusion", "overview", "finding", "recommendation"]
    title: str = Field(default="", max_length=120)
    body: str = Field(default="", max_length=1200)
    items: tuple[AttachmentOutlineItemV2, ...] = Field(default=(), max_length=16)
    note: str = Field(default="", max_length=1200)
    audience: str = Field(default="", max_length=40,
        description='Only for slot=recommendation. For conclusion, overview and finding omit this field or use an empty string; do not add a reader/audience to those slots.')

    @field_validator("items", mode="before")
    @classmethod
    def _plain_items(cls, values):
        if not isinstance(values, (list, tuple)):
            raise ValueError("items must be a list")
        return [{"text": value} if isinstance(value, str) else value for value in values]

    @model_validator(mode="after")
    def _closed_shape(self):
        if not self.body.strip() and not self.items:
            raise ValueError("document content cannot be empty")
        if self.slot == "recommendation":
            if (
                not self.audience.strip()
                or not self.body.strip()
                or self.items
                or self.title
                or self.note
            ):
                raise ValueError("one recommendation contains one step and one audience")
            if "\n" in self.body:
                raise ValueError("recommendation steps must be proposed separately")
        elif self.audience:
            raise ValueError("only recommendations have an audience")
        if self.slot == "conclusion" and (self.items or self.title or self.note):
            raise ValueError("conclusion is a single paragraph")
        if self.slot == "finding" and not self.title.strip():
            raise ValueError("a finding requires a topic title")
        return self

    @property
    def claim_text(self) -> str:
        return json.dumps(
            self.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )


def document_content(text: str) -> AttachmentDocumentContentV2 | None:
    if not text.startswith("{"):
        return None
    try:
        return AttachmentDocumentContentV2.model_validate_json(text)
    except (ValidationError, ValueError):
        return None
