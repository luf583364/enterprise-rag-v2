"""Governed product identity contracts for analytics-to-knowledge joins."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ProductIdentityStatus = Literal["draft", "owner_confirmed", "enabled"]


def normalize_product_token(value: str) -> str:
    """Normalize for exact token matching without introducing fuzzy semantics."""

    return re.sub(r"[\s\-_（）()]+", "", str(value or "")).casefold()


def product_tokens_mentioned(tokens: tuple[str, ...], text: str) -> bool:
    normalized_text = normalize_product_token(text)
    return any(token and token in normalized_text for token in map(normalize_product_token, tokens))


class ProductSectionBinding(BaseModel):
    """Owner-approved spans of one published revision, for multi-product manuals."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    document_id: str = Field(min_length=1)
    revision_id: str = Field(min_length=1)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    release_id: str = Field(min_length=1)
    source_spans: tuple[str, ...] = Field(min_length=1, max_length=500)

    @field_validator("source_spans")
    @classmethod
    def unique_spans(cls, values):
        if any(not value.strip() for value in values) or len(values) != len(set(values)):
            raise ValueError("product section spans must be nonblank and unique")
        return values


class ProductContentScope(ProductSectionBinding):
    kb_id: str = Field(min_length=1, max_length=128)


class ProductIdentity(BaseModel):
    product_master_id: str = Field(min_length=1, max_length=128)
    source_product_ids: list[str] = Field(min_length=1)
    canonical_name: str = Field(min_length=1, max_length=256)
    aliases: list[str] = Field(default_factory=list)
    product_series: str | None = Field(default=None, max_length=256)
    kb_id: str = Field(min_length=1, max_length=128)
    status: ProductIdentityStatus = "draft"
    version: str = Field(min_length=1, max_length=64)
    section_binding: ProductSectionBinding | None = None
    content_scopes: tuple[ProductContentScope, ...] = Field(default=(), max_length=32)

    @field_validator("product_master_id", "canonical_name", "kb_id", "version")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("product identity values must not be blank")
        return cleaned

    @field_validator("source_product_ids")
    @classmethod
    def _unique_source_ids(cls, values: list[str]) -> list[str]:
        if any(not value.strip() for value in values) or len(values) != len(set(values)):
            raise ValueError("source product identifiers must be nonblank and unique")
        return values

    @field_validator("aliases")
    @classmethod
    def _unique_tokens(cls, value: list[str]) -> list[str]:
        cleaned = [item.strip() for item in value if item.strip()]
        normalized = [normalize_product_token(item) for item in cleaned]
        if len(normalized) != len(set(normalized)):
            raise ValueError("product identity tokens must be unique")
        return cleaned

    @model_validator(mode="after")
    def _identity_tokens_do_not_collide(self) -> ProductIdentity:
        if self.content_scopes:
            if self.section_binding is not None:
                raise ValueError("legacy section binding and content scopes are exclusive")
            keys = [(scope.kb_id, scope.document_id) for scope in self.content_scopes]
            if len(keys) != len(set(keys)) or self.kb_id not in self.knowledge_base_ids:
                raise ValueError("content scopes must be unique and include the primary KB")
        tokens = [self.canonical_name, *self.aliases]
        normalized = [normalize_product_token(item) for item in tokens]
        if len(normalized) != len(set(normalized)):
            raise ValueError("canonical_name and aliases must be unique")
        return self

    @property
    def enabled(self) -> bool:
        return self.status == "enabled"

    @property
    def knowledge_base_ids(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(scope.kb_id for scope in self.content_scopes)) or (self.kb_id,)

    @property
    def sections(self) -> tuple[ProductContentScope, ...]:
        if self.content_scopes:
            return self.content_scopes
        if self.section_binding is not None:
            return (ProductContentScope(kb_id=self.kb_id, **self.section_binding.model_dump()),)
        return ()

    @property
    def mention_tokens(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((self.canonical_name, *self.aliases)))

    def matches_source_id(self, value: str) -> bool:
        return value in self.source_product_ids

    def is_mentioned_in(self, text: str) -> bool:
        return product_tokens_mentioned(self.mention_tokens, text)
