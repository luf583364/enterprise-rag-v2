"""Connector-declared logical fields; matching column names never establishes a relation."""

from pydantic import BaseModel, ConfigDict, Field

from app.domain.entity_registry.associations import AssociationDefinition
from app.domain.query_routing.hashing import canonical_sha256


class AssociationKeyContract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    namespace: str
    fields: tuple[str, ...] = Field(min_length=1)


class AssociationCapabilityContract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    capability_id: str
    source_id: str
    display_name: str
    version: str
    output_fields: tuple[str, ...]
    grain: tuple[str, ...] = Field(min_length=1)
    identity_keys: tuple[AssociationKeyContract, ...] = ()
    input_keys: tuple[AssociationKeyContract, ...] = ()
    max_input_keys: int = Field(ge=1, le=1000)

    @property
    def content_hash(self):
        return canonical_sha256(self)


def validate_result_association(
    definition: AssociationDefinition, contracts: tuple[AssociationCapabilityContract, ...]
) -> tuple[str, ...]:
    relation = definition.result_relation
    if relation is None:
        return ("ASSOCIATION_KIND_UNSUPPORTED",)
    by_id = {item.capability_id: item for item in contracts}
    source, target = by_id.get(relation.source_capability), by_id.get(relation.target_capability)
    if source is None or target is None:
        return ("ASSOCIATION_CAPABILITY_UNAVAILABLE",)
    errors = []
    if definition.source_versions != {
        source.capability_id: source.content_hash,
        target.capability_id: target.content_hash,
    }:
        errors.append("ASSOCIATION_SOURCE_CHANGED")
    source_key = AssociationKeyContract(
        namespace=relation.entity_namespace, fields=relation.source_fields
    )
    target_key = AssociationKeyContract(
        namespace=relation.entity_namespace, fields=relation.target_fields
    )
    if source_key not in source.identity_keys or target_key not in target.input_keys:
        errors.append("ASSOCIATION_KEY_NOT_APPROVED")
    if relation.source_grain != source.grain or relation.target_grain != target.grain:
        errors.append("ASSOCIATION_GRAIN_MISMATCH")
    if not set(relation.target_fields) <= set(target.output_fields):
        errors.append("ASSOCIATION_TARGET_PROOF_UNAVAILABLE")
    if relation.max_keys > target.max_input_keys:
        errors.append("ASSOCIATION_INPUT_LIMIT")
    return tuple(errors)
