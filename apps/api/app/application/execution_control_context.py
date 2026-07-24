"""Fail-closed request/plan/ScopeGrant binding before data access."""

from __future__ import annotations

from datetime import datetime

from pydantic import model_validator

from app.domain.agent_run.execution_plan import (
    ExecutionNode,
    ExecutionPlan,
    ExecutionScopeBinding,
    validate_execution_plan_structure,
)
from app.domain.agent_run.execution_result import PlanRef
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant


class ExecutionScopeViolation(PermissionError):
    """Safe authorization failure raised before a connector/service call."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class ExecutionControlContext(ContractModel):
    plan: ExecutionPlan
    plan_ref: PlanRef
    binding: ExecutionScopeBinding
    validated_at: datetime

    @model_validator(mode="after")
    def _binding_is_current(self) -> "ExecutionControlContext":
        if self.validated_at.tzinfo is None or self.validated_at.utcoffset() is None:
            raise ValueError("validated_at must be timezone-aware")
        validate_execution_plan_structure(self.plan)
        if self.plan.scope_binding != self.binding:
            raise ValueError("execution plan is not bound to this control context")
        if self.binding.actor_id != self.binding.request_ref.actor_id:
            raise ValueError("actor identity mismatch in execution binding")
        if self.binding.workspace != self.binding.request_ref.workspace:
            raise ValueError("workspace mismatch in execution binding")
        if self.plan_ref.execution_plan_id != self.plan.execution_id:
            raise ValueError("execution plan id mismatch")
        if self.plan_ref.execution_plan_revision != self.plan.revision:
            raise ValueError("execution plan revision mismatch")
        if self.plan_ref.execution_plan_hash != canonical_sha256(self.plan):
            raise ValueError("execution plan hash mismatch")
        if self.plan_ref.route_plan_id != self.binding.route_plan_id:
            raise ValueError("route plan id mismatch")
        if self.plan_ref.route_plan_revision != self.binding.route_plan_revision:
            raise ValueError("route plan revision mismatch")
        if self.plan_ref.route_plan_hash != self.binding.route_plan_hash:
            raise ValueError("route plan hash mismatch")
        if self.validated_at >= self.binding.scope_grant_ref.expires_at:
            raise ValueError("ScopeGrant expired before execution")
        node_capabilities = {
            node.capability_id or _capability_for_tool(node.tool_name)
            for node in self.plan.nodes
        }
        if set(self.plan.approved_capabilities) != node_capabilities:
            raise ValueError("approved capabilities must exactly match plan nodes")
        if not node_capabilities.issubset(self.binding.authorized_capability_ids):
            raise ValueError("execution plan contains unauthorized capabilities")
        if self.plan.source_binding_id and self.plan.source_binding_id not in (
            self.binding.authorized_source_ids
        ):
            raise ValueError("execution plan source binding is unauthorized")
        for node in self.plan.nodes:
            self._assert_node_scope(node)
        return self

    @property
    def agent_run_id(self) -> str:
        return self.binding.request_ref.agent_run_id

    @property
    def context_packet_id(self) -> str:
        return self.binding.request_ref.context_packet_id

    @property
    def actor_id(self) -> str:
        return self.binding.actor_id

    @property
    def role(self) -> str:
        return self.binding.role

    @property
    def workspace(self) -> str:
        return self.binding.workspace

    def assert_can_invoke(
        self,
        node: ExecutionNode,
        *,
        source_ids: tuple[str, ...] = (),
        entity_refs: tuple[str, ...] = (),
        knowledge_base_ids: tuple[str, ...] = (),
        document_ids: tuple[str, ...] = (),
        attachment_refs: tuple[str, ...] = (),
        at: datetime | None = None,
    ) -> None:
        self._assert_control_integrity(at=at)
        planned_node = next(
            (item for item in self.plan.nodes if item.node_id == node.node_id),
            None,
        )
        if planned_node is None:
            raise ExecutionScopeViolation("NODE_NOT_IN_PLAN")
        if planned_node != node:
            raise ExecutionScopeViolation("NODE_DEFINITION_MISMATCH")
        self._assert_node_scope(node, error_type=ExecutionScopeViolation)
        dimensions = (
            (
                source_ids,
                self.binding.authorized_source_ids,
                node.source_ids
                or ((self.plan.source_binding_id,) if self.plan.source_binding_id else ()),
                "SOURCE_SCOPE_MISMATCH",
                "SOURCE_PLAN_SCOPE_MISMATCH",
            ),
            (
                entity_refs,
                self.binding.authorized_entity_ids,
                node.entity_refs,
                "ENTITY_SCOPE_MISMATCH",
                "ENTITY_PLAN_SCOPE_MISMATCH",
            ),
            (
                knowledge_base_ids,
                self.binding.knowledge_base_ids,
                node.knowledge_base_ids,
                "KB_SCOPE_MISMATCH",
                "KB_PLAN_SCOPE_MISMATCH",
            ),
            (
                document_ids,
                self.binding.document_ids,
                node.document_ids,
                "DOCUMENT_SCOPE_MISMATCH",
                "DOCUMENT_PLAN_SCOPE_MISMATCH",
            ),
            (
                attachment_refs,
                self.binding.attachment_refs,
                node.attachment_refs,
                "ATTACHMENT_SCOPE_MISMATCH",
                "ATTACHMENT_PLAN_SCOPE_MISMATCH",
            ),
        )
        for requested, authorized, planned, grant_code, plan_code in dimensions:
            if not set(requested).issubset(authorized):
                raise ExecutionScopeViolation(grant_code)
            if planned and not set(requested).issubset(planned):
                raise ExecutionScopeViolation(plan_code)

    def _assert_control_integrity(self, *, at: datetime | None) -> None:
        if self.plan.scope_binding != self.binding:
            raise ExecutionScopeViolation("PLAN_BINDING_MISMATCH")
        if canonical_sha256(self.plan) != self.plan_ref.execution_plan_hash:
            raise ExecutionScopeViolation("EXECUTION_PLAN_HASH_MISMATCH")
        checked_at = at or self.validated_at
        if checked_at.tzinfo is None or checked_at.utcoffset() is None:
            raise ExecutionScopeViolation("INVOCATION_TIME_INVALID")
        if checked_at >= self.binding.scope_grant_ref.expires_at:
            raise ExecutionScopeViolation("SCOPE_GRANT_EXPIRED")

    def _assert_node_scope(
        self,
        node: ExecutionNode,
        *,
        error_type: type[Exception] = ValueError,
    ) -> None:
        capability = node.capability_id or _capability_for_tool(node.tool_name)
        checks = (
            (capability in self.binding.authorized_capability_ids, "CAPABILITY_SCOPE_MISMATCH"),
            (
                set(node.source_ids).issubset(self.binding.authorized_source_ids),
                "SOURCE_SCOPE_MISMATCH",
            ),
            (
                set(node.entity_refs).issubset(self.binding.authorized_entity_ids),
                "ENTITY_SCOPE_MISMATCH",
            ),
            (
                set(node.knowledge_base_ids).issubset(self.binding.knowledge_base_ids),
                "KB_SCOPE_MISMATCH",
            ),
            (
                set(node.document_ids).issubset(self.binding.document_ids),
                "DOCUMENT_SCOPE_MISMATCH",
            ),
            (
                set(node.attachment_refs).issubset(self.binding.attachment_refs),
                "ATTACHMENT_SCOPE_MISMATCH",
            ),
        )
        for allowed, code in checks:
            if not allowed:
                raise error_type(code)


def bind_execution_plan(
    plan: ExecutionPlan,
    *,
    grant: AuthorizedScopeGrant,
    request_ref,
    runtime_ref,
    route_plan_id: str,
    route_plan_revision: int,
    route_plan_hash: str,
) -> ExecutionPlan:
    if grant.scope_outcome == "denied":
        raise ExecutionScopeViolation("SCOPE_NOT_AVAILABLE")
    if grant.request_id != request_ref.request_id or grant.trace_id != request_ref.trace_id:
        raise ExecutionScopeViolation("REQUEST_SCOPE_MISMATCH")
    if grant.actor_id != request_ref.actor_id:
        raise ExecutionScopeViolation("ACTOR_SCOPE_MISMATCH")
    if grant.workspace != request_ref.workspace:
        raise ExecutionScopeViolation("WORKSPACE_SCOPE_MISMATCH")
    runtime_checks = (
        (
            grant.capability_registry_version == runtime_ref.capability_registry_version,
            "CAPABILITY_REGISTRY_VERSION_MISMATCH",
        ),
        (
            grant.data_profile_version == runtime_ref.runtime_data_profile_version,
            "DATA_PROFILE_VERSION_MISMATCH",
        ),
        (
            grant.source_binding_version == runtime_ref.source_binding_version,
            "SOURCE_BINDING_VERSION_MISMATCH",
        ),
    )
    for matches, code in runtime_checks:
        if not matches:
            raise ExecutionScopeViolation(code)
    binding = ExecutionScopeBinding(
        request_ref=request_ref,
        route_plan_id=route_plan_id,
        route_plan_revision=route_plan_revision,
        route_plan_hash=route_plan_hash,
        scope_grant_ref=grant.to_execution_ref(),
        runtime_ref=runtime_ref,
        actor_id=grant.actor_id,
        role=grant.role,
        workspace=grant.workspace,
        authorized_capability_ids=grant.authorized_capability_ids,
        authorized_source_ids=grant.authorized_source_ids,
        authorized_entity_ids=grant.authorized_entity_ids,
        knowledge_base_ids=grant.knowledge_base_ids,
        document_ids=grant.document_ids,
        attachment_refs=grant.attachment_refs,
        row_policy_refs=grant.row_policy_refs,
        field_policy_refs=grant.field_policy_refs,
    )
    if plan.scope_binding is not None:
        if plan.scope_binding == binding:
            return plan
        raise ExecutionScopeViolation("EXECUTION_PLAN_ALREADY_SCOPE_BOUND")
    bound = plan.model_copy(update={"scope_binding": binding})
    # Binding is a trust boundary: reject an unauthorized or internally
    # inconsistent plan now, not only when a connector is about to run.
    try:
        build_execution_control_context(bound, validated_at=grant.issued_at)
    except ValueError as exc:
        raise ExecutionScopeViolation("EXECUTION_PLAN_SCOPE_INVALID") from exc
    return bound


def build_execution_control_context(
    plan: ExecutionPlan,
    *,
    validated_at: datetime,
) -> ExecutionControlContext:
    if plan.scope_binding is None:
        raise ExecutionScopeViolation("EXECUTION_PLAN_NOT_SCOPE_BOUND")
    binding = plan.scope_binding
    plan_ref = PlanRef(
        route_plan_id=binding.route_plan_id,
        route_plan_revision=binding.route_plan_revision,
        route_plan_hash=binding.route_plan_hash,
        execution_plan_id=plan.execution_id,
        execution_plan_revision=plan.revision,
        execution_plan_hash=canonical_sha256(plan),
    )
    return ExecutionControlContext(
        plan=plan,
        plan_ref=plan_ref,
        binding=binding,
        validated_at=validated_at,
    )


def _capability_for_tool(tool_name: str) -> str:
    return "report_generation" if tool_name == "report_generate" else tool_name
