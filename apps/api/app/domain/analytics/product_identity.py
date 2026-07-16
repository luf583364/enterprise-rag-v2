"""Governed product identity contracts for analytics-to-knowledge joins."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

ProductIdentityStatus = Literal["draft", "owner_confirmed", "enabled"]


def normalize_product_token(value: str) -> str:
    """Normalize for exact token matching without introducing fuzzy semantics."""

    return re.sub(r"[\s\-_（）()]+", "", str(value or "")).casefold()


class ProductIdentity(BaseModel):
    product_master_id: str = Field(min_length=1, max_length=128)
    source_product_ids: list[str] = Field(min_length=1)
    canonical_name: str = Field(min_length=1, max_length=256)
    aliases: list[str] = Field(default_factory=list)
    product_series: str | None = Field(default=None, max_length=256)
    kb_id: str = Field(min_length=1, max_length=128)
    status: ProductIdentityStatus = "draft"
    version: str = Field(min_length=1, max_length=64)

    @field_validator("product_master_id", "canonical_name", "kb_id", "version")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("product identity values must not be blank")
        return cleaned

    @field_validator("source_product_ids", "aliases")
    @classmethod
    def _unique_tokens(cls, value: list[str]) -> list[str]:
        cleaned = [item.strip() for item in value if item.strip()]
        normalized = [normalize_product_token(item) for item in cleaned]
        if len(normalized) != len(set(normalized)):
            raise ValueError("product identity tokens must be unique")
        return cleaned

    @model_validator(mode="after")
    def _identity_tokens_do_not_collide(self) -> ProductIdentity:
        tokens = [self.canonical_name, *self.aliases]
        normalized = [normalize_product_token(item) for item in tokens]
        if len(normalized) != len(set(normalized)):
            raise ValueError("canonical_name and aliases must be unique")
        return self

    @property
    def enabled(self) -> bool:
        return self.status == "enabled"

    @property
    def mention_tokens(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((self.canonical_name, *self.aliases)))

    def matches_source_id(self, value: str) -> bool:
        normalized = normalize_product_token(value)
        return any(normalize_product_token(item) == normalized for item in self.source_product_ids)

    def is_mentioned_in(self, text: str) -> bool:
        normalized_text = normalize_product_token(text)
        return any(
            normalize_product_token(token) in normalized_text
            for token in self.mention_tokens
            if normalize_product_token(token)
        )
