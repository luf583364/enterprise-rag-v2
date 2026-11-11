"""Compile one authorized public-web query into the existing ExecutionPlan."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from app.application.execution.execution_control_context import (
    ExecutionScopeViolation,
    bind_execution_plan,
)
from app.domain.agent_run.execution_plan import (
    WEB_SEARCH_EXECUTION_MAX_CALLS,
    WEB_SEARCH_EXECUTION_MAX_ELAPSED_MS,
    ExecutionNode,
    ExecutionPlan,
)
from app.domain.agent_run.execution_result import RequestRef, RuntimeRef
from app.domain.agent_run.plan_validator import PlanValidationError, PlanValidator
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import RequestedResources
from app.domain.query_routing.route_plan import RoutePlan
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.web_search.ports import WebSearchQueryV1

WEB_SEARCH_GOAL_TYPE = "web.search"
WEB_SEARCH_TOOL_NAME = "web_search"
WEB_SEARCH_CAPABILITY_ID = "web.search"
WEB_SEARCH_SOURCE_CAPABILITY_ID = "web_search"
WEB_SEARCH_MAX_CALLS = WEB_SEARCH_EXECUTION_MAX_CALLS
WEB_SEARCH_MAX_ELAPSED_MS = WEB_SEARCH_EXECUTION_MAX_ELAPSED_MS


class WebSearchExecutionCompileError(ValueError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class WebSearchExecutionPlanCompiler:
    registry: AgentRunRegistry
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)

    def compile(
        self,
        *,
        route_plan: RoutePlan,
        scope_grant: AuthorizedScopeGrant,
        request_ref: RequestRef,
        runtime_ref: RuntimeRef,
    ) -> ExecutionPlan:
        now = self.clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise WebSearchExecutionCompileError("WEB_SEARCH_EXECUTION_CLOCK_INVALID")
        goal, requirement_ids, source_id = self._validate_binding(
            route_plan=route_plan,
            scope_grant=scope_grant,
            request_ref=request_ref,
            runtime_ref=runtime_ref,
            now=now,
        )
        try:
            query = WebSearchQueryV1(query=goal.standalone_query).query
        except ValueError as exc:
            raise WebSearchExecutionCompileError("WEB_SEARCH_QUERY_INVALID") from exc
        route_plan_hash = canonical_sha256(route_plan)
        identity = canonical_sha256(
            {
                "template": "web-search-execution.v1",
                "route_plan_hash": route_plan_hash,
                "grant_hash": scope_grant.grant_hash,
                "query": query,
                "source_id": source_id,
            }
        )
        node_id = f"node:web-search:{identity[:24]}"
        plan = ExecutionPlan(
            execution_id=f"execution:web-search:{identity[:24]}",
            revision=1,
            shape="single",
            nodes=[
                ExecutionNode(
                    node_id=node_id,
                    tool_name=WEB_SEARCH_TOOL_NAME,
                    capability_id=WEB_SEARCH_CAPABILITY_ID,
                    inputs={"query": query},
                    requirement_ids=list(requirement_ids),
                    source_ids=(source_id,),
                )
            ],
            dependencies={node_id: []},
            approved_capabilities=[WEB_SEARCH_CAPABILITY_ID],
            source_binding_id=source_id,
            required_evidence_ids=list(requirement_ids),
            requirement_types={item: "public_web" for item in requirement_ids},
            max_calls=WEB_SEARCH_MAX_CALLS,
            max_elapsed_ms=WEB_SEARCH_MAX_ELAPSED_MS,
        )
        try:
            PlanValidator(
                approved_capabilities={WEB_SEARCH_CAPABILITY_ID},
                approved_source_bindings={source_id},
            ).validate(plan)
            return bind_execution_plan(
                plan,
                grant=scope_grant,
                request_ref=request_ref,
                runtime_ref=runtime_ref,
                route_plan_id=route_plan.route_plan_id,
                route_plan_revision=route_plan.revision,
                route_plan_hash=route_plan_hash,
            )
        except (PlanValidationError, ExecutionScopeViolation) as exc:
            raise WebSearchExecutionCompileError("WEB_SEARCH_EXECUTION_BINDING_INVALID") from exc

    def _validate_binding(
        self,
        *,
        route_plan: RoutePlan,
        scope_grant: AuthorizedScopeGrant,
        request_ref: RequestRef,
        runtime_ref: RuntimeRef,
        now: datetime,
    ):
        if route_plan.disposition != "proceed" or len(route_plan.goals) != 1:
            raise WebSearchExecutionCompileError("WEB_SEARCH_ROUTE_PLAN_NOT_EXECUTABLE")
        goal = route_plan.goals[0]
        if goal.goal_type != WEB_SEARCH_GOAL_TYPE:
            raise WebSearchExecutionCompileError("WEB_SEARCH_ROUTE_GOAL_MISMATCH")
        if goal.standalone_query != route_plan.query_resolution.effective_query:
            raise WebSearchExecutionCompileError("WEB_SEARCH_QUERY_NOT_CURRENT")
        if route_plan.scope.authorized_scope_grant_ref != scope_grant.to_ref():
            raise WebSearchExecutionCompileError("WEB_SEARCH_ROUTE_GRANT_MISMATCH")
        route_request = route_plan.request_ref
        if (
            route_request.request_id != request_ref.request_id
            or route_request.trace_id != request_ref.trace_id
            or route_request.query_envelope_hash != request_ref.query_envelope_hash
            or route_request.context_packet_id != request_ref.context_packet_id
            or route_request.context_packet_revision != request_ref.context_packet_revision
            or scope_grant.request_id != request_ref.request_id
            or scope_grant.trace_id != request_ref.trace_id
            or scope_grant.actor_id != request_ref.actor_id
            or scope_grant.workspace != request_ref.workspace
        ):
            raise WebSearchExecutionCompileError("WEB_SEARCH_EXECUTION_REQUEST_MISMATCH")
        if (
            scope_grant.capability_registry_version != runtime_ref.capability_registry_version
            or scope_grant.data_profile_version != runtime_ref.runtime_data_profile_version
            or scope_grant.source_binding_version != runtime_ref.source_binding_version
        ):
            raise WebSearchExecutionCompileError("WEB_SEARCH_EXECUTION_RUNTIME_MISMATCH")
        if not scope_grant.issued_at <= now < scope_grant.expires_at:
            raise WebSearchExecutionCompileError("WEB_SEARCH_SCOPE_GRANT_EXPIRED")
        if (
            scope_grant.scope_outcome != "full"
            or scope_grant.requested_goal_types != (WEB_SEARCH_GOAL_TYPE,)
            or scope_grant.authorized_goal_types != (WEB_SEARCH_GOAL_TYPE,)
            or scope_grant.authorized_capability_ids != (WEB_SEARCH_CAPABILITY_ID,)
            or len(scope_grant.authorized_source_ids) != 1
            or scope_grant.authorized_entity_ids
            or scope_grant.knowledge_base_ids
            or scope_grant.document_ids
            or scope_grant.attachment_refs
            or scope_grant.row_policy_refs
            or scope_grant.field_policy_refs
            or route_plan.scope.scope_intent.requested_resource_refs != RequestedResources()
        ):
            raise WebSearchExecutionCompileError("WEB_SEARCH_SCOPE_NOT_EXACT")
        source_id = scope_grant.authorized_source_ids[0]
        source = self.registry.enabled_source(source_id)
        if (
            source is None
            or source.source_type != "public_web"
            or WEB_SEARCH_SOURCE_CAPABILITY_ID not in source.capability_ids()
        ):
            raise WebSearchExecutionCompileError("WEB_SEARCH_SOURCE_NOT_AUTHORIZED")
        requirements = goal.evidence_requirements
        if not requirements or any(
            item.evidence_kind != "public_web" or not item.required or item.subject_refs
            for item in requirements
        ):
            raise WebSearchExecutionCompileError("WEB_SEARCH_EVIDENCE_REQUIREMENT_INVALID")
        requirement_ids = tuple(item.requirement_id for item in requirements)
        if len(requirement_ids) != len(set(requirement_ids)):
            raise WebSearchExecutionCompileError("WEB_SEARCH_EVIDENCE_REQUIREMENT_INVALID")
        return goal, requirement_ids, source_id


__all__ = [
    "WEB_SEARCH_CAPABILITY_ID",
    "WEB_SEARCH_MAX_CALLS",
    "WEB_SEARCH_MAX_ELAPSED_MS",
    "WEB_SEARCH_TOOL_NAME",
    "WebSearchExecutionCompileError",
    "WebSearchExecutionPlanCompiler",
]
