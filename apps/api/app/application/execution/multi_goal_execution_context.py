"""Server-only v3 Goal node authorization and narrow tool invocation port."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol, TYPE_CHECKING, runtime_checkable

from pydantic import ValidationError

from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.agent_run.execution_result import ToolPayload
from app.domain.agent_run.goal_execution_plan import (
    GoalExecutionPlanCompilationV1,
    GoalNodeScopeBindingV1,
)
from app.domain.agent_run.goal_execution_result import (
    GoalResultRefV1,
    GoalToolResponseV1,
    GoalToolResultV1,
)
from app.domain.agent_run.goal_membership import GoalMembershipReceiptV1
from app.domain.agent_run.knowledge_revision_full_text import GoalRevisionReadReceiptV1
from app.domain.agent_run.planning import ToolName
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.route_plan import RoutePlanV3, RoutePlanV6
from app.domain.query_routing.continuation_route_plan import RoutePlanV4, RoutePlanV5
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3
from app.domain.skill_runtime.knowledge_scope import GoalKnowledgeScopeV1

if TYPE_CHECKING:
    from app.application.query_routing.multi_goal_route_handoff import MultiGoalRouteHandoffV1


@dataclass(frozen=True, slots=True)
class BoundGoalDependency:
    ref: GoalResultRefV1
    typed_payload: ToolPayload
    source_versions: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        GoalResultRefV1.model_validate(self.ref.model_dump())
        if (
            self.ref.output_type != self.typed_payload.payload_kind
            or self.ref.output_hash != canonical_sha256(self.typed_payload)
        ):
            raise ValueError("DEPENDENCY_PAYLOAD_MISMATCH")


@dataclass(frozen=True, slots=True)
class GoalNodeInvocation:
    """A tool sees only its own Goal subset, never the parent request union."""

    node_id: str
    goal_id: str
    requirement_id: str
    query: str
    scope: GoalNodeScopeBindingV1
    retrieval_mode: Literal["default", "serial_resources"] = "default"

    def __post_init__(self) -> None:
        if self.retrieval_mode not in {"default", "serial_resources"}:
            raise ValueError("GOAL_RETRIEVAL_MODE_INVALID")


class GoalAgentTool(Protocol):
    tool_name: ToolName
    capability_id: str
    output_type: str

    async def execute_goal(
        self,
        invocation: GoalNodeInvocation,
        dependencies: Mapping[str, BoundGoalDependency],
        cancellation: ExecutionCancellation,
    ) -> GoalToolResponseV1: ...


@runtime_checkable
class GoalResultReadmissionTool(Protocol):
    def membership_receipt_for(self, result: GoalToolResultV1) -> GoalMembershipReceiptV1: ...

    async def readmit_result(
        self,
        result: GoalToolResultV1,
        receipt: GoalMembershipReceiptV1,
    ) -> None: ...


@dataclass(frozen=True, slots=True)
class GoalToolBinding:
    tool: GoalAgentTool
    source_versions: Mapping[str, Mapping[str, str]]
    knowledge_scopes: tuple[GoalKnowledgeScopeV1, ...] = ()
    # Only a request-bound producer that actually ran the membership verifier
    # may populate this server-only callback. Older Goal tools remain valid.
    membership_receipt_for: Callable[[GoalToolResultV1], GoalMembershipReceiptV1] | None = None
    document_classification: str | None = None
    document_connector_id: str | None = None
    document_connector_version: str | None = None
    revision_receipt_for: Callable[[GoalToolResultV1], GoalRevisionReadReceiptV1] | None = None


@runtime_checkable
class RequestBoundGoalTool(GoalAgentTool, Protocol):
    async def bind_request(
        self,
        context: GoalToolExecutionContext,
        handoff: MultiGoalRouteHandoffV1,
    ) -> GoalToolBinding: ...


@dataclass(frozen=True, slots=True)
class GoalToolExecutionContext:
    compilation: GoalExecutionPlanCompilationV1
    route: RoutePlanV3
    grant: AuthorizedScopeGrantV3

    def __post_init__(self) -> None:
        try:
            GoalExecutionPlanCompilationV1.model_validate(self.compilation.model_dump(mode="json"))
            route_type = (
                RoutePlanV6
                if type(self.route) is RoutePlanV6
                else RoutePlanV5
                if type(self.route) is RoutePlanV5
                else RoutePlanV4
                if type(self.route) is RoutePlanV4
                else RoutePlanV3
            )
            route_type.model_validate(self.route.model_dump(mode="json"))
            AuthorizedScopeGrantV3.model_validate(self.grant.model_dump(mode="json"))
        except (TypeError, ValueError, ValidationError) as exc:
            raise ExecutionScopeViolation("GOAL_EXECUTION_CONTRACT_INVALID") from exc
        resolution = self.compilation.resolution
        if (
            self.compilation.plan is None
            or self.route.schema_version
            not in {"route-plan.v3", "route-plan.v4", "route-plan.v5", "route-plan.v6"}
            or canonical_sha256(self.route) != resolution.route_plan_hash
            or self.route.route_plan_id != resolution.route_plan_id
            or self.route.revision != resolution.route_plan_revision
            or self.grant.grant_id != resolution.grant_id
            or self.grant.grant_hash != resolution.grant_hash
            or self.grant.request_id != resolution.request_id
            or self.grant.trace_id != resolution.trace_id
            or self.grant.actor_id != resolution.actor_id
            or self.grant.release_id != resolution.release_id
            or self.grant.scope_outcome != "full"
        ):
            raise ExecutionScopeViolation("GOAL_EXECUTION_LINEAGE_MISMATCH")
        by_goal = {item.goal_id: item for item in self.grant.goal_grants}
        route_goals = {item.goal_id: item for item in self.route.goals}
        for node in self.compilation.plan.nodes:
            scope = self.scope_for(node.node_id)
            goal = route_goals.get(scope.goal_id)
            instance = by_goal.get(scope.goal_id)
            if (
                goal is None
                or instance is None
                or scope.goal_grant != instance
                or scope.goal_grant_hash != canonical_sha256(instance)
                or scope.expires_at
                != min(
                    filter(
                        None,
                        (
                            self.grant.expires_at,
                            self.grant.authorization_revalidate_at,
                        ),
                    )
                )
                or node.inputs.get("query") != goal.standalone_query
                or node.requirement_ids != [goal.requirement_id]
            ):
                raise ExecutionScopeViolation("GOAL_NODE_SCOPE_MISMATCH")

    @property
    def request_id(self) -> str:
        return self.grant.request_id

    @property
    def agent_run_id(self) -> str:
        return self.grant.request_id

    @property
    def entity_refs(self) -> tuple[str, ...]:
        return ()

    def scope_for(self, node_id: str) -> GoalNodeScopeBindingV1:
        for item in self.compilation.node_scopes:
            if item.node_id == node_id:
                return item
        raise ExecutionScopeViolation("GOAL_NODE_NOT_IN_PLAN")

    def assert_node_authorized(
        self,
        node: ExecutionNode,
        *,
        at: datetime | None = None,
    ) -> None:
        if at is None or at.tzinfo is None or at.utcoffset() is None:
            raise ExecutionScopeViolation("GOAL_EXECUTION_CLOCK_INVALID")
        plan = self.compilation.plan
        if plan is None or node not in plan.nodes:
            raise ExecutionScopeViolation("GOAL_NODE_NOT_IN_PLAN")
        scope = self.scope_for(node.node_id)
        if at < self.grant.issued_at or at >= scope.expires_at:
            raise ExecutionScopeViolation("SCOPE_GRANT_EXPIRED")
        if (
            scope.request_id != self.request_id
            or scope.actor_id != self.grant.actor_id
            or scope.release_id != self.grant.release_id
            or scope.parent_grant_hash != self.grant.grant_hash
            or node.capability_id != scope.capability_id
            or node.source_ids != scope.goal_grant.authorized_source_ids
            or node.entity_refs != scope.goal_grant.authorized_entity_ids
            or node.knowledge_base_ids != scope.goal_grant.knowledge_base_ids
            or node.document_ids != scope.goal_grant.document_ids
            or node.attachment_refs != scope.goal_grant.attachment_refs
        ):
            raise ExecutionScopeViolation("GOAL_NODE_SCOPE_MISMATCH")

    def for_node(self, node: ExecutionNode, *, at: datetime) -> GoalNodeInvocation:
        self.assert_node_authorized(node, at=at)
        scope = self.scope_for(node.node_id)
        return GoalNodeInvocation(
            node_id=node.node_id,
            goal_id=scope.goal_id,
            requirement_id=scope.requirement_id,
            query=node.inputs["query"],
            scope=scope,
        )
