"""Selection coverage binds original requirements; it never rewrites a RoutePlan."""

from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.agent_run.goal_selection import (
    GoalExecutionSelectionBatchV1,
    SelectionCoverageContextV1,
    compilation_ref,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.route_plan import RoutePlanV3


def require_selection_coverage(
    route, grant, context, *, compilation=None, batch=None, assessed_at=None
):
    if type(route) is not RoutePlanV3 or type(context) is not SelectionCoverageContextV1:
        raise ValueError("GOAL_SELECTION_COVERAGE_VERSION_UNSUPPORTED")
    context = SelectionCoverageContextV1.model_validate(context.model_dump(mode="json"))
    if assessed_at is not None and (assessed_at.tzinfo is None or assessed_at.utcoffset() is None):
        raise ValueError("GOAL_SELECTION_COVERAGE_CLOCK_INVALID")
    expected_route = ArtifactRef(
        artifact_id=route.route_plan_id,
        revision=route.revision,
        artifact_hash=canonical_sha256(route),
    )
    expected_grant = ArtifactRef(
        artifact_id=grant.grant_id, revision=1, artifact_hash=grant.grant_hash
    )
    goals = {goal.goal_id: goal for goal in route.goals}
    if (
        context.parent_route_ref != expected_route
        or context.parent_grant_ref != expected_grant
        or route.scope.authorized_scope_grant_ref != grant.to_route_ref_v3()
        or (route.request_ref.request_id, route.request_ref.trace_id)
        != (grant.request_id, grant.trace_id)
        or not set(context.selected_goal_ids) <= goals.keys()
        or any(
            goals[identity].goal_type != "knowledge.question_answer"
            for identity in context.selected_goal_ids
        )
        or {(ref.goal_id, ref.requirement_id) for ref in context.requirement_refs}
        != {(identity, goals[identity].requirement_id) for identity in context.selected_goal_ids}
    ):
        raise ValueError("GOAL_SELECTION_COVERAGE_PARENT_MISMATCH")
    refs = context.dependency_result_refs
    external_dependencies = {
        dependency
        for identity in context.selected_goal_ids
        for dependency in goals[identity].depends_on_goal_ids
        if dependency not in context.selected_goal_ids
    }
    if (
        len({ref.source_goal_id for ref in refs}) != len(refs)
        or not {ref.source_goal_id for ref in refs} <= external_dependencies
        or any(
            (ref.request_id, ref.actor_id, ref.release_id, ref.parent_grant_hash)
            != (grant.request_id, grant.actor_id, grant.release_id, grant.grant_hash)
            for ref in refs
        )
        or assessed_at is not None
        and any(ref.expires_at <= assessed_at for ref in refs)
    ):
        raise ValueError("GOAL_SELECTION_COVERAGE_DEPENDENCY_MISMATCH")
    if compilation is not None:
        if (
            context.parent_compilation_ref != compilation_ref(compilation)
            or compilation.resolution.route_plan_hash != canonical_sha256(route)
            or compilation.resolution.grant_hash != grant.grant_hash
        ):
            raise ValueError("GOAL_SELECTION_COVERAGE_COMPILATION_MISMATCH")
        scopes = {scope.goal_id: scope for scope in compilation.node_scopes}
        if any(
            ref.source_goal_id not in scopes
            or (ref.source_node_id, ref.node_scope_hash)
            != (scopes[ref.source_goal_id].node_id, scopes[ref.source_goal_id].content_hash)
            for ref in refs
        ):
            raise ValueError("GOAL_SELECTION_COVERAGE_DEPENDENCY_SCOPE_MISMATCH")
    if batch is not None:
        if (
            type(batch) is not GoalExecutionSelectionBatchV1
            or batch.selection_ref != context.selection_ref
            or batch.selected_goal_ids != context.selected_goal_ids
            or set(batch.deferred_goal_ids) != set(goals) - set(context.selected_goal_ids)
            or batch.compilation_hash != context.parent_compilation_ref.artifact_hash
        ):
            raise ValueError("GOAL_SELECTION_COVERAGE_BATCH_MISMATCH")
    return context
