"""Bind registered relation keys from current, authorized predecessor results."""

from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.domain.entity_registry.relations import relation_inputs, select_result_relation


def bind_result_relation(
    context, handoff, node, dependencies, *, relations, current_versions, now, source_node_id=None
):
    if source_node_id is None and len(node.depends_on) == 1:
        source_node_id = node.depends_on[0]
    if source_node_id not in node.depends_on:
        raise ValueError("RELATION_PARENT_SELECTION_REQUIRED")
    if {d.ref.source_node_id for d in dependencies.values()} != set(node.depends_on) or len(
        dependencies
    ) != len(node.depends_on):
        raise ExecutionScopeViolation("RELATION_DEPENDENCY_INVALID")
    parent = next(n for n in context.compilation.plan.nodes if n.node_id == source_node_id)
    relation = select_result_relation(relations, parent.capability_id, node.capability_id)
    if node.inputs.get(f"relation:{parent.node_id}") != relation.content_hash:
        raise ExecutionScopeViolation("RELATION_VERSION_CHANGED")
    dependency = next(d for d in dependencies.values() if d.ref.source_node_id == source_node_id)
    ref = dependency.ref
    scope = context.scope_for(parent.node_id)
    context.assert_node_authorized(parent, at=now)
    context.assert_node_authorized(node, at=now)
    if (
        ref.source_node_id != parent.node_id
        or ref.source_goal_id != scope.goal_id
        or ref.node_scope_hash != scope.content_hash
        or ref.actor_id != context.grant.actor_id
        or ref.request_id != context.request_id
        or ref.release_id != context.grant.release_id
        or ref.parent_grant_hash != context.grant.grant_hash
        or now >= ref.expires_at
        or dependency.source_versions
        != current_versions(context, handoff, parent, "relation_dependency")
    ):
        raise ExecutionScopeViolation("RELATION_DEPENDENCY_INVALID")
    keys = relation_inputs(relation, dependency.typed_payload)
    return relation, keys
