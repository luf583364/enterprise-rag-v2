"""Public administration DTOs for ``entity-registry.v1``.

The wire contract deliberately contains logical identifiers only. Physical
database topology, SQL and credentials are not accepted or returned here.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.domain.entity_registry.models import EntityAlias, EntitySourceBinding
from app.domain.entity_registry.associations import AssociationDefinition, AssociationDraft


class _StrictWireModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CreateEntityRequest(_StrictWireModel):
    entity_id: str = Field(min_length=1, max_length=80)
    canonical_name: str = Field(min_length=1, max_length=128)
    entity_type: str = Field(min_length=1, max_length=80)
    aliases: tuple[EntityAlias, ...] = Field(max_length=64)
    source_bindings: tuple[EntitySourceBinding, ...] = Field(max_length=32)
    enabled: bool


class UpdateEntityRequest(_StrictWireModel):
    revision: int = Field(ge=1)
    canonical_name: str = Field(min_length=1, max_length=128)
    entity_type: str = Field(min_length=1, max_length=80)
    aliases: tuple[EntityAlias, ...] = Field(max_length=64)
    source_bindings: tuple[EntitySourceBinding, ...] = Field(max_length=32)
    enabled: bool


_EntityId = Annotated[str, Field(min_length=1, max_length=80)]
_Revision = Annotated[int, Field(ge=1)]


class PublishEntityRegistryRequest(_StrictWireModel):
    idempotency_key: str = Field(min_length=1, max_length=128)
    expected_draft_revisions: dict[_EntityId, _Revision] = Field(max_length=5_000)
    expected_active_release_id: str | None = Field(min_length=1, max_length=128)
    expected_association_revisions: dict[_EntityId, _Revision] = Field(
        default_factory=dict, max_length=5000
    )


class SaveAssociationRequest(_StrictWireModel):
    definition: AssociationDefinition
    expected_revision: int | None = Field(default=None, ge=1)


class ActivateEntityRegistryReleaseRequest(_StrictWireModel):
    expected_active_release_id: str | None = Field(min_length=1, max_length=128)
    reason: str = Field(min_length=1, max_length=256)


class EntityDraftResponse(_StrictWireModel):
    entity_id: str
    revision: int
    canonical_name: str
    entity_type: str
    aliases: tuple[EntityAlias, ...]
    source_bindings: tuple[EntitySourceBinding, ...]
    enabled: bool
    created_at: datetime
    updated_at: datetime


class EntityRegistryBindingOptionResponse(_StrictWireModel):
    """A safe, reviewed source/field choice for the administration UI."""

    source_id: str
    logical_field_ref: str
    display_name: str


class EntityRegistryBindingSourceResponse(_StrictWireModel):
    """An enabled system source and its entity-binding availability."""

    source_id: str
    display_name: str
    source_type: str
    binding_enabled: bool


class EntityRegistryValidationIssueResponse(_StrictWireModel):
    code: str
    path: str
    message: str


class EntityRegistryValidationResponse(_StrictWireModel):
    valid: bool
    blocking_issues: tuple[EntityRegistryValidationIssueResponse, ...]
    warnings: tuple[EntityRegistryValidationIssueResponse, ...]


class EntityRegistryReleaseResponse(_StrictWireModel):
    release_id: str
    release_version: int
    content_sha256: str
    entity_content_version: str
    entities: tuple[EntityDraftResponse, ...]
    associations: tuple[AssociationDraft, ...] = ()
    published_at: datetime
    published_by: str
    change_summary: str


class EntityRegistryRuntimeStateResponse(_StrictWireModel):
    active_release_id: str | None
    active_release_version: int | None
    entity_content_version: str | None
    updated_at: datetime


class EntityRegistryPublicationPreviewResponse(_StrictWireModel):
    validation: EntityRegistryValidationResponse
    active_release_id: str | None
    active_release_version: int | None
    added_entity_ids: tuple[str, ...]
    changed_entity_ids: tuple[str, ...]
    removed_entity_ids: tuple[str, ...]
    changed_association_ids: tuple[str, ...] = ()
    association_revisions: dict[_EntityId, _Revision] = Field(
        default_factory=dict, max_length=5_000
    )


class EntityRegistryOverviewResponse(_StrictWireModel):
    runtime_state: EntityRegistryRuntimeStateResponse | None
    preview: EntityRegistryPublicationPreviewResponse


class PublishEntityRegistryResponse(_StrictWireModel):
    release: EntityRegistryReleaseResponse
    runtime_state: EntityRegistryRuntimeStateResponse
    idempotent_replay: bool
