"""Versioned association definitions shared by administration and execution."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.entity_registry.relations import ResultRelationV1
from app.domain.query_routing.hashing import canonical_sha256


class DocumentEntityScope(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    entity_id: str = Field(min_length=1, max_length=80)
    kb_id: str = Field(min_length=1, max_length=128)
    document_id: str = Field(min_length=1, max_length=128)
    revision_id: str = Field(min_length=1, max_length=128)
    release_id: str = Field(min_length=1, max_length=128)
    content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_spans: tuple[str, ...] = Field(min_length=1, max_length=500)
    heading: str = Field(min_length=1, max_length=256)

    @model_validator(mode="after")
    def exact_spans(self):
        if len(set(self.source_spans)) != len(self.source_spans) or any(
            not span.strip() or len(span) > 256 for span in self.source_spans
        ):
            raise ValueError("ASSOCIATION_INVALID_CONTENT_SCOPE")
        return self


class AssociationDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    association_id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_.:-]+$")
    display_name: str = Field(min_length=1, max_length=160)
    state: Literal["candidate", "confirmed", "disabled"] = "candidate"
    basis: str = Field(min_length=1, max_length=1000)
    result_relation: ResultRelationV1 | None = None
    document_scope: DocumentEntityScope | None = None
    source_versions: dict[str, str] = Field(min_length=1, max_length=16)
    valid_from: date | None = None
    valid_until: date | None = None

    @model_validator(mode="after")
    def shape(self):
        if (self.result_relation is None) == (self.document_scope is None):
            raise ValueError("ASSOCIATION_REQUIRES_EXACTLY_ONE_KIND")
        if any(
            not key.strip() or not value.strip() or max(len(key), len(value)) > 256
            for key, value in self.source_versions.items()
        ):
            raise ValueError("ASSOCIATION_SOURCE_VERSION_REQUIRED")
        if self.valid_from and self.valid_until and self.valid_from >= self.valid_until:
            raise ValueError("ASSOCIATION_INVALID_VALIDITY")
        return self

    @property
    def content_hash(self):
        return canonical_sha256(self)

    def is_current(self, source_versions: dict[str, str], *, at: date) -> bool:
        return (
            self.state == "confirmed"
            and (self.valid_from is None or self.valid_from <= at)
            and (self.valid_until is None or at < self.valid_until)
            and all(
                source_versions.get(key) == value for key, value in self.source_versions.items()
            )
        )


class AssociationDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    definition: AssociationDefinition
    revision: int = Field(ge=1)
    updated_at: str
    updated_by: str
