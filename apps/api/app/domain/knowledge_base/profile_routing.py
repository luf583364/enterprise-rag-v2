"""Safe semantic-routing contracts derived only from approved KB profiles."""

from __future__ import annotations

import json
from typing import Literal

from pydantic import Field, field_validator

from app.domain.knowledge_base.releases import (
    KnowledgeBaseId,
    KnowledgeBaseProfileVersion,
    ProfileTerm,
)
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr


class KnowledgeBaseProfileRoutingDocument(ContractModel):
    """The complete allowlist for one semantic-routing index document."""

    schema_version: Literal["knowledge-base-profile-routing-document.v1"] = (
        "knowledge-base-profile-routing-document.v1"
    )
    kb_id: KnowledgeBaseId
    profile_version_id: ContractId
    profile_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    name: NonEmptyStr = Field(max_length=256)
    description: NonEmptyStr = Field(max_length=4_000)
    routing_terms: tuple[ProfileTerm, ...] = Field(default_factory=tuple, max_length=64)
    business_domains: tuple[ProfileTerm, ...] = Field(default_factory=tuple, max_length=32)
    entity_types: tuple[ProfileTerm, ...] = Field(default_factory=tuple, max_length=32)

    @field_validator("routing_terms", "business_domains", "entity_types")
    @classmethod
    def _set_fields_are_sorted_unique(
        cls,
        value: tuple[str, ...],
        info: object,
    ) -> tuple[str, ...]:
        if value != tuple(sorted(set(value))):
            raise ValueError(
                f"{getattr(info, 'field_name', 'profile field')} must be sorted and unique"
            )
        return value


class KnowledgeBaseProfileMatch(ContractModel):
    """One safe semantic match; no physical index reference is answer-facing."""

    schema_version: Literal["knowledge-base-profile-match.v1"] = "knowledge-base-profile-match.v1"
    kb_id: KnowledgeBaseId
    profile_version_id: ContractId
    profile_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    name: NonEmptyStr = Field(max_length=256)
    description: NonEmptyStr = Field(max_length=4_000)
    routing_terms: tuple[ProfileTerm, ...] = Field(default_factory=tuple, max_length=64)
    business_domains: tuple[ProfileTerm, ...] = Field(default_factory=tuple, max_length=32)
    entity_types: tuple[ProfileTerm, ...] = Field(default_factory=tuple, max_length=32)
    similarity_score: float = Field(ge=-1.0, le=1.0)

    @field_validator("routing_terms", "business_domains", "entity_types")
    @classmethod
    def _set_fields_are_sorted_unique(
        cls,
        value: tuple[str, ...],
        info: object,
    ) -> tuple[str, ...]:
        if value != tuple(sorted(set(value))):
            raise ValueError(
                f"{getattr(info, 'field_name', 'profile field')} must be sorted and unique"
            )
        return value

    @classmethod
    def from_document(
        cls,
        document: KnowledgeBaseProfileRoutingDocument,
        *,
        similarity_score: float,
    ) -> "KnowledgeBaseProfileMatch":
        return cls(
            kb_id=document.kb_id,
            profile_version_id=document.profile_version_id,
            profile_hash=document.profile_hash,
            name=document.name,
            description=document.description,
            routing_terms=document.routing_terms,
            business_domains=document.business_domains,
            entity_types=document.entity_types,
            similarity_score=similarity_score,
        )


def build_profile_routing_document(
    profile: KnowledgeBaseProfileVersion,
) -> KnowledgeBaseProfileRoutingDocument:
    """Project an approved version to the fixed semantic-routing allowlist."""

    if not isinstance(profile, KnowledgeBaseProfileVersion) or not profile.approved_by.strip():
        raise ValueError("PROFILE_VERSION_NOT_APPROVED")
    return KnowledgeBaseProfileRoutingDocument(
        kb_id=profile.kb_id,
        profile_version_id=profile.profile_version_id,
        profile_hash=profile.profile_hash,
        name=profile.name,
        description=profile.description,
        routing_terms=profile.routing_terms,
        business_domains=profile.business_domains,
        entity_types=profile.entity_types,
    )


def canonical_profile_text(document: KnowledgeBaseProfileRoutingDocument) -> str:
    """Serialize profile data deterministically, without prompt instructions."""

    payload = document.model_dump(mode="json", exclude={"schema_version"})
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
