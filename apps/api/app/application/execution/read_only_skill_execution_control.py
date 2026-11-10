"""Versioned E0 control closure reusing the original plan/ScopeGrant checks."""

from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, model_validator

from app.application.execution.execution_control_context import (
    ExecutionControlContext,
    ExecutionScopeViolation,
)
from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.query_routing.query_envelope import ContractModel
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.skill_runtime.execution import ReadOnlySkillScopeBindingV1


class ReadOnlySkillExecutionControlV1(ContractModel):
    schema_version: Literal["read-only-skill-execution-control.v1"] = (
        "read-only-skill-execution-control.v1"
    )
    legacy_control: ExecutionControlContext
    grant: AuthorizedScopeGrant
    binding: ReadOnlySkillScopeBindingV1
    validated_at: AwareDatetime

    @model_validator(mode="after")
    def _closed(self) -> "ReadOnlySkillExecutionControlV1":
        legacy = self.legacy_control.binding
        grant, bound = self.grant, self.binding
        if (
            grant.authorization_mode != "enforce"
            or grant.to_execution_ref() != legacy.scope_grant_ref
        ):
            raise ValueError("read-only skill requires the current enforced grant")
        if (
            bound.plan_ref != self.legacy_control.plan_ref
            or bound.request_ref != legacy.request_ref
        ):
            raise ValueError("skill scope must retain the original request and plan")
        if grant.actor_id != legacy.actor_id or grant.workspace != legacy.workspace:
            raise ValueError("skill actor/workspace mismatch")
        for field in (
            "route_plan_id",
            "route_plan_revision",
            "route_plan_hash",
            "scope_grant_ref",
            "actor_id",
            "role",
            "workspace",
            "authorized_capability_ids",
            "authorized_source_ids",
            "authorized_entity_ids",
            "knowledge_base_ids",
            "document_ids",
            "attachment_refs",
        ):
            if getattr(bound, field) != getattr(legacy, field):
                raise ValueError("skill scope cannot change original authorization")
        if any(node.inputs != bound.to_node_inputs() for node in self.plan.nodes):
            raise ValueError("SKILL_INVOCATION_AUTHORITY_MISMATCH")
        if any(
            (
                legacy.row_policy_refs,
                legacy.field_policy_refs,
                bound.row_policy_refs,
                bound.field_policy_refs,
                bound.authorized_entity_ids,
                bound.knowledge_base_ids,
                bound.document_ids,
                bound.attachment_refs,
            )
        ):
            raise ValueError("public E0 skill cannot carry enterprise data scope")
        lineage, runtime = bound.runtime_ref, legacy.runtime_ref
        if (
            lineage.release_id,
            lineage.capability_registry_version,
            lineage.policy_snapshot_version,
            lineage.source_binding_versions,
        ) != (
            runtime.release_id,
            runtime.capability_registry_version,
            runtime.policy_snapshot_version,
            (runtime.source_binding_version,),
        ) or tuple(ref.artifact_id for ref in lineage.runtime_data_profile_refs) != (
            runtime.runtime_data_profile_id,
        ):
            raise ValueError("skill runtime lineage mismatch")
        if not grant.issued_at <= self.validated_at < grant.expires_at:
            raise ValueError("skill grant expired")
        return self

    @property
    def plan(self):
        return self.legacy_control.plan

    def assert_can_invoke(
        self, node: ExecutionNode, *, at: datetime | None = None, **scope
    ) -> None:
        type(self).model_validate(self.model_dump())
        self.legacy_control.assert_can_invoke(node, at=at, **scope)
        if set(node.source_ids) != set(self.binding.authorized_source_ids):
            raise ExecutionScopeViolation("SKILL_SOURCE_SCOPE_MISMATCH")
