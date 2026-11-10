"""Strict, provider-neutral Entity Registry v1 domain models."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator
from app.domain.entity_registry.associations import AssociationDraft

_MAX_ENTITIES = 5_000
_MAX_ALIASES_PER_ENTITY = 64
_MAX_BINDINGS_PER_ENTITY = 32


class EntityAlias(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    value: str = Field(min_length=1, max_length=128)


class EntitySourceBinding(BaseModel):
    """A logical, approved binding; never a physical query expression."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    source_id: str = Field(min_length=1, max_length=80)
    logical_field_ref: str = Field(min_length=1, max_length=160)
    match_value: str = Field(min_length=1, max_length=256)


class EntityDraft(BaseModel):
    """One mutable entity draft projected into domain validation."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    entity_id: str = Field(min_length=1, max_length=80)
    revision: int = Field(ge=1)
    canonical_name: str = Field(min_length=1, max_length=128)
    entity_type: str = Field(min_length=1, max_length=80)
    aliases: tuple[EntityAlias, ...] = Field(max_length=_MAX_ALIASES_PER_ENTITY)
    source_bindings: tuple[EntitySourceBinding, ...] = Field(max_length=_MAX_BINDINGS_PER_ENTITY)
    enabled: bool
    created_at: str = Field(min_length=1, max_length=64)
    updated_at: str = Field(min_length=1, max_length=64)


class EntityRegistrySnapshot(BaseModel):
    """The pure, candidate publication snapshot; caller owns persistence."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    entities: tuple[EntityDraft, ...] = Field(max_length=_MAX_ENTITIES)
    associations: tuple[AssociationDraft, ...] = Field(default=(), max_length=5000)


class EntityRegistryValidationIssue(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str = Field(min_length=1, max_length=96)
    path: str = Field(min_length=1, max_length=256)
    message: str = Field(min_length=1, max_length=256)


class EntityRegistryValidationResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    valid: bool
    blocking_issues: tuple[EntityRegistryValidationIssue, ...] = Field(default_factory=tuple)
    warnings: tuple[EntityRegistryValidationIssue, ...] = Field(default_factory=tuple)

    @model_validator(mode="after")
    def _valid_matches_blocking_issues(self) -> "EntityRegistryValidationResult":
        if self.valid != (not self.blocking_issues):
            raise ValueError("valid must equal the absence of blocking issues")
        return self


class EntityMatch(BaseModel):
    """A deterministic match against one approved, published entity."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    entity_id: str
    display_name: str
    entity_type: str
    matched_alias: str
