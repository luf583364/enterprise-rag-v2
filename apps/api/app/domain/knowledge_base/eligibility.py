"""Request-local runnable knowledge-base and retrieval-target contracts."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator

from app.domain.query_routing.query_envelope import ContractModel, NonEmptyStr

MAX_RETRIEVAL_TARGETS = 10


def includes_deleted_documents(
    tombstoned_manifest_documents: tuple[str, ...], *, document_ids: tuple[str, ...] = ()
) -> bool:
    """An empty document scope means the entire enabled release manifest."""
    return bool(tombstoned_manifest_documents) and (
        not document_ids or not set(tombstoned_manifest_documents).isdisjoint(document_ids)
    )


KnowledgeBaseEligibilityExclusionReason = Literal[
    "NOT_FOUND",
    "DELETED",
    "NOT_CONFIRMED",
    "EMERGENCY",
    "NO_ACTIVE_RELEASE",
    "RELEASE_NOT_READY",
    "RELEASE_CONTAINS_DELETED_DOCUMENTS",
    "ARTIFACT_NOT_REOPENABLE",
]


class KnowledgeBaseEligibilityExclusion(ContractModel):
    """Server-private reason for excluding one already-authorized KB."""

    kb_id: NonEmptyStr = Field(max_length=64)
    reason_code: KnowledgeBaseEligibilityExclusionReason


class EligibleKnowledgeBaseSet(ContractModel):
    """Runnable subset of one exact ScopeGrant; this is not an authority."""

    scope_grant_id: NonEmptyStr = Field(max_length=256)
    scope_grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    knowledge_base_ids: tuple[NonEmptyStr, ...] = Field(default_factory=tuple)
    exclusions: tuple[KnowledgeBaseEligibilityExclusion, ...] = Field(default_factory=tuple)

    @field_validator("knowledge_base_ids")
    @classmethod
    def _ids_are_sorted_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != tuple(sorted(set(value))):
            raise ValueError("eligible knowledge base ids must be sorted and unique")
        return value

    @field_validator("exclusions")
    @classmethod
    def _exclusions_are_sorted_unique(
        cls,
        value: tuple[KnowledgeBaseEligibilityExclusion, ...],
    ) -> tuple[KnowledgeBaseEligibilityExclusion, ...]:
        ids = tuple(item.kb_id for item in value)
        if ids != tuple(sorted(set(ids))):
            raise ValueError("eligibility exclusions must be sorted and unique")
        return value


class KnowledgeBaseRetrievalTargets(ContractModel):
    """Exact KB set that the current request will pin and later retrieve."""

    knowledge_base_ids: tuple[NonEmptyStr, ...] = Field(
        default_factory=tuple, max_length=MAX_RETRIEVAL_TARGETS
    )

    @field_validator("knowledge_base_ids")
    @classmethod
    def _ids_are_sorted_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != tuple(sorted(set(value))):
            raise ValueError("retrieval target ids must be sorted and unique")
        return value
