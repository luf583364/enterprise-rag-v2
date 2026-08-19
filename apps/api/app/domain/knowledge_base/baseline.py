"""Typed, payload-free plans for importing a verified legacy content baseline."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.knowledge_base.documents import (
    DocumentId,
    KnowledgeBaseId,
    MAX_DOCUMENTS_PER_KNOWLEDGE_BASE,
)
from app.domain.knowledge_base.errors import KnowledgeBaseReleaseError
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr


class KnowledgeBaseBaselineError(KnowledgeBaseReleaseError):
    """Stable, payload-free failure raised before an unsafe baseline write."""


class BaselineImportItemV1(ContractModel):
    schema_version: Literal["knowledge-base-baseline-item.v1"] = "knowledge-base-baseline-item.v1"
    job_id: ContractId
    document_id: DocumentId
    display_name: NonEmptyStr = Field(max_length=512)
    media_type: NonEmptyStr = Field(max_length=128)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    byte_size: int = Field(ge=0, le=1_073_741_824)
    source_updated_at: datetime
    enabled: Literal[True] = True

    @field_validator("source_updated_at")
    @classmethod
    def _source_time_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("source_updated_at must be timezone-aware")
        return value

    @property
    def revision_id(self) -> str:
        return f"baseline-revision-{canonical_sha256(self)[:48]}"


class BaselineImportPlanV1(ContractModel):
    schema_version: Literal["knowledge-base-baseline-import-plan.v1"] = (
        "knowledge-base-baseline-import-plan.v1"
    )
    kb_id: KnowledgeBaseId
    expected_kb_row_version: int = Field(ge=0)
    inspected_at: datetime
    items: tuple[BaselineImportItemV1, ...] = Field(
        min_length=1,
        max_length=MAX_DOCUMENTS_PER_KNOWLEDGE_BASE,
    )

    @field_validator("inspected_at")
    @classmethod
    def _inspection_time_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("inspected_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _items_are_canonical(self) -> "BaselineImportPlanV1":
        document_ids = tuple(item.document_id for item in self.items)
        job_ids = tuple(item.job_id for item in self.items)
        if document_ids != tuple(sorted(set(document_ids))):
            raise ValueError("baseline documents must be sorted and unique")
        if len(job_ids) != len(set(job_ids)):
            raise ValueError("baseline job IDs must be unique")
        return self

    @property
    def plan_hash(self) -> str:
        # ``inspected_at`` is observational metadata. Excluding it lets a fresh
        # read of unchanged source state reproduce the same apply token.
        return canonical_sha256(
            {
                "schema_version": self.schema_version,
                "kb_id": self.kb_id,
                "expected_kb_row_version": self.expected_kb_row_version,
                "items": [item.model_dump(mode="json") for item in self.items],
            }
        )

    @property
    def content_version_id(self) -> str:
        return f"baseline-content-{self.plan_hash[:48]}"
