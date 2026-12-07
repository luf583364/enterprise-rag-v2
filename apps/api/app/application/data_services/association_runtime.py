"""Published relationship selection; preserves the separate per-call access checks."""

from datetime import UTC, datetime

from app.domain.entity_registry.association_catalog import validate_result_association
from app.domain.entity_registry.associations import AssociationDefinition
from app.domain.entity_registry.relations import ResultRelationV1
from app.domain.query_routing.hashing import canonical_sha256


class AssociationRuntime:
    def __init__(
        self,
        registry,
        contracts,
        *,
        document_validator=None,
        document_current_validator=None,
        clock=lambda: datetime.now(UTC),
    ):
        self.registry, self._contracts = registry, contracts
        self.document_validator, self.clock = document_validator, clock
        self.document_current_validator = document_current_validator

    def capabilities(self):
        return tuple(self._contracts())

    def discover(self):
        """Only connector-declared namespaces produce candidates, never similar names."""
        contracts = self.capabilities()
        candidates = []
        for source in contracts:
            for target in contracts:
                if source.capability_id == target.capability_id:
                    continue
                for left in source.identity_keys:
                    for right in target.input_keys:
                        if left.namespace != right.namespace or len(left.fields) != len(
                            right.fields
                        ):
                            continue
                        if not set(right.fields) <= set(target.output_fields):
                            continue
                        key = canonical_sha256(
                            (
                                source.capability_id,
                                target.capability_id,
                                left.model_dump(),
                                right.model_dump(),
                            )
                        )[:24]
                        candidates.append(
                            AssociationDefinition(
                                association_id=f"relation.{key}",
                                display_name=f"{source.display_name} → {target.display_name}",
                                basis=f"连接器声明相同标识空间 {left.namespace}；基数与适用范围仍需确认。",
                                source_versions={
                                    source.capability_id: source.content_hash,
                                    target.capability_id: target.content_hash,
                                },
                                result_relation=ResultRelationV1(
                                    relation_id=f"relation.{key}",
                                    version="1",
                                    status="candidate",
                                    approval_ref="pending",
                                    source_capability=source.capability_id,
                                    target_capability=target.capability_id,
                                    entity_namespace=left.namespace,
                                    source_fields=left.fields,
                                    target_fields=right.fields,
                                    source_grain=source.grain,
                                    target_grain=target.grain,
                                    cardinality="many_to_many",
                                    max_keys=target.max_input_keys,
                                ),
                            )
                        )
                        if len(candidates) > 500:
                            raise ValueError("ASSOCIATION_DISCOVERY_LIMIT")
        return tuple(candidates)

    def catalog(self):
        from app.schemas.associations import AssociationCatalogResponse, AssociationInspection

        active = {
            item.definition.association_id: item.definition
            for item in self.registry.active_associations()
        }
        items = []
        for draft in self.registry.list_associations():
            definition = draft.definition
            previous = active.get(definition.association_id)
            errors = self.validate(definition) if definition.state != "disabled" else ()
            items.append(
                AssociationInspection(
                    draft=draft,
                    active_definition=previous,
                    publication="draft"
                    if previous is None
                    else (
                        "published"
                        if previous.content_hash == definition.content_hash
                        else "changed"
                    ),
                    validation="not_checked"
                    if definition.state == "disabled"
                    else ("invalid" if errors else "valid"),
                    reason_codes=errors,
                )
            )
        pointer = self.registry.runtime_state()
        return AssociationCatalogResponse(
            capabilities=self.capabilities(),
            associations=tuple(items),
            active_release_id=pointer.active_release_id if pointer else None,
        )

    def validate(self, definition: AssociationDefinition, *, current_only=False) -> tuple[str, ...]:
        if definition.result_relation is not None:
            errors = validate_result_association(definition, self.capabilities())
        else:
            validator = self.document_current_validator if current_only else self.document_validator
            errors = (
                validator(definition)
                if validator
                else ("ASSOCIATION_DOCUMENT_VALIDATOR_UNAVAILABLE",)
            )
        at = self.clock().date()
        if (
            definition.valid_from
            and at < definition.valid_from
            or definition.valid_until
            and at >= definition.valid_until
        ):
            errors += ("ASSOCIATION_OUTSIDE_VALIDITY",)
        return errors

    def result_relations(self):
        relations = []
        for draft in self.registry.active_associations():
            definition = draft.definition
            if definition.state != "confirmed" or definition.result_relation is None:
                continue
            if self.validate(definition):
                continue
            # The definition hash pins validity, source contracts and approval basis too.
            relations.append(
                definition.result_relation.model_copy(
                    update={
                        "status": "approved",
                        "version": definition.content_hash,
                        "approval_ref": definition.association_id,
                    }
                )
            )
        return tuple(relations)

    def changes(self):
        return tuple(
            {
                "association_id": item.definition.association_id,
                "reason_codes": self.validate(item.definition),
            }
            for item in self.registry.active_associations()
        )
