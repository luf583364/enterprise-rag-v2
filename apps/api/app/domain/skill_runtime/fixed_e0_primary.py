"""Sealed P3 artifacts for the fixed E0 ExecutionBatch-first primary path.

The artifacts here are coordination references only.  They never carry a Tool
handle, raw provider result, model candidate, or a second execution graph.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.analysis_output import AnalysisOutputEnvelopeV1
from app.domain.agent_run.analysis_verification import AnalysisSnapshotBuildResultV2
from app.domain.agent_run.answer_view_model import AnswerViewModelV1
from app.domain.agent_run.delivery_v1 import DeliveryPlanV1
from app.domain.agent_run.evidence import EvidenceRequirementSpec
from app.domain.agent_run.execution_result import ArtifactRef, RequestRef
from app.domain.agent_run.state_v2 import AgentRunStateV2
from app.domain.agent_run.sufficiency import EvidenceSufficiencyDecision
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.analysis_directive import (
    AnalysisDirective,
    AnalysisDirectiveDecision,
)
from app.domain.query_routing.query_envelope import ContractId, ContractModel
from app.domain.query_routing.route_plan import RoutePlan
from app.domain.skill_runtime.fixed_e0_compile import (
    FixedE0SkillCompileRequestV1,
    FixedE0SkillPlanCompilationV1,
    KnowledgeSkillCompileRequestV2,
)

FIXED_E0_PRIMARY_CONTEXT_PACKET_V1 = "fixed-e0-primary-context-packet.v1"
FIXED_E0_ANALYSIS_REQUEST_V1 = "fixed-e0-analysis-request.v1"
FIXED_E0_ANALYSIS_ARTIFACT_V1 = "fixed-e0-analysis-artifact.v1"
FIXED_E0_DELIVERY_ARTIFACT_V1 = "fixed-e0-delivery-artifact.v1"
FIXED_E0_PRIMARY_RUN_RESULT_V1 = "fixed-e0-primary-run-result.v1"


class _FixedE0PrimaryContextPacketPayloadV1(ContractModel):
    context_packet_id: ContractId
    revision: int = Field(ge=1)
    request_ref: RequestRef
    compile_request: KnowledgeSkillCompileRequestV2 | FixedE0SkillCompileRequestV1
    compilation: FixedE0SkillPlanCompilationV1
    route_plan: RoutePlan
    analysis_directive: AnalysisDirective
    analysis_directive_decision: AnalysisDirectiveDecision
    evidence_requirements: tuple[EvidenceRequirementSpec, ...] = Field(min_length=1, max_length=32)
    locale: str = Field(default="zh-CN", min_length=2, max_length=32)
    timezone: str = Field(default="Asia/Shanghai", min_length=2, max_length=64)
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def _aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("fixed E0 primary context time must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _closure_is_exact(self) -> "_FixedE0PrimaryContextPacketPayloadV1":
        request = self.compile_request
        compilation = self.compilation
        plan = compilation.execution_plan
        if self.context_packet_id != self.request_ref.context_packet_id:
            raise ValueError("fixed E0 context packet id must match request")
        if self.revision != self.request_ref.context_packet_revision:
            raise ValueError("fixed E0 context packet revision must match request")
        if compilation.compile_request_hash != request.content_hash:
            raise ValueError("fixed E0 compilation does not bind its compile request")
        if (
            compilation.catalog_release_ref != request.catalog_release_ref
            or compilation.skill_pin != request.skill_pin
        ):
            raise ValueError("fixed E0 catalog or skill pin mismatch")
        if request.request_ref != self.request_ref:
            raise ValueError("fixed E0 primary compile request lineage mismatch")
        route_request = self.route_plan.request_ref
        if (
            route_request.request_id != self.request_ref.request_id
            or route_request.trace_id != self.request_ref.trace_id
            or route_request.query_envelope_hash != self.request_ref.query_envelope_hash
            or route_request.context_packet_id != self.request_ref.context_packet_id
            or route_request.context_packet_revision != self.request_ref.context_packet_revision
        ):
            raise ValueError("fixed E0 primary route request lineage mismatch")
        if (
            request.route_plan_id != self.route_plan.route_plan_id
            or request.route_plan_revision != self.route_plan.revision
            or request.route_plan_hash != canonical_sha256(self.route_plan)
        ):
            raise ValueError("fixed E0 primary route plan mismatch")
        if (
            self.analysis_directive_decision.outcome != "ready"
            or self.analysis_directive_decision.route_plan_id != self.route_plan.route_plan_id
            or self.analysis_directive_decision.route_plan_revision != self.route_plan.revision
            or self.analysis_directive_decision.directive_ref != self.analysis_directive.to_ref()
        ):
            raise ValueError("fixed E0 primary Analysis routing authority mismatch")
        binding = plan.scope_binding
        if binding is None:
            raise ValueError("fixed E0 primary plan must be scope-bound")
        if (
            binding.request_ref != self.request_ref
            or binding.scope_grant_ref != request.scope_grant.to_execution_ref()
        ):
            raise ValueError("fixed E0 primary plan scope mismatch")
        if binding.runtime_ref != request.runtime_ref:
            raise ValueError("fixed E0 primary runtime mismatch")
        requirement_ids = tuple(item.requirement_id for item in self.evidence_requirements)
        if len(requirement_ids) != len(set(requirement_ids)):
            raise ValueError("fixed E0 Evidence requirements must be unique")
        expected_requirements = (
            EvidenceRequirementSpec(
                requirement_id="knowledge-evidence",
                evidence_kind="document_support",
                minimum_distinct_items=1,
            ),
        )
        if self.evidence_requirements != expected_requirements:
            raise ValueError("fixed E0 Evidence requirements do not match the reviewed template")
        return self


class FixedE0PrimaryContextPacketV1(_FixedE0PrimaryContextPacketPayloadV1):
    schema_version: Literal[FIXED_E0_PRIMARY_CONTEXT_PACKET_V1] = FIXED_E0_PRIMARY_CONTEXT_PACKET_V1
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values: object) -> "FixedE0PrimaryContextPacketV1":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _FixedE0PrimaryContextPacketPayloadV1.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _hash_is_exact(self) -> "FixedE0PrimaryContextPacketV1":
        payload = _FixedE0PrimaryContextPacketPayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("fixed E0 primary context content hash mismatch")
        return self

    def to_ref(self) -> ArtifactRef:
        return ArtifactRef(
            artifact_id=self.context_packet_id,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )


class FixedE0AnalysisRequestV1(ContractModel):
    schema_version: Literal[FIXED_E0_ANALYSIS_REQUEST_V1] = FIXED_E0_ANALYSIS_REQUEST_V1
    analysis_request_id: ContractId
    context_packet_ref: ArtifactRef
    evidence_bundle_ref: ArtifactRef
    sufficiency_decision: EvidenceSufficiencyDecision
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def _request_time_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("fixed E0 analysis request time must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _decision_matches_bundle(self) -> "FixedE0AnalysisRequestV1":
        if self.sufficiency_decision.bundle_ref != self.evidence_bundle_ref:
            raise ValueError("fixed E0 analysis request bundle/decision mismatch")
        return self

    @property
    def content_hash(self) -> str:
        return canonical_sha256(self)

    def to_ref(self) -> ArtifactRef:
        return ArtifactRef(
            artifact_id=self.analysis_request_id,
            revision=1,
            artifact_hash=self.content_hash,
        )


class FixedE0AnalysisArtifactV1(ContractModel):
    schema_version: Literal[FIXED_E0_ANALYSIS_ARTIFACT_V1] = FIXED_E0_ANALYSIS_ARTIFACT_V1
    analysis_artifact_id: ContractId
    analysis_request_ref: ArtifactRef
    analysis_output: AnalysisOutputEnvelopeV1
    snapshot_result: AnalysisSnapshotBuildResultV2
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def _artifact_time_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("fixed E0 analysis artifact time must be timezone-aware")
        return value

    @property
    def content_hash(self) -> str:
        return canonical_sha256(self)

    def to_ref(self) -> ArtifactRef:
        return ArtifactRef(
            artifact_id=self.analysis_artifact_id,
            revision=1,
            artifact_hash=self.content_hash,
        )


class FixedE0DeliveryArtifactV1(ContractModel):
    schema_version: Literal[FIXED_E0_DELIVERY_ARTIFACT_V1] = FIXED_E0_DELIVERY_ARTIFACT_V1
    delivery_artifact_id: ContractId
    analysis_artifact_ref: ArtifactRef
    delivery_plan: DeliveryPlanV1
    answer_view: AnswerViewModelV1
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def _delivery_time_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("fixed E0 delivery artifact time must be timezone-aware")
        return value

    @property
    def content_hash(self) -> str:
        return canonical_sha256(self)

    def to_ref(self) -> ArtifactRef:
        return ArtifactRef(
            artifact_id=self.delivery_artifact_id,
            revision=1,
            artifact_hash=self.content_hash,
        )


class FixedE0PrimaryRunResultV1(ContractModel):
    """Typed Delivery exit for a completed fixed-E0 five-layer run.

    This is an application-facing result, not a new execution entry point.
    It makes the already-verified Delivery artifact available to the existing
    chat transport without exposing the request-scoped artifact resolver.
    """

    schema_version: Literal[FIXED_E0_PRIMARY_RUN_RESULT_V1] = FIXED_E0_PRIMARY_RUN_RESULT_V1
    state: AgentRunStateV2
    delivery_artifact: FixedE0DeliveryArtifactV1

    @model_validator(mode="after")
    def _is_completed_delivery_closure(self) -> "FixedE0PrimaryRunResultV1":
        if self.state.lifecycle not in {"delivery_ready", "delivery_ready_degraded"}:
            raise ValueError("fixed E0 result requires delivery-ready state")
        if self.state.next_action.action != "persist_delivery":
            raise ValueError("fixed E0 result requires persist-delivery next action")
        if (
            self.state.delivery_plan_ref is None
            or self.state.answer_view_ref is None
            or self.state.delivery_plan_ref.artifact_id
            != self.delivery_artifact.delivery_plan.delivery_plan_id
            or self.state.delivery_plan_ref.artifact_hash
            != self.delivery_artifact.delivery_plan.content_hash
            or self.state.answer_view_ref.artifact_id
            != self.delivery_artifact.answer_view.view_model_id
            or self.state.answer_view_ref.artifact_hash
            != self.delivery_artifact.answer_view.content_hash
        ):
            raise ValueError("fixed E0 result Delivery references do not match artifact")
        return self
