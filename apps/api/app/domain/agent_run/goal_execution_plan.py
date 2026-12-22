"""Versioned, non-executable per-Goal plan closure for P5 compilation."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator, model_serializer

from app.domain.agent_run.execution_plan import ExecutionPlan, validate_execution_plan_structure
from app.domain.agent_run.goal_execution_resolution import GoalExecutionResolutionV2
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel, NonEmptyStr
from app.domain.query_routing.scope_grant import GoalScopeGrantV1


class GoalNodeScopeBindingV1(ContractModel):
    """One node's exact v3 instance Grant; never a legacy ScopeGrantRef."""

    schema_version: Literal["goal-node-scope-binding.v1"] = "goal-node-scope-binding.v1"
    node_id: str
    goal_id: str
    requirement_id: str
    capability_id: str
    output_type: NonEmptyStr
    request_id: str
    actor_id: str
    release_id: str
    route_plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    resolution_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    parent_grant_id: str
    parent_grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    goal_grant: GoalScopeGrantV1
    goal_grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    expires_at: datetime
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values: object) -> "GoalNodeScopeBindingV1":
        payload = {"schema_version": "goal-node-scope-binding.v1", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _verify(self) -> "GoalNodeScopeBindingV1":
        if self.goal_grant.outcome != "authorized" or self.goal_grant.goal_id != self.goal_id:
            raise ValueError("node requires its authorized Goal instance")
        if self.capability_id not in self.goal_grant.authorized_capability_ids:
            raise ValueError("node capability is outside the Goal Grant")
        if self.goal_grant_hash != canonical_sha256(self.goal_grant):
            raise ValueError("node Goal Grant hash mismatch")
        if self.expires_at.tzinfo is None or self.expires_at.utcoffset() is None:
            raise ValueError("node scope expiry must be timezone-aware")
        if self.content_hash != canonical_sha256(
            self.model_dump(mode="json", exclude={"content_hash"})
        ):
            raise ValueError("node scope content hash mismatch")
        return self


class GoalCompilationDecisionV1(ContractModel):
    goal_id: str
    requirement_id: str
    ordinal: int = Field(ge=1, le=32)
    disposition: Literal[
        "scheduled",
        "needs_clarification",
        "blocked",
        "unavailable",
        "analysis_only",
        "delivery_only",
    ]
    node_id: str | None = None
    reason_code: Literal["RELATION_NOT_APPROVED", "RELATION_AMBIGUOUS"] | None = None

    @model_serializer(mode="wrap")
    def _omit_absent_reason(self, handler):
        data = handler(self)
        if self.reason_code is None:
            data.pop("reason_code", None)
        return data

    @model_validator(mode="after")
    def _node_only_when_scheduled(self) -> "GoalCompilationDecisionV1":
        if (self.disposition == "scheduled") != (self.node_id is not None):
            raise ValueError("only scheduled Goals may own an execution node")
        if self.reason_code and self.disposition != "unavailable":
            raise ValueError("relation compilation reason requires an unavailable decision")
        return self


class GoalDependencyInputV1(ContractModel):
    """Declared typed predecessor, not a result address or caller-supplied payload."""

    consumer_node_id: str
    source_node_id: str
    source_goal_id: str
    input_name: NonEmptyStr
    output_type: NonEmptyStr


class GoalExecutionPlanCompilationV1(ContractModel):
    """A bounded DAG plus decisions for every Goal; no tool may consume it directly."""

    schema_version: Literal["goal-execution-plan-compilation.v1"] = (
        "goal-execution-plan-compilation.v1"
    )
    resolution: GoalExecutionResolutionV2
    plan: ExecutionPlan | None
    node_scopes: tuple[GoalNodeScopeBindingV1, ...]
    result_inputs: tuple[GoalDependencyInputV1, ...] = ()
    decisions: tuple[GoalCompilationDecisionV1, ...]
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values: object) -> "GoalExecutionPlanCompilationV1":
        payload = {"schema_version": "goal-execution-plan-compilation.v1", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _verify(self) -> "GoalExecutionPlanCompilationV1":
        bindings = self.resolution.bindings
        if len(self.decisions) != len(bindings) or any(
            (decision.goal_id, decision.requirement_id, decision.ordinal)
            != (binding.goal_id, binding.requirement_id, binding.ordinal)
            for decision, binding in zip(self.decisions, bindings)
        ):
            raise ValueError("every Goal must have exactly one ordered compilation decision")
        if any(
            (decision.disposition == "scheduled" and binding.disposition != "candidate")
            or (
                decision.disposition != "scheduled"
                and decision.disposition != binding.disposition
                and not (
                    decision.disposition == "blocked"
                    and binding.disposition in {"candidate", "delivery_only"}
                )
                and not (
                    decision.disposition == "unavailable" and binding.disposition == "candidate"
                )
            )
            for decision, binding in zip(self.decisions, bindings)
        ):
            raise ValueError("compilation decision does not follow the verified Goal binding")
        scheduled = [item for item in self.decisions if item.disposition == "scheduled"]
        if (self.plan is None) != (not scheduled):
            raise ValueError("execution plan must exist exactly when nodes are scheduled")
        if self.plan is not None:
            validate_execution_plan_structure(self.plan)
            if self.plan.scope_binding is not None or self.plan.source_binding_id is not None:
                raise ValueError("v3 Goal plan cannot use a legacy scope binding")
            node_ids = {node.node_id for node in self.plan.nodes}
            if (
                node_ids != {item.node_id for item in scheduled}
                or node_ids != {item.node_id for item in self.node_scopes}
                or len(self.node_scopes) != len(node_ids)
                or self.plan.max_calls < len(node_ids)
            ):
                raise ValueError("Goal and node sets do not close")
            by_scope = {item.node_id: item for item in self.node_scopes}
            by_binding = {item.goal_id: item for item in bindings}
            expected_edges = {
                (node.node_id, dependency)
                for node in self.plan.nodes
                for dependency in node.depends_on
            }
            declared_edges = {
                (item.consumer_node_id, item.source_node_id) for item in self.result_inputs
            }
            if len(declared_edges) != len(self.result_inputs) or declared_edges != expected_edges:
                raise ValueError("typed result inputs must exactly cover DAG dependencies")
            if any(
                item.source_goal_id != by_scope[item.source_node_id].goal_id
                or item.input_name != f"goal_result:{item.source_goal_id}"
                or item.output_type != by_scope[item.source_node_id].output_type
                for item in self.result_inputs
            ):
                raise ValueError("typed result input source identity mismatch")
            for node in self.plan.nodes:
                scope = by_scope[node.node_id]
                relation_inputs = {
                    key: value for key, value in node.inputs.items() if key.startswith("relation:")
                }
                if any(
                    key.removeprefix("relation:") not in node.depends_on
                    or not isinstance(value, str)
                    or len(value) != 64
                    or any(c not in "0123456789abcdef" for c in value)
                    for key, value in relation_inputs.items()
                ):
                    raise ValueError("relation versions must bind declared predecessor nodes")
                if (
                    node.capability_id != scope.capability_id
                    or node.requirement_ids != [scope.requirement_id]
                    or node.source_ids != scope.goal_grant.authorized_source_ids
                    or node.entity_refs != scope.goal_grant.authorized_entity_ids
                    or node.knowledge_base_ids != scope.goal_grant.knowledge_base_ids
                    or node.document_ids != scope.goal_grant.document_ids
                    or node.attachment_refs != scope.goal_grant.attachment_refs
                    or scope.request_id != self.resolution.request_id
                    or scope.actor_id != self.resolution.actor_id
                    or scope.release_id != self.resolution.release_id
                    or scope.route_plan_hash != self.resolution.route_plan_hash
                    or scope.resolution_hash != self.resolution.content_hash
                    or scope.parent_grant_id != self.resolution.grant_id
                    or scope.parent_grant_hash != self.resolution.grant_hash
                    or scope.goal_id not in by_binding
                    or scope.goal_grant_hash != by_binding[scope.goal_id].goal_grant_hash
                    or set(node.inputs) - set(relation_inputs)
                    != (
                        {"query", "order_range_query"}
                        if scope.capability_id == "business_order_range_lookup"
                        else {"query"}
                    )
                ):
                    raise ValueError("node scope does not match its Goal resolution")
        elif self.node_scopes or self.result_inputs:
            raise ValueError("empty plan cannot contain node scopes or result inputs")
        if self.content_hash != canonical_sha256(
            self.model_dump(mode="json", exclude={"content_hash"})
        ):
            raise ValueError("Goal plan compilation content hash mismatch")
        return self
