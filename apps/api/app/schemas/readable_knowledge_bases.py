"""Safe HTTP projection for the current user's accessible knowledge bases."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.application.knowledge_base.readable_knowledge_base_service import (
    ReadableKnowledgeBaseCatalog,
)


class ReadableKnowledgeBaseResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kb_id: str
    name: str
    description: str
    business_domains: tuple[str, ...]
    entity_types: tuple[str, ...]
    active_release_id: str
    release_ready_at: datetime
    published_document_count: int
    grant_sources: tuple[Literal["organization", "department", "direct_user"], ...]


class ReadableKnowledgeBaseCatalogResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["readable-knowledge-base-catalog.v1"] = (
        "readable-knowledge-base-catalog.v1"
    )
    authorization_revision: int
    evaluated_at: datetime
    authorization_revalidate_at: datetime | None
    catalog_visibility: Literal["granted", "platform_manager"]
    knowledge_bases: tuple[ReadableKnowledgeBaseResponse, ...]
    unavailable_count: int

    @classmethod
    def from_domain(
        cls,
        value: ReadableKnowledgeBaseCatalog,
    ) -> "ReadableKnowledgeBaseCatalogResponse":
        return cls(
            authorization_revision=value.authorization_revision,
            evaluated_at=value.evaluated_at,
            authorization_revalidate_at=value.authorization_revalidate_at,
            catalog_visibility=value.catalog_visibility,
            knowledge_bases=tuple(
                ReadableKnowledgeBaseResponse(
                    kb_id=item.kb_id,
                    name=item.name,
                    description=item.description,
                    business_domains=item.business_domains,
                    entity_types=item.entity_types,
                    active_release_id=item.active_release_id,
                    release_ready_at=item.release_ready_at,
                    published_document_count=item.published_document_count,
                    grant_sources=item.grant_sources,
                )
                for item in value.knowledge_bases
            ),
            unavailable_count=value.unavailable_count,
        )
