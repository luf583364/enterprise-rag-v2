from __future__ import annotations

import pytest

from app.application.execution.entity_execution_filter_compiler import (
    EntityExecutionFilterCompiler,
)
from app.application.execution.execution_control_context import (
    ExecutionScopeViolation,
    build_execution_control_context,
)
from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.entity_registry.execution_bindings import (
    EntityExecutionBindingResolver,
    EntityExecutionBindingUnavailable,
    VersionedEntityBindingSnapshot,
)
from app.domain.entity_registry.models import (
    EntityAlias,
    EntityDraft,
    EntityRegistrySnapshot,
    EntitySourceBinding,
)
from app.domain.query_routing.scope_registry_provider import ScopeRegistryVersionUnavailable
from app.tests._execution_control_fixtures import NOW, bound_plan


class _Fields:
    def is_logical_field_approved(self, source_id: str, logical_field_ref: str) -> bool:
        return (source_id, logical_field_ref) == ("sales", "sales.product_category")


class _Snapshots:
    def __init__(self, *, unavailable: bool = False) -> None:
        self.unavailable = unavailable
        self.calls = 0

    def entity_binding_snapshot_for_source_binding_version(
        self,
        source_binding_version: str,
    ) -> VersionedEntityBindingSnapshot:
        self.calls += 1
        if self.unavailable:
            raise ScopeRegistryVersionUnavailable("not retained")
        return VersionedEntityBindingSnapshot(
            source_binding_version=source_binding_version,
            registry=_snapshot(),
        )


def test_compiler_runs_after_scope_gate_and_returns_connector_neutral_filter() -> None:
    snapshots = _Snapshots()
    compiler = EntityExecutionFilterCompiler(
        snapshots=snapshots,
        resolver=EntityExecutionBindingResolver(fields=_Fields()),
    )
    node, control = _control()

    result = compiler.compile_for_invocation(
        control=control,
        node=node,
        source_ids=("sales",),
        entity_ids=("product-generic",),
    )

    assert snapshots.calls == 1
    assert result.filters[0].model_dump() == {
        "entity_id": "product-generic",
        "source_id": "sales",
        "logical_field_ref": "sales.product_category",
        "match_value": "GENERIC_PRODUCT",
    }


def test_scope_failure_happens_before_snapshot_or_connector_boundary() -> None:
    snapshots = _Snapshots()
    compiler = EntityExecutionFilterCompiler(
        snapshots=snapshots,
        resolver=EntityExecutionBindingResolver(fields=_Fields()),
    )
    node, control = _control()

    with pytest.raises(ExecutionScopeViolation, match="SOURCE_SCOPE_MISMATCH"):
        compiler.compile_for_invocation(
            control=control,
            node=node,
            source_ids=("unauthorized",),
            entity_ids=("product-generic",),
        )

    assert snapshots.calls == 0


def test_missing_versioned_snapshot_is_typed_fail_closed() -> None:
    compiler = EntityExecutionFilterCompiler(
        snapshots=_Snapshots(unavailable=True),
        resolver=EntityExecutionBindingResolver(fields=_Fields()),
    )
    node, control = _control()

    with pytest.raises(EntityExecutionBindingUnavailable) as exc:
        compiler.compile_for_invocation(
            control=control,
            node=node,
            source_ids=("sales",),
            entity_ids=("product-generic",),
        )

    assert exc.value.code == "ENTITY_BINDING_SNAPSHOT_UNAVAILABLE"


def test_node_without_entities_returns_empty_filters_without_snapshot_read() -> None:
    node = ExecutionNode(
        node_id="node-1",
        tool_name="descriptive_analytics",
        capability_id="descriptive_analytics",
        requirement_ids=["req-1"],
        source_ids=("sales",),
    )
    plan = bound_plan([node], source_ids=("sales",), entities=())
    snapshots = _Snapshots(unavailable=True)
    compiler = EntityExecutionFilterCompiler(
        snapshots=snapshots,
        resolver=EntityExecutionBindingResolver(fields=_Fields()),
    )

    result = compiler.compile_for_invocation(
        control=build_execution_control_context(plan, validated_at=NOW),
        node=node,
        source_ids=("sales",),
        entity_ids=(),
    )

    assert result.filters == ()
    assert snapshots.calls == 0


def _control():
    node = ExecutionNode(
        node_id="node-1",
        tool_name="descriptive_analytics",
        capability_id="descriptive_analytics",
        requirement_ids=["req-1"],
        source_ids=("sales",),
        entity_refs=("product-generic",),
    )
    plan = bound_plan(
        [node],
        source_ids=("sales",),
        entities=("product-generic",),
    )
    return node, build_execution_control_context(plan, validated_at=NOW)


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
                ),
                enabled=True,
                created_at="2026-08-13T08:00:00+00:00",
                updated_at="2026-08-13T08:00:00+00:00",
            ),
        )
    )
