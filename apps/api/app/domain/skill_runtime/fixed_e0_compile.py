"""Immutable server-side contracts for first-version fixed E0 Skill compilation.

These contracts carry only already-authorized server artifacts. They are not a
model candidate, a Skill resolver, a Tool input, or a second execution graph.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.execution_plan import ExecutionPlan
from app.domain.agent_run.execution_result import RequestRef, RuntimeRef
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.skill_runtime.manifest import SkillPinV1
from app.domain.skill_runtime.knowledge_scope import KnowledgeSkillScopeV1

FIXED_E0_SKILL_COMPILE_REQUEST_V1_SCHEMA_VERSION = "fixed-e0-skill-compile-request.v1"
FIXED_E0_SKILL_PLAN_COMPILATION_V1_SCHEMA_VERSION = "fixed-e0-skill-plan-compilation.v1"


class _FixedE0SkillCompileRequestPayloadV1(ContractModel):
    compile_request_id: ContractId
    catalog_release_ref: VersionedArtifactRefV1
    skill_pin: SkillPinV1
    request_ref: RequestRef
    route_plan_id: ContractId
    route_plan_revision: int = Field(ge=1)
    route_plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    route_goal_type: ContractId
    scope_grant: AuthorizedScopeGrant
    runtime_ref: RuntimeRef
    source_binding_id: ContractId
    requested_at: datetime

    @field_validator("requested_at")
    @classmethod
    def _requested_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("requested_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _request_closure_matches_scope(self) -> "_FixedE0SkillCompileRequestPayloadV1":
        grant = self.scope_grant
        if (
            grant.request_id != self.request_ref.request_id
            or grant.trace_id != self.request_ref.trace_id
        ):
            raise ValueError("compile request ScopeGrant request/trace mismatch")
        if grant.actor_id != self.request_ref.actor_id:
            raise ValueError("compile request ScopeGrant actor mismatch")
        if grant.workspace != self.request_ref.workspace:
            raise ValueError("compile request ScopeGrant workspace mismatch")
        return self


class FixedE0SkillCompileRequestV1(_FixedE0SkillCompileRequestPayloadV1):
    """One exact, server-generated request to compile a reviewed fixed Skill."""

    schema_version: Literal[FIXED_E0_SKILL_COMPILE_REQUEST_V1_SCHEMA_VERSION] = (
        FIXED_E0_SKILL_COMPILE_REQUEST_V1_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values: object) -> "FixedE0SkillCompileRequestV1":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _FixedE0SkillCompileRequestPayloadV1.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "FixedE0SkillCompileRequestV1":
        payload = _FixedE0SkillCompileRequestPayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("fixed E0 Skill compile request content hash mismatch")
        return self


class _KnowledgeSkillCompilePayloadV2(_FixedE0SkillCompileRequestPayloadV1):
    knowledge_scope: KnowledgeSkillScopeV1

    @model_validator(mode="after")
    def _selected_scope_matches(self):
        if self.knowledge_scope.grant != self.scope_grant:
            raise ValueError("knowledge Skill compile grant mismatch")
        if self.source_binding_id != self.knowledge_scope.sources[0].source_id:
            raise ValueError("knowledge Skill representative source mismatch")
        self.knowledge_scope.require_current(self.requested_at)
        return self


class KnowledgeSkillCompileRequestV2(_KnowledgeSkillCompilePayloadV2):
    schema_version: Literal["knowledge-skill-compile-request.v2"] = (
        "knowledge-skill-compile-request.v2"
    )
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values: object) -> "KnowledgeSkillCompileRequestV2":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _KnowledgeSkillCompilePayloadV2.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_valid(self):
        payload = _KnowledgeSkillCompilePayloadV2.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("knowledge Skill compile request content hash mismatch")
        return self


class _FixedE0SkillPlanCompilationPayloadV1(ContractModel):
    compilation_id: ContractId
    compile_request_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    catalog_release_ref: VersionedArtifactRefV1
    skill_pin: SkillPinV1
    execution_plan: ExecutionPlan
    compiled_at: datetime

    @field_validator("compiled_at")
    @classmethod
    def _compiled_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("compiled_at must be timezone-aware")
        return value


class FixedE0SkillPlanCompilationV1(_FixedE0SkillPlanCompilationPayloadV1):
    """A sealed P2 record whose executable portion is only ``ExecutionPlan``."""

    schema_version: Literal[FIXED_E0_SKILL_PLAN_COMPILATION_V1_SCHEMA_VERSION] = (
        FIXED_E0_SKILL_PLAN_COMPILATION_V1_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values: object) -> "FixedE0SkillPlanCompilationV1":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _FixedE0SkillPlanCompilationPayloadV1.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "FixedE0SkillPlanCompilationV1":
        payload = _FixedE0SkillPlanCompilationPayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("fixed E0 Skill plan compilation content hash mismatch")
        return self
