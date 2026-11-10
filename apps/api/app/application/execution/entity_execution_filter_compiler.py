"""Execution pre-invocation compiler for governed logical entity filters."""

from __future__ import annotations

from app.application.execution.execution_control_context import ExecutionControlContext
from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.entity_registry.execution_bindings import (
    EntityExecutionBindingRequest,
    EntityExecutionBindingResolution,
    EntityExecutionBindingResolver,
    EntityExecutionBindingUnavailable,
    PublishedEntityBindingSnapshotProvider,
)
from app.domain.query_routing.scope_registry_provider import ScopeRegistryVersionUnavailable


class EntityExecutionFilterCompiler:
    """Compile logical filters after scope validation and before a connector.

    This class deliberately has no connector dependency. A future database
    adapter must consume the returned DTO and translate approved logical field
    references into its own parameterized physical query.
    """

    def __init__(
        self,
        *,
        snapshots: PublishedEntityBindingSnapshotProvider,
        resolver: EntityExecutionBindingResolver,
    ) -> None:
        self._snapshots = snapshots
        self._resolver = resolver

    def compile_for_invocation(
        self,
        *,
        control: ExecutionControlContext,
        node: ExecutionNode,
        source_ids: tuple[str, ...],
        entity_ids: tuple[str, ...],
    ) -> EntityExecutionBindingResolution:
        """Validate scope first, then compile filters without doing any IO."""

        control.assert_can_invoke(
            node,
            source_ids=source_ids,
            entity_refs=entity_ids,
        )
        version = control.binding.runtime_ref.source_binding_version
        request = EntityExecutionBindingRequest(
            source_binding_version=version,
            requested_source_ids=tuple(sorted(set(source_ids))),
            requested_entity_ids=tuple(sorted(set(entity_ids))),
            authorized_source_ids=control.binding.authorized_source_ids,
            authorized_entity_ids=control.binding.authorized_entity_ids,
        )
        if not entity_ids:
            # A request without an entity predicate does not require an entity
            # release. It still passed the normal Execution scope gate above.
            return EntityExecutionBindingResolution(
                source_binding_version=version,
                filters=(),
            )
        try:
            snapshot = self._snapshots.entity_binding_snapshot_for_source_binding_version(version)
        except ScopeRegistryVersionUnavailable as exc:
            raise EntityExecutionBindingUnavailable("ENTITY_BINDING_SNAPSHOT_UNAVAILABLE") from exc
        return self._resolver.resolve(request, snapshot)
