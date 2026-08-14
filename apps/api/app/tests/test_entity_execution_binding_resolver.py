from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.domain.entity_registry.execution_bindings import (
    EntityExecutionBindingRequest,
    EntityExecutionBindingResolution,
    EntityExecutionBindingResolver,
    EntityExecutionBindingUnavailable,
    GovernedEntityFilter,
    VersionedEntityBindingSnapshot,
)
from app.domain.entity_registry.models import (
    EntityAlias,
    EntityDraft,
    EntityRegistrySnapshot,
    EntitySourceBinding,
)


class _Fields:
    def __init__(self, approved: set[tuple[str, str]]) -> None:
        self._approved = approved

    def is_logical_field_approved(self, source_id: str, logical_field_ref: str) -> bool:
        return (source_id, logical_field_ref) in self._approved


def test_resolver_returns_only_authorized_logical_filters() -> None:
    resolver = _resolver()

    result = resolver.resolve(
        _request(
            requested_source_ids=("logistics", "sales"),
            requested_entity_ids=("product-generic",),
            authorized_entity_ids=("product-generic",),
            authorized_source_ids=("logistics", "sales"),
        ),
        _versioned_snapshot(),
    )

    assert result == EntityExecutionBindingResolution(
        source_binding_version="source-binding.sha256:abc",
        filters=(
            GovernedEntityFilter(
                entity_id="product-generic",
                source_id="logistics",
                logical_field_ref="shipment.product_category",
                match_value="GENERIC_PRODUCT",
            ),
            GovernedEntityFilter(
                entity_id="product-generic",
                source_id="sales",
                logical_field_ref="sales.product_category",
                match_value="GENERIC_PRODUCT",
            ),
        ),
    )


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        (
            {"source_binding_version": "source-binding.sha256:other"},
            "SOURCE_BINDING_VERSION_MISMATCH",
        ),
        (
            {"authorized_entity_ids": ()},
            "ENTITY_SCOPE_MISMATCH",
        ),
        (
            {
                "requested_source_ids": ("logistics",),
                "authorized_source_ids": ("sales",),
            },
            "SOURCE_SCOPE_MISMATCH",
        ),
        (
            {
                "requested_entity_ids": ("missing",),
                "authorized_entity_ids": ("missing",),
            },
            "ENTITY_BINDING_NOT_AVAILABLE",
        ),
        (
            {
                "requested_source_ids": ("missing-source",),
                "authorized_source_ids": ("missing-source",),
            },
            "ENTITY_BINDING_NOT_AVAILABLE",
        ),
    ],
)
def test_resolver_fails_closed_before_a_connector_call(
    overrides: dict,
    code: str,
) -> None:
    with pytest.raises(EntityExecutionBindingUnavailable) as exc:
        _resolver().resolve(_request(**overrides), _versioned_snapshot())

    assert exc.value.code == code


def test_unapproved_logical_field_is_never_emitted() -> None:
    resolver = EntityExecutionBindingResolver(
        fields=_Fields({("sales", "sales.product_category")}),
    )

    result = resolver.resolve(
        _request(
            requested_source_ids=("sales",),
            authorized_source_ids=("logistics", "sales"),
        ),
        _versioned_snapshot(),
    )

    assert [item.source_id for item in result.filters] == ["sales"]


def test_all_unapproved_bindings_fail_closed() -> None:
    resolver = EntityExecutionBindingResolver(fields=_Fields(set()))

    with pytest.raises(EntityExecutionBindingUnavailable) as exc:
        resolver.resolve(_request(), _versioned_snapshot())

    assert exc.value.code == "ENTITY_BINDING_NOT_AVAILABLE"


def test_multiple_entities_are_all_or_nothing() -> None:
    snapshot = _snapshot().model_copy(
        update={
            "entities": (
                *_snapshot().entities,
                EntityDraft(
                    entity_id="product-without-sales-binding",
                    revision=1,
                    canonical_name="Unbound product",
                    entity_type="product_category",
                    aliases=(EntityAlias(value="UNBOUND"),),
                    source_bindings=(
                        EntitySourceBinding(
                            source_id="logistics",
                            logical_field_ref="shipment.product_category",
                            match_value="UNBOUND",
                        ),
                    ),
                    enabled=True,
                    created_at="2026-08-13T08:00:00+00:00",
                    updated_at="2026-08-13T08:00:00+00:00",
                ),
            )
        }
    )
    request = _request(
        requested_entity_ids=("product-generic", "product-without-sales-binding"),
        authorized_entity_ids=("product-generic", "product-without-sales-binding"),
    )

    with pytest.raises(EntityExecutionBindingUnavailable) as exc:
        _resolver().resolve(
            request,
            VersionedEntityBindingSnapshot(
                source_binding_version="source-binding.sha256:abc",
                registry=snapshot,
            ),
        )

    assert exc.value.code == "ENTITY_BINDING_NOT_AVAILABLE"


def test_disabled_published_entity_cannot_produce_a_filter() -> None:
    disabled = _snapshot().entities[0].model_copy(update={"enabled": False})

    with pytest.raises(EntityExecutionBindingUnavailable) as exc:
        _resolver().resolve(
            _request(),
            VersionedEntityBindingSnapshot(
                source_binding_version="source-binding.sha256:abc",
                registry=EntityRegistrySnapshot(entities=(disabled,)),
            ),
        )

    assert exc.value.code == "ENTITY_BINDING_NOT_AVAILABLE"


def test_no_requested_entity_needs_no_filter_or_source() -> None:
    result = _resolver().resolve(
        _request(
            requested_source_ids=(),
            requested_entity_ids=(),
            authorized_entity_ids=(),
        ),
        _versioned_snapshot(),
    )

    assert result.filters == ()


def test_filter_contract_rejects_physical_or_arbitrary_fields() -> None:
    with pytest.raises(ValidationError, match="extra_forbidden"):
        GovernedEntityFilter.model_validate(
            {
                "entity_id": "product-generic",
                "source_id": "sales",
                "logical_field_ref": "sales.product_category",
                "match_value": "GENERIC_PRODUCT",
                "sql": "select * from customer_table",
            }
        )


def test_request_scope_fields_must_be_sorted_and_unique() -> None:
    with pytest.raises(ValidationError, match="sorted and unique"):
        _request(authorized_source_ids=("sales", "logistics"))


def _resolver() -> EntityExecutionBindingResolver:
    return EntityExecutionBindingResolver(
        fields=_Fields(
            {
                ("sales", "sales.product_category"),
                ("logistics", "shipment.product_category"),
            }
        ),
    )


def _versioned_snapshot() -> VersionedEntityBindingSnapshot:
    return VersionedEntityBindingSnapshot(
        source_binding_version="source-binding.sha256:abc",
        registry=_snapshot(),
    )


def _snapshot() -> EntityRegistrySnapshot:
    return EntityRegistrySnapshot(
        entities=(
            EntityDraft(
                entity_id="product-generic",
                revision=1,
                canonical_name="Generic product",
                entity_type="product_category",
                aliases=(EntityAlias(value="GENERIC"),),
                source_bindings=(
                    EntitySourceBinding(
                        source_id="sales",
                        logical_field_ref="sales.product_category",
                        match_value="GENERIC_PRODUCT",
                    ),
                    EntitySourceBinding(
                        source_id="logistics",
                        logical_field_ref="shipment.product_category",
                        match_value="GENERIC_PRODUCT",
                    ),
                ),
                enabled=True,
                created_at="2026-08-13T08:00:00+00:00",
                updated_at="2026-08-13T08:00:00+00:00",
            ),
        )
    )


def _request(
    *,
    source_binding_version: str = "source-binding.sha256:abc",
    requested_source_ids: tuple[str, ...] = ("sales",),
    requested_entity_ids: tuple[str, ...] = ("product-generic",),
    authorized_entity_ids: tuple[str, ...] = ("product-generic",),
    authorized_source_ids: tuple[str, ...] = ("sales",),
) -> EntityExecutionBindingRequest:
    return EntityExecutionBindingRequest(
        source_binding_version=source_binding_version,
        requested_source_ids=requested_source_ids,
        requested_entity_ids=requested_entity_ids,
        authorized_entity_ids=authorized_entity_ids,
        authorized_source_ids=authorized_source_ids,
    )
