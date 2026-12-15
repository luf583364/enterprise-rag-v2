"""Immutable publication review of document business effective dates."""

from datetime import date, datetime
from calendar import monthrange
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

ValidityTerm = Literal["one_year", "two_years", "permanent"]


class DocumentBusinessDateReviewV1(ContractModel):
    document_id: ContractId
    revision_id: ContractId
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    effective_date: date
    reviewed_by: ContractId
    reviewed_at: datetime

    @field_validator("reviewed_at")
    @classmethod
    def _aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("reviewed_at must be timezone-aware")
        return value


class ReleaseBusinessDateReviewV1(ContractModel):
    """Sidecar bound to a core Release; absent entries mean unknown dates."""

    schema_version: Literal["release-business-date-review.v1"] = "release-business-date-review.v1"
    kb_id: ContractId
    release_id: ContractId
    release_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    content_version_id: ContractId
    content_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    entries: tuple[DocumentBusinessDateReviewV1, ...] = Field(min_length=1, max_length=1_000)

    @model_validator(mode="after")
    def _sorted_unique(self) -> "ReleaseBusinessDateReviewV1":
        ids = tuple(item.document_id for item in self.entries)
        if ids != tuple(sorted(set(ids))):
            raise ValueError("review entries must be sorted and unique by document_id")
        return self

    @property
    def review_hash(self) -> str:
        return canonical_sha256(self)


class DocumentTopicReviewV1(ContractModel):
    document_id: ContractId
    revision_id: ContractId
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    topics: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=32)
    reviewed_by: ContractId
    reviewed_at: datetime

    @field_validator("topics")
    @classmethod
    def _topics_sorted_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != tuple(sorted(set(value))) or any(
            len(item) > 128 or item != item.strip() for item in value
        ):
            raise ValueError("reviewed topics must be sorted, unique, and bounded")
        return value

    @field_validator("reviewed_at")
    @classmethod
    def _aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("reviewed_at must be timezone-aware")
        return value


class ReleaseDocumentReviewV2(ContractModel):
    """Add reviewed topic ownership without changing core Release semantics."""

    schema_version: Literal["release-document-review.v2"] = "release-document-review.v2"
    kb_id: ContractId
    release_id: ContractId
    release_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    content_version_id: ContractId
    content_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    entries: tuple[DocumentBusinessDateReviewV1, ...] = Field(default=(), max_length=1_000)
    topic_entries: tuple[DocumentTopicReviewV1, ...] = Field(default=(), max_length=1_000)

    @model_validator(mode="after")
    def _closed(self) -> "ReleaseDocumentReviewV2":
        if not self.entries and not self.topic_entries:
            raise ValueError("publication review must contain dates or topics")
        for entries in (self.entries, self.topic_entries):
            ids = tuple(item.document_id for item in entries)
            if ids != tuple(sorted(set(ids))):
                raise ValueError("review entries must be sorted and unique by document_id")
        return self

    @property
    def review_hash(self) -> str:
        return canonical_sha256(self)


class ReleaseDocumentReviewV3(ReleaseDocumentReviewV2):
    """Bind an explicitly selected duration to the same sealed revision as its start date."""

    schema_version: Literal["release-document-review.v3"] = "release-document-review.v3"
    validity_terms: dict[ContractId, ValidityTerm] = Field(min_length=1, max_length=1_000)

    @model_validator(mode="after")
    def _terms_have_dates(self):
        if self.validity_terms.keys() - {item.document_id for item in self.entries}:
            raise ValueError("validity term requires a reviewed start date")
        return self

    def in_validity_window(self, item: DocumentBusinessDateReviewV1, today: date) -> bool:
        term = self.validity_terms.get(item.document_id)
        if term is None:
            return True  # Legacy start-date-only review.
        start = item.effective_date
        if today < start:
            return False
        if term == "permanent":
            return True
        year = start.year + (1 if term == "one_year" else 2)
        if year > date.max.year:
            return True
        anniversary = date(year, start.month, min(start.day, monthrange(year, start.month)[1]))
        return today < anniversary
