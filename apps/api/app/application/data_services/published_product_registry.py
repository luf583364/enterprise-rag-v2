"""Compatibility projection of published entity content scopes to the existing product tool."""

from app.domain.analytics.product_identity import (
    ProductIdentity,
    ProductSectionBinding,
    ProductContentScope,
    normalize_product_token,
    product_tokens_mentioned,
)
from app.domain.analytics.product_knowledge_binding import (
    ProductBindingResolution,
    ProductKnowledgeRegistry,
)
from app.domain.query_routing.hashing import canonical_sha256


class ProductContentUnavailable(ValueError):
    pass


class PublishedProductRegistry:
    def __init__(self, registry, runtime, *, source_id, logical_field_ref):
        self.registry, self.runtime = registry, runtime
        self.source_id, self.logical_field_ref = source_id, logical_field_ref

    def _current(self, *, source_product_id=None, product_master_id=None, text=None):
        snapshot = self.registry.active_snapshot()
        entities = {}
        for item in snapshot.entities:
            if not item.enabled:
                continue
            source_ids = {
                binding.match_value
                for binding in item.source_bindings
                if (binding.source_id, binding.logical_field_ref)
                == (self.source_id, self.logical_field_ref)
            }
            if (
                not source_ids
                or source_product_id is not None
                and source_product_id not in source_ids
            ):
                continue
            if product_master_id is not None and item.entity_id != product_master_id:
                continue
            if text is not None and not product_tokens_mentioned(
                (item.canonical_name, *(alias.value for alias in item.aliases)), text
            ):
                continue
            entities[item.entity_id] = item
        grouped = {}
        for draft in snapshot.associations:
            definition = draft.definition
            scope = definition.document_scope
            if definition.state != "confirmed" or scope is None:
                continue
            entity = entities.get(scope.entity_id)
            if entity is None:
                continue
            if self.runtime.validate(definition, current_only=True):
                raise ProductContentUnavailable("PRODUCT_CONTENT_SCOPE_INVALID")
            grouped.setdefault(entity.entity_id, []).append(definition)
        products = []
        for entity_id, definitions in grouped.items():
            entity = entities[entity_id]
            scopes = {}
            for definition in definitions:
                scope = definition.document_scope
                key = (scope.kb_id, scope.document_id)
                previous = scopes.get(key)
                section = ProductSectionBinding(
                    **scope.model_dump(exclude={"entity_id", "kb_id", "heading"})
                )
                if previous is not None:
                    if previous.model_dump(exclude={"source_spans"}) != section.model_dump(
                        exclude={"source_spans"}
                    ):
                        raise ProductContentUnavailable("PRODUCT_SECTION_VERSION_CONFLICT")
                    section = section.model_copy(
                        update={
                            "source_spans": tuple(
                                sorted(set(previous.source_spans) | set(section.source_spans))
                            )
                        }
                    )
                scopes[key] = section
            sections = tuple(
                ProductContentScope(kb_id=key[0], **scopes[key].model_dump())
                for key in sorted(scopes)
            )
            # Entity quick-add keeps the canonical name among aliases; the consumer does not.
            seen = {normalize_product_token(entity.canonical_name)}
            aliases = []
            for alias in entity.aliases:
                normalized = normalize_product_token(alias.value)
                if normalized not in seen:
                    seen.add(normalized)
                    aliases.append(alias.value)
            products.append(
                ProductIdentity(
                    product_master_id=entity.entity_id,
                    source_product_ids=list(
                        dict.fromkeys(
                            binding.match_value
                            for binding in entity.source_bindings
                            if (binding.source_id, binding.logical_field_ref)
                            == (self.source_id, self.logical_field_ref)
                        )
                    ),
                    canonical_name=entity.canonical_name,
                    aliases=aliases,
                    kb_id=sections[0].kb_id,
                    status="enabled",
                    version=canonical_sha256(sorted(item.content_hash for item in definitions)),
                    section_binding=ProductSectionBinding(
                        **sections[0].model_dump(exclude={"kb_id"})
                    )
                    if len(sections) == 1
                    else None,
                    content_scopes=sections if len(sections) > 1 else (),
                )
            )
        return products

    def resolve(self, text, *, source_product_id=None):
        try:
            products = self._current(
                source_product_id=source_product_id,
                text=text if source_product_id is None else None,
            )
            if len(products) > 1:
                return ProductBindingResolution(
                    status="ambiguous",
                    reason="product_identity_ambiguous",
                    candidate_ids=sorted(item.product_master_id for item in products),
                )
            return ProductKnowledgeRegistry(products=products).resolve(
                text, source_product_id=source_product_id
            )
        except ProductContentUnavailable as exc:
            return ProductBindingResolution(status="not_enabled", reason=str(exc))

    def resolve_source_exact(self, value):
        products = self._current(source_product_id=value)
        if len(products) > 1:
            raise ValueError("PRODUCT_BINDING_AMBIGUOUS")
        return ProductKnowledgeRegistry(products=products).resolve_source_exact(value)

    def by_master_id(self, product_master_id):
        try:
            return ProductKnowledgeRegistry(
                products=self._current(product_master_id=product_master_id)
            ).by_master_id(product_master_id)
        except ProductContentUnavailable:
            return None
