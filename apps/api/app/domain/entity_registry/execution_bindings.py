"""Provider-neutral entity filters for the Execution extension boundary.

The resolver consumes only an immutable published registry snapshot plus the
already-authorized execution scope.  It never reads a connector, constructs
SQL, or accepts a physical field expression from a model/client.
"""

from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain.entity_registry.models import EntityRegistrySnapshot
from app.domain.entity_registry.ports import ApprovedEntityRegistryFields
from app.domain.query_routing.query_envelope import ContractId, NonEmptyStr


class GovernedEntityFilter(BaseModel):
    """One logical equality filter approved for a future connector adapter."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    entity_id: ContractId
    source_id: ContractId
    logical_field_ref: NonEmptyStr
    match_value: NonEmptyStr


class EntityExecutionBindingRequest(BaseModel):
    """Request-scoped facts projected from an authorized Execution binding."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source_binding_version: NonEmptyStr
    requested_source_ids: tuple[ContractId, ...] = Field(max_length=64)
    requested_entity_ids: tuple[ContractId, ...] = Field(max_length=128)
    authorized_entity_ids: tuple[ContractId, ...] = Field(max_length=128)
    authorized_source_ids: tuple[ContractId, ...] = Field(max_length=64)

    @field_validator(
        "requested_source_ids",
        "requested_entity_ids",
        "authorized_entity_ids",
        "authorized_source_ids",
    )
    @classmethod
    def _sets_are_sorted_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != tuple(sorted(set(value))):
            raise ValueError("entity execution scope fields must be sorted and unique")
        return value


class EntityExecutionBindingResolution(BaseModel):
    """Successful, complete logical filter set for all requested entities."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source_binding_version: NonEmptyStr
    filters: tuple[GovernedEntityFilter, ...] = Field(max_length=4096)

    @field_validator("filters")
    @classmethod
    def _filters_are_sorted_unique(
        cls,
        value: tuple[GovernedEntityFilter, ...],
    ) -> tuple[GovernedEntityFilter, ...]:
        keys = tuple(
            (item.entity_id, item.source_id, item.logical_field_ref, item.match_value)
            for item in value
        )
        if keys != tuple(sorted(set(keys))):
            raise ValueError("governed entity filters must be sorted and unique")
        return value


class VersionedEntityBindingSnapshot(BaseModel):
    """Immutable published entity bindings tied to the full runtime version."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source_binding_version: NonEmptyStr
    registry: EntityRegistrySnapshot


class EntityExecutionBindingUnavailable(PermissionError):
    """Stable fail-closed outcome raised before any connector invocation."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class EntityExecutionBindingPort(Protocol):
    """Execution extension point implemented without a database dependency."""

    def resolve(
        self,
        request: EntityExecutionBindingRequest,
        snapshot: VersionedEntityBindingSnapshot,
    ) -> EntityExecutionBindingResolution:
        """Resolve complete logical filters or fail closed."""


class PublishedEntityBindingSnapshotProvider(Protocol):
    """Execution-side port for the same published version pinned by a request."""

    def entity_binding_snapshot_for_source_binding_version(
        self,
        source_binding_version: str,
    ) -> VersionedEntityBindingSnapshot:
        """Return one immutable published snapshot or fail closed."""


class EntityExecutionBindingResolver:
    """Resolve only published, authorized and data-dictionary-approved bindings."""

    def __init__(
        self,
        *,
        fields: ApprovedEntityRegistryFields,
    ) -> None:
        self._fields = fields

    def resolve(
        self,
        request: EntityExecutionBindingRequest,
        snapshot: VersionedEntityBindingSnapshot,
    ) -> EntityExecutionBindingResolution:
        if request.source_binding_version != snapshot.source_binding_version:
            raise EntityExecutionBindingUnavailable("SOURCE_BINDING_VERSION_MISMATCH")
        if not request.requested_entity_ids:
            return EntityExecutionBindingResolution(
                source_binding_version=snapshot.source_binding_version,
                filters=(),
            )
        if not request.requested_source_ids:
            raise EntityExecutionBindingUnavailable("ENTITY_FILTER_SOURCE_REQUIRED")
        requested_sources = set(request.requested_source_ids)
        if not requested_sources.issubset(request.authorized_source_ids):
            raise EntityExecutionBindingUnavailable("SOURCE_SCOPE_MISMATCH")
        requested_entities = set(request.requested_entity_ids)
        if not requested_entities.issubset(request.authorized_entity_ids):
            raise EntityExecutionBindingUnavailable("ENTITY_SCOPE_MISMATCH")

        published = {
            entity.entity_id: entity for entity in snapshot.registry.entities if entity.enabled
        }
        filters: list[GovernedEntityFilter] = []
        for entity_id in request.requested_entity_ids:
            entity = published.get(entity_id)
            if entity is None:
                raise EntityExecutionBindingUnavailable("ENTITY_BINDING_NOT_AVAILABLE")
            for source_id in request.requested_source_ids:
                bindings = [
                    binding
                    for binding in entity.source_bindings
                    if binding.source_id == source_id
                    and self._fields.is_logical_field_approved(
                        binding.source_id,
                        binding.logical_field_ref,
                    )
                ]
                if not bindings:
                    raise EntityExecutionBindingUnavailable("ENTITY_BINDING_NOT_AVAILABLE")
                values_by_field: dict[str, str] = {}
                for binding in bindings:
                    previous = values_by_field.get(binding.logical_field_ref)
                    if previous is not None and previous != binding.match_value:
                        raise EntityExecutionBindingUnavailable("ENTITY_BINDING_CONFLICT")
                    values_by_field[binding.logical_field_ref] = binding.match_value
                filters.extend(
                    GovernedEntityFilter(
                        entity_id=entity.entity_id,
                        source_id=source_id,
                        logical_field_ref=field,
                        match_value=value,
                    )
                    for field, value in values_by_field.items()
                )

        filters.sort(
            key=lambda item: (
                item.entity_id,
                item.source_id,
                item.logical_field_ref,
                item.match_value,
            )
        )
        unique = tuple(dict.fromkeys(filters))
        return EntityExecutionBindingResolution(
            source_binding_version=snapshot.source_binding_version,
            filters=unique,
        )
