"""Fail-closed request/plan/ScopeGrant binding before data access."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from app.domain.agent_run.artifact_schema_versions import (
    EXECUTION_CONTROL_CONTEXT_V2_SCHEMA_VERSION,
)
from app.domain.agent_run.execution_plan import (
    ExecutionNode,
    ExecutionPlan,
    ExecutionScopeBinding,
    ExecutionScopeBindingV2,
    validate_execution_plan_structure,
)
from app.domain.agent_run.execution_result import PlanRef, RequestRef
from app.domain.agent_run.governed_analytics_policy import (
    FieldPolicyArtifactV1,
    RowPolicyArtifactV1,
)
from app.domain.agent_run.governed_analytics_query_spec import (
    GovernedAnalyticsQuerySpecV1,
    GovernedAnalyticsQuerySpecV2,
)
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.analytics.data_profile import SingleSourceDataProfileV1
from app.domain.analytics.source_binding import SourceBindingV2
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel
from app.domain.query_routing.scope_grant import (
    AuthorizedScopeGrant,
    assert_scope_not_broadened,
)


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
            node.capability_id or _capability_for_tool(node.tool_name) for node in self.plan.nodes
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


class _ExecutionControlContextPayloadV2(ContractModel):
    context_id: ContractId
    revision: int = Field(default=1, ge=1)
    plan: ExecutionPlan
    binding: ExecutionScopeBindingV2
    grant: AuthorizedScopeGrant
    query_spec: GovernedAnalyticsQuerySpecV2 | GovernedAnalyticsQuerySpecV1
    data_profiles: tuple[SingleSourceDataProfileV1, ...] = Field(min_length=1, max_length=32)
    source_bindings: tuple[SourceBindingV2, ...] = Field(min_length=1, max_length=32)
    row_policies: tuple[RowPolicyArtifactV1 | VersionedArtifactRefV1, ...] = Field(
        min_length=1, max_length=32
    )
    field_policies: tuple[FieldPolicyArtifactV1 | VersionedArtifactRefV1, ...] = Field(
        min_length=1, max_length=32
    )
    validated_at: datetime

    @model_validator(mode="after")
    def _closure_is_exact(self) -> "_ExecutionControlContextPayloadV2":
        _validate_v2_closure(
            plan=self.plan,
            binding=self.binding,
            grant=self.grant,
            query_spec=self.query_spec,
            data_profiles=self.data_profiles,
            source_bindings=self.source_bindings,
            row_policies=self.row_policies,
            field_policies=self.field_policies,
            validated_at=self.validated_at,
        )
        return self


class ExecutionControlContextV2(_ExecutionControlContextPayloadV2):
    """Self-verifying V2 data-access gate with no legacy RuntimeRef projection."""

    schema_version: Literal[EXECUTION_CONTROL_CONTEXT_V2_SCHEMA_VERSION] = (
        EXECUTION_CONTROL_CONTEXT_V2_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create(cls, **values: object) -> "ExecutionControlContextV2":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _ExecutionControlContextPayloadV2.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "ExecutionControlContextV2":
        payload = _ExecutionControlContextPayloadV2.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.schema_version != EXECUTION_CONTROL_CONTEXT_V2_SCHEMA_VERSION:
            raise ValueError("Execution control context v2 schema mismatch")
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Execution control context v2 content hash mismatch")
        return self

    @property
    def agent_run_id(self) -> str:
        return self.binding.request_ref.agent_run_id

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.context_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )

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
        planned = next((item for item in self.plan.nodes if item.node_id == node.node_id), None)
        if planned is None:
            raise ExecutionScopeViolation("NODE_NOT_IN_PLAN")
        if planned != node:
            raise ExecutionScopeViolation("NODE_DEFINITION_MISMATCH")
        dimensions = (
            (source_ids, self.binding.authorized_source_ids, node.source_ids, "SOURCE"),
            (entity_refs, self.binding.authorized_entity_ids, node.entity_refs, "ENTITY"),
            (
                knowledge_base_ids,
                self.binding.knowledge_base_ids,
                node.knowledge_base_ids,
                "KB",
            ),
            (document_ids, self.binding.document_ids, node.document_ids, "DOCUMENT"),
            (
                attachment_refs,
                self.binding.attachment_refs,
                node.attachment_refs,
                "ATTACHMENT",
            ),
        )
        for requested, authorized, planned_scope, label in dimensions:
            if not set(requested) <= set(authorized):
                raise ExecutionScopeViolation(f"{label}_SCOPE_MISMATCH")
            if planned_scope and not set(requested) <= set(planned_scope):
                raise ExecutionScopeViolation(f"{label}_PLAN_SCOPE_MISMATCH")

    def _assert_control_integrity(self, *, at: datetime | None) -> None:
        if canonical_sha256(self.plan) != self.binding.plan_ref.execution_plan_hash:
            raise ExecutionScopeViolation("EXECUTION_PLAN_HASH_MISMATCH")
        if self.binding.content_hash != self.binding.to_ref().artifact_hash:
            raise ExecutionScopeViolation("EXECUTION_BINDING_HASH_MISMATCH")
        if self.query_spec.to_ref() != self.binding.query_spec_ref:
            raise ExecutionScopeViolation("QUERY_SPEC_REF_MISMATCH")
        checked_at = at or self.validated_at
        if checked_at.tzinfo is None or checked_at.utcoffset() is None:
            raise ExecutionScopeViolation("INVOCATION_TIME_INVALID")
        if not self.grant.issued_at <= checked_at < self.grant.expires_at:
            raise ExecutionScopeViolation("SCOPE_GRANT_EXPIRED")


def bind_execution_plan_v2(
    plan: ExecutionPlan,
    *,
    binding_id: str,
    grant: AuthorizedScopeGrant,
    request_ref: RequestRef,
    runtime_ref: RuntimeLineageRefV1,
    query_spec: GovernedAnalyticsQuerySpecV2 | GovernedAnalyticsQuerySpecV1,
    data_profiles: tuple[SingleSourceDataProfileV1, ...],
    source_bindings: tuple[SourceBindingV2, ...],
    row_policies: tuple[RowPolicyArtifactV1 | VersionedArtifactRefV1, ...],
    field_policies: tuple[FieldPolicyArtifactV1 | VersionedArtifactRefV1, ...],
    route_plan_id: str,
    route_plan_revision: int,
    route_plan_hash: str,
    revision: int = 1,
    parent_context: ExecutionControlContextV2 | None = None,
) -> ExecutionScopeBindingV2:
    """Seal the V2 binding without mutating or adapting the legacy plan."""

    if grant.scope_outcome == "denied":
        raise ExecutionScopeViolation("SCOPE_NOT_AVAILABLE")
    if plan.scope_binding is not None:
        raise ExecutionScopeViolation("V2_EXECUTION_PLAN_MUST_NOT_CARRY_V1_BINDING")
    if grant.request_id != request_ref.request_id or grant.trace_id != request_ref.trace_id:
        raise ExecutionScopeViolation("REQUEST_SCOPE_MISMATCH")
    if grant.actor_id != request_ref.actor_id:
        raise ExecutionScopeViolation("ACTOR_SCOPE_MISMATCH")
    if grant.workspace != request_ref.workspace:
        raise ExecutionScopeViolation("WORKSPACE_SCOPE_MISMATCH")

    plan_ref = PlanRef(
        route_plan_id=route_plan_id,
        route_plan_revision=route_plan_revision,
        route_plan_hash=route_plan_hash,
        execution_plan_id=plan.execution_id,
        execution_plan_revision=plan.revision,
        execution_plan_hash=canonical_sha256(plan),
    )
    parent_ref = None
    if parent_context is None:
        if revision != 1:
            raise ExecutionScopeViolation("EXECUTION_BINDING_INITIAL_REVISION_INVALID")
    else:
        if plan_ref != parent_context.binding.plan_ref:
            raise ExecutionScopeViolation("EXECUTION_RETRY_PLAN_CHANGED")
        if request_ref != parent_context.binding.request_ref:
            raise ExecutionScopeViolation("EXECUTION_RETRY_REQUEST_CHANGED")
        if binding_id != parent_context.binding.binding_id or (
            revision != parent_context.binding.revision + 1
        ):
            raise ExecutionScopeViolation("EXECUTION_RETRY_BINDING_REVISION_INVALID")
        try:
            assert_scope_not_broadened(parent_context.grant, grant)
        except ValueError as exc:
            raise ExecutionScopeViolation("EXECUTION_RETRY_SCOPE_BROADENED") from exc
        try:
            query_spec.require_same_or_narrower_retry_of_v2(
                parent_context.query_spec,
                current_scope_grant_ref=grant.to_execution_ref(),
            )
        except ValueError as exc:
            raise ExecutionScopeViolation("EXECUTION_RETRY_QUERY_SPEC_BROADENED") from exc
        if not _runtime_is_same_or_narrower(runtime_ref, parent_context.binding.runtime_ref):
            raise ExecutionScopeViolation("EXECUTION_RETRY_RUNTIME_BROADENED")
        parent_ref = parent_context.binding.to_ref()

    binding = ExecutionScopeBindingV2.create(
        binding_id=binding_id,
        revision=revision,
        parent_binding_ref=parent_ref,
        request_ref=request_ref,
        plan_ref=plan_ref,
        scope_grant_ref=grant.to_execution_ref(),
        runtime_ref=runtime_ref,
        query_spec_ref=query_spec.to_ref(),
        data_profile_refs=tuple(item.to_ref() for item in data_profiles),
        source_binding_refs=tuple(item.to_ref() for item in source_bindings),
        source_binding_versions=tuple(item.binding_version for item in source_bindings),
        row_policy_refs=tuple(_policy_ref(item) for item in row_policies),
        field_policy_refs=tuple(_policy_ref(item) for item in field_policies),
        actor_id=grant.actor_id,
        role=grant.role,
        workspace=grant.workspace,
        authorized_capability_ids=grant.authorized_capability_ids,
        authorized_source_ids=grant.authorized_source_ids,
        authorized_entity_ids=grant.authorized_entity_ids,
        knowledge_base_ids=grant.knowledge_base_ids,
        document_ids=grant.document_ids,
        attachment_refs=grant.attachment_refs,
    )
    try:
        _validate_v2_closure(
            plan=plan,
            binding=binding,
            grant=grant,
            query_spec=query_spec,
            data_profiles=data_profiles,
            source_bindings=source_bindings,
            row_policies=row_policies,
            field_policies=field_policies,
            validated_at=grant.issued_at,
        )
    except ValueError as exc:
        raise ExecutionScopeViolation("EXECUTION_V2_BINDING_INVALID") from exc
    return binding


def build_execution_control_context_v2(
    plan: ExecutionPlan,
    *,
    context_id: str,
    binding: ExecutionScopeBindingV2,
    grant: AuthorizedScopeGrant,
    query_spec: GovernedAnalyticsQuerySpecV2 | GovernedAnalyticsQuerySpecV1,
    data_profiles: tuple[SingleSourceDataProfileV1, ...],
    source_bindings: tuple[SourceBindingV2, ...],
    row_policies: tuple[RowPolicyArtifactV1 | VersionedArtifactRefV1, ...],
    field_policies: tuple[FieldPolicyArtifactV1 | VersionedArtifactRefV1, ...],
    validated_at: datetime,
) -> ExecutionControlContextV2:
    return ExecutionControlContextV2.create(
        context_id=context_id,
        revision=binding.revision,
        plan=plan,
        binding=binding,
        grant=grant,
        query_spec=query_spec,
        data_profiles=data_profiles,
        source_bindings=source_bindings,
        row_policies=row_policies,
        field_policies=field_policies,
        validated_at=validated_at,
    )


def _validate_v2_closure(
    *,
    plan: ExecutionPlan,
    binding: ExecutionScopeBindingV2,
    grant: AuthorizedScopeGrant,
    query_spec: GovernedAnalyticsQuerySpecV2 | GovernedAnalyticsQuerySpecV1,
    data_profiles: tuple[SingleSourceDataProfileV1, ...],
    source_bindings: tuple[SourceBindingV2, ...],
    row_policies: tuple[RowPolicyArtifactV1 | VersionedArtifactRefV1, ...],
    field_policies: tuple[FieldPolicyArtifactV1 | VersionedArtifactRefV1, ...],
    validated_at: datetime,
) -> None:
    if validated_at.tzinfo is None or validated_at.utcoffset() is None:
        raise ValueError("validated_at must be timezone-aware")
    if not grant.issued_at <= validated_at < grant.expires_at:
        raise ValueError("ScopeGrant is not active for Execution V2")
    validate_execution_plan_structure(plan)
    if plan.scope_binding is not None:
        raise ValueError("Execution V2 plan cannot contain a V1 scope binding")
    if (
        binding.plan_ref.execution_plan_id != plan.execution_id
        or binding.plan_ref.execution_plan_revision != plan.revision
        or binding.plan_ref.execution_plan_hash != canonical_sha256(plan)
    ):
        raise ValueError("Execution V2 plan ref/hash mismatch")
    if binding.scope_grant_ref != grant.to_execution_ref():
        raise ValueError("Execution V2 ScopeGrant ref/hash mismatch")
    if binding.query_spec_ref != query_spec.to_ref():
        raise ValueError("Execution V2 QuerySpec ref/hash mismatch")
    if query_spec.scope_grant_ref != binding.scope_grant_ref:
        raise ValueError("Execution V2 QuerySpec ScopeGrant mismatch")
    if binding.request_ref.request_id != grant.request_id or (
        binding.request_ref.trace_id != grant.trace_id
    ):
        raise ValueError("Execution V2 request/grant mismatch")
    if (
        binding.actor_id,
        binding.role,
        binding.workspace,
    ) != (grant.actor_id, grant.role, grant.workspace):
        raise ValueError("Execution V2 identity/grant mismatch")
    grant_scope = (
        grant.authorized_capability_ids,
        grant.authorized_source_ids,
        grant.authorized_entity_ids,
        grant.knowledge_base_ids,
        grant.document_ids,
        grant.attachment_refs,
    )
    binding_scope = (
        binding.authorized_capability_ids,
        binding.authorized_source_ids,
        binding.authorized_entity_ids,
        binding.knowledge_base_ids,
        binding.document_ids,
        binding.attachment_refs,
    )
    if binding_scope != grant_scope:
        raise ValueError("Execution V2 authorized scope does not equal ScopeGrant")
    if binding.runtime_ref.capability_registry_version != grant.capability_registry_version:
        raise ValueError("Execution V2 capability registry mismatch")

    profile_refs = tuple(item.to_ref() for item in data_profiles)
    if profile_refs != query_spec.data_profile_refs or profile_refs != binding.data_profile_refs:
        raise ValueError("Execution V2 DataProfile closure mismatch")
    if len(data_profiles) != 1 or data_profiles[0].profile_version != grant.data_profile_version:
        raise ValueError("legacy ScopeGrant cannot exactly authorize these DataProfiles")

    source_refs = tuple(item.to_ref() for item in source_bindings)
    source_versions = tuple(item.binding_version for item in source_bindings)
    if source_refs != query_spec.source_binding_refs or source_refs != binding.source_binding_refs:
        raise ValueError("Execution V2 SourceBinding ref closure mismatch")
    if source_versions != binding.runtime_ref.source_binding_versions or (
        source_versions != binding.source_binding_versions
    ):
        raise ValueError("Execution V2 SourceBinding version closure mismatch")
    if len(source_bindings) != 1 or (
        source_bindings[0].binding_version != grant.source_binding_version
    ):
        raise ValueError("legacy ScopeGrant cannot exactly authorize these SourceBindings")
    profiles_by_ref = {item.to_ref(): item for item in data_profiles}
    for source_binding in source_bindings:
        profile = profiles_by_ref.get(source_binding.profile_ref)
        if profile is None:
            raise ValueError("SourceBinding does not resolve to the bound DataProfile")
        if profile.source_binding_version != source_binding.binding_version:
            raise ValueError("SourceBinding/DataProfile version mismatch")
        if profile.source_system not in grant.authorized_source_ids:
            raise ValueError("SourceBinding DataProfile source system is unauthorized")

    row_refs = tuple(_policy_ref(item) for item in row_policies)
    field_refs = tuple(_policy_ref(item) for item in field_policies)
    if row_refs != query_spec.row_policy_refs or row_refs != binding.row_policy_refs:
        raise ValueError("Execution V2 row-policy closure mismatch")
    if field_refs != query_spec.field_policy_refs or field_refs != binding.field_policy_refs:
        raise ValueError("Execution V2 field-policy closure mismatch")
    if {_policy_id(item) for item in row_policies} != set(grant.row_policy_refs):
        raise ValueError("Execution V2 row policies do not equal ScopeGrant")
    if {_policy_id(item) for item in field_policies} != set(grant.field_policy_refs):
        raise ValueError("Execution V2 field policies do not equal ScopeGrant")
    metric_ids = {item.metric_id for item in query_spec.metric_refs}
    dimension_ids = {item.dimension_id for item in query_spec.dimension_refs}
    _validate_logical_policy_ref_schemas(
        row_policies,
        expected_schema="row-policy.lf-aggregate.v1",
    )
    _validate_logical_policy_ref_schemas(
        field_policies,
        expected_schema="field-policy.lf-aggregate.v1",
    )
    for policy in (*row_policies, *field_policies):
        if isinstance(policy, VersionedArtifactRefV1):
            continue
        scope = policy.scope
        if not set(scope.authorized_source_ids) <= set(grant.authorized_source_ids):
            raise ValueError("Execution V2 policy broadens source scope")
        if not set(scope.authorized_entity_ids) <= set(grant.authorized_entity_ids):
            raise ValueError("Execution V2 policy broadens entity scope")
        if not metric_ids <= set(scope.allowed_metric_ids):
            raise ValueError("Execution V2 policy does not authorize QuerySpec metrics")
        if not dimension_ids <= set(scope.allowed_dimension_ids):
            raise ValueError("Execution V2 policy does not authorize QuerySpec dimensions")

    node_capabilities = {
        node.capability_id or _capability_for_tool(node.tool_name) for node in plan.nodes
    }
    if set(plan.approved_capabilities) != node_capabilities:
        raise ValueError("Execution V2 plan capability closure mismatch")
    if query_spec.capability_id not in node_capabilities:
        raise ValueError("Execution V2 QuerySpec capability is absent from plan")
    if not node_capabilities <= set(binding.authorized_capability_ids):
        raise ValueError("Execution V2 plan contains unauthorized capabilities")
    if plan.source_binding_id is not None and plan.source_binding_id not in {
        item.binding_id for item in source_bindings
    }:
        raise ValueError("Execution V2 plan SourceBinding artifact mismatch")
    for node in plan.nodes:
        checks = (
            (node.source_ids, binding.authorized_source_ids),
            (node.entity_refs, binding.authorized_entity_ids),
            (node.knowledge_base_ids, binding.knowledge_base_ids),
            (node.document_ids, binding.document_ids),
            (node.attachment_refs, binding.attachment_refs),
        )
        if any(not set(selected) <= set(authorized) for selected, authorized in checks):
            raise ValueError("Execution V2 node scope exceeds ScopeGrant")


def _policy_ref(
    policy: RowPolicyArtifactV1 | FieldPolicyArtifactV1 | VersionedArtifactRefV1,
) -> VersionedArtifactRefV1:
    return policy if isinstance(policy, VersionedArtifactRefV1) else policy.to_ref()


def _policy_id(
    policy: RowPolicyArtifactV1 | FieldPolicyArtifactV1 | VersionedArtifactRefV1,
) -> str:
    return policy.artifact_id if isinstance(policy, VersionedArtifactRefV1) else policy.policy_id


def _validate_logical_policy_ref_schemas(
    policies: tuple[RowPolicyArtifactV1 | FieldPolicyArtifactV1 | VersionedArtifactRefV1, ...],
    *,
    expected_schema: str,
) -> None:
    for policy in policies:
        if (
            isinstance(policy, VersionedArtifactRefV1)
            and policy.artifact_schema_version != expected_schema
        ):
            raise ValueError("Execution V2 logical policy ref schema mismatch")


def _runtime_is_same_or_narrower(
    current: RuntimeLineageRefV1,
    previous: RuntimeLineageRefV1,
) -> bool:
    if (
        current.release_id,
        current.capability_registry_version,
        current.policy_snapshot_version,
    ) != (
        previous.release_id,
        previous.capability_registry_version,
        previous.policy_snapshot_version,
    ):
        return False
    return set(current.runtime_data_profile_refs) <= set(
        previous.runtime_data_profile_refs
    ) and set(current.source_binding_versions) <= set(previous.source_binding_versions)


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
