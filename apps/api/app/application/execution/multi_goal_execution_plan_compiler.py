"""Compile verified per-Goal candidates into the existing bounded ExecutionPlan shape."""

from __future__ import annotations

from collections.abc import Mapping

from app.application.access.authorized_scope_service import (
    GoalDocumentAuthorizationDecisionV1,
    GoalDocumentAuthorizationDecisionV2,
    GoalDocumentSubjectFinalAuthorizationV1,
)
from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.execution.multi_goal_execution_context import GoalAgentTool
from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
)
from app.application.query_routing.route_clarification_service import (
    MultiGoalClarificationTransition,
)
from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan
from app.domain.agent_run.goal_execution_plan import (
    GoalCompilationDecisionV1,
    GoalDependencyInputV1,
    GoalExecutionPlanCompilationV1,
    GoalNodeScopeBindingV1,
)
from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.planning import (
    MAX_EXECUTION_CALLS,
    MAX_EXECUTION_ELAPSED_MS,
    MIN_EXECUTION_ELAPSED_MS,
)
from app.domain.agent_run.resolver import ResolvedGoalsV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.original_goal_context import OriginalGoalRoutingContextV1
from app.domain.query_routing.pending_state import PendingRouteStateV2, PendingRouteStateV5
from app.domain.query_routing.query_envelope import QueryEnvelope
from app.domain.query_routing.route_plan import RoutePlanV3
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3


class GoalPlanCompilationError(ValueError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class MultiGoalExecutionPlanCompiler:
    """One node per executable Goal; no scheduler, tool call or source broadening."""

    def __init__(
        self,
        *,
        resolver: GoalExecutionResolver,
        validator: MultiGoalRoutePlanValidator,
        goal_tools: tuple[GoalAgentTool, ...],
        feedback_enabled: bool = False,
        result_binding_enabled: bool = False,
    ) -> None:
        if len({tool.capability_id for tool in goal_tools}) != len(goal_tools):
            raise ValueError("PUBLISHED_GOAL_CAPABILITY_DUPLICATE")
        if len({tool.tool_name for tool in goal_tools}) != len(goal_tools):
            raise ValueError("PUBLISHED_GOAL_TOOL_NAME_DUPLICATE")
        if any(not tool.capability_id or not tool.output_type for tool in goal_tools):
            raise ValueError("PUBLISHED_GOAL_TOOL_INVALID")
        self._resolver = resolver
        self._validator = validator
        self._tools = {tool.capability_id: tool for tool in goal_tools}
        self._result_binding_enabled = result_binding_enabled
        self._dependency_capability_ids = (
            frozenset(
                tool.capability_id
                for tool in goal_tools
                if getattr(tool, "supports_goal_dependencies", False) is True
            )
            if feedback_enabled
            else None
        )

    def compile(
        self,
        *,
        route: RoutePlanV3,
        grant: AuthorizedScopeGrantV3,
        envelope: QueryEnvelope,
        packet: ContextPacket,
        resolved: ResolvedGoalsV1,
        goal_ids: Mapping[str, str],
        max_calls: int,
        max_elapsed_ms: int,
        pending_state: PendingRouteStateV2 | None = None,
        previous_pending_state: PendingRouteStateV2 | PendingRouteStateV5 | None = None,
        transition: MultiGoalClarificationTransition | None = None,
        document_decision: GoalDocumentAuthorizationDecisionV1
        | GoalDocumentAuthorizationDecisionV2
        | None = None,
        original_context: OriginalGoalRoutingContextV1 | None = None,
        final_authorization: GoalDocumentSubjectFinalAuthorizationV1 | None = None,
    ) -> GoalExecutionPlanCompilationV1:
        if not 1 <= max_calls <= MAX_EXECUTION_CALLS or not (
            MIN_EXECUTION_ELAPSED_MS <= max_elapsed_ms <= MAX_EXECUTION_ELAPSED_MS
        ):
            raise GoalPlanCompilationError("REQUEST_BUDGET_INVALID")
        resolution = self._resolver.resolve_v3_bindings(
            plan=route,
            grant=grant,
            envelope=envelope,
            packet=packet,
            resolved=resolved,
            goal_ids=goal_ids,
            validator=self._validator,
            available_capability_ids=frozenset(self._tools),
            dependency_capability_ids=self._dependency_capability_ids,
            pending_state=pending_state,
            document_decision=document_decision,
            previous_pending_state=previous_pending_state,
            transition=transition,
            original_context=original_context,
            final_authorization=final_authorization,
        )
        grants = {item.goal_id: item for item in grant.goal_grants}
        decisions: list[GoalCompilationDecisionV1] = []
        nodes: list[ExecutionNode] = []
        node_scopes: list[GoalNodeScopeBindingV1] = []
        result_inputs: list[GoalDependencyInputV1] = []
        scheduled: dict[str, str] = {}
        tools_by_goal: dict[str, GoalAgentTool] = {}
        for goal, binding in zip(route.goals, resolution.bindings):
            disposition = binding.disposition
            if disposition in {"candidate", "delivery_only"} and any(
                dependency not in scheduled for dependency in goal.depends_on_goal_ids
            ):
                disposition = "blocked"
            if disposition != "candidate":
                decisions.append(
                    GoalCompilationDecisionV1(
                        goal_id=goal.goal_id,
                        requirement_id=goal.requirement_id,
                        ordinal=goal.ordinal,
                        disposition=disposition,
                    )
                )
                continue
            if len(binding.capability_ids) != 1:
                raise GoalPlanCompilationError("GOAL_CAPABILITY_CARDINALITY_UNSUPPORTED")
            capability_id = binding.capability_ids[0]
            tool = self._tools[capability_id]
            if self._result_binding_enabled and goal.depends_on_goal_ids:
                accepted = getattr(tool, "dependency_input_types", ())
                if (
                    getattr(tool, "supports_goal_dependencies", False) is not True
                    or not isinstance(accepted, tuple)
                    or any(
                        tools_by_goal[dependency].output_type not in accepted
                        for dependency in goal.depends_on_goal_ids
                    )
                ):
                    decisions.append(
                        GoalCompilationDecisionV1(
                            goal_id=goal.goal_id,
                            requirement_id=goal.requirement_id,
                            ordinal=goal.ordinal,
                            disposition="unavailable",
                        )
                    )
                    continue
            instance = grants[goal.goal_id]
            node_id = f"node:goal:{goal.ordinal}:{canonical_sha256(goal.goal_id)[:16]}"
            dependencies = [scheduled[item] for item in goal.depends_on_goal_ids]
            inputs = {"query": goal.standalone_query}
            # Relations are approved tool contracts, never inferred from matching column names.
            relation_contracts = getattr(tool, "result_relations", ())
            if self._result_binding_enabled and goal.depends_on_goal_ids:
                from app.domain.entity_registry.relations import select_result_relation

                try:
                    for dependency in goal.depends_on_goal_ids:
                        source_tool = tools_by_goal[dependency]
                        if source_tool.output_type != "business_records.v1":
                            continue
                        relation = select_result_relation(
                            relation_contracts, source_tool.capability_id, capability_id
                        )
                        inputs[f"relation:{scheduled[dependency]}"] = relation.content_hash
                except ValueError as exc:
                    decisions.append(
                        GoalCompilationDecisionV1(
                            goal_id=goal.goal_id,
                            requirement_id=goal.requirement_id,
                            ordinal=goal.ordinal,
                            disposition="unavailable",
                            reason_code=str(exc),
                        )
                    )
                    continue
            from app.domain.db.order_range_query import (
                ORDER_RANGE_CAPABILITY,
                build_order_range_query,
            )

            if capability_id == ORDER_RANGE_CAPABILITY:
                inputs["order_range_query"] = build_order_range_query(
                    goal=goal,
                    resolved=resolved,
                    goal_ids=goal_ids,
                    data_profile_version=envelope.runtime_snapshot.data_profile_version,
                ).model_dump_json()
            node = ExecutionNode(
                node_id=node_id,
                tool_name=tool.tool_name,
                capability_id=capability_id,
                inputs=inputs,
                depends_on=dependencies,
                requirement_ids=[goal.requirement_id],
                source_ids=instance.authorized_source_ids,
                entity_refs=instance.authorized_entity_ids,
                knowledge_base_ids=instance.knowledge_base_ids,
                document_ids=instance.document_ids,
                attachment_refs=instance.attachment_refs,
            )
            nodes.append(node)
            node_scopes.append(
                GoalNodeScopeBindingV1.build(
                    node_id=node_id,
                    goal_id=goal.goal_id,
                    requirement_id=goal.requirement_id,
                    capability_id=capability_id,
                    output_type=tool.output_type,
                    request_id=grant.request_id,
                    actor_id=grant.actor_id,
                    release_id=grant.release_id,
                    route_plan_hash=resolution.route_plan_hash,
                    resolution_hash=resolution.content_hash,
                    parent_grant_id=grant.grant_id,
                    parent_grant_hash=grant.grant_hash,
                    goal_grant=instance,
                    goal_grant_hash=canonical_sha256(instance),
                    expires_at=min(
                        filter(
                            None,
                            (
                                grant.expires_at,
                                grant.authorization_revalidate_at,
                            ),
                        )
                    ),
                )
            )
            for dependency in goal.depends_on_goal_ids:
                result_inputs.append(
                    GoalDependencyInputV1(
                        consumer_node_id=node_id,
                        source_node_id=scheduled[dependency],
                        source_goal_id=dependency,
                        input_name=f"goal_result:{dependency}",
                        output_type=tools_by_goal[dependency].output_type,
                    )
                )
            scheduled[goal.goal_id] = node_id
            tools_by_goal[goal.goal_id] = tool
            decisions.append(
                GoalCompilationDecisionV1(
                    goal_id=goal.goal_id,
                    requirement_id=goal.requirement_id,
                    ordinal=goal.ordinal,
                    disposition="scheduled",
                    node_id=node_id,
                )
            )
        if len(nodes) > max_calls:
            raise GoalPlanCompilationError("REQUEST_CALL_BUDGET_INSUFFICIENT")
        plan = None
        if nodes:
            plan = ExecutionPlan(
                execution_id=f"execution:goals:{resolution.content_hash[:24]}",
                shape="single" if len(nodes) == 1 else "composite",
                nodes=nodes,
                dependencies={node.node_id: list(node.depends_on) for node in nodes},
                approved_capabilities=sorted(
                    {node.capability_id for node in nodes if node.capability_id is not None}
                ),
                required_evidence_ids=[node.requirement_ids[0] for node in nodes],
                max_calls=max_calls,
                max_elapsed_ms=max_elapsed_ms,
            )
        return GoalExecutionPlanCompilationV1.build(
            resolution=resolution,
            plan=plan,
            node_scopes=tuple(node_scopes),
            result_inputs=tuple(result_inputs),
            decisions=tuple(decisions),
        )
