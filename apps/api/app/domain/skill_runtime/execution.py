"""Versioned E0 scope carried through the original native V2 Tool boundary."""

from typing import Literal

from pydantic import Field, model_validator

from app.domain.agent_run.execution_plan import ExecutionScopeBinding
from app.domain.agent_run.execution_result import PlanRef
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel
from app.domain.query_routing.analysis_directive import AnalysisDirective, AnalysisDirectiveDecision
from app.domain.skill_runtime.manifest import SkillPinV1


class SkillInvocationAuthorityV1(ContractModel):
    schema_version: Literal["skill-invocation-authority.v1"] = "skill-invocation-authority.v1"
    catalog_release_ref: VersionedArtifactRefV1
    skill_pin: SkillPinV1
    reviewed_binding_ref: VersionedArtifactRefV1
    source_package_ref: VersionedArtifactRefV1
    input_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    analysis_directive: AnalysisDirective
    analysis_directive_decision: AnalysisDirectiveDecision

    def to_node_inputs(self) -> dict[str, str]:
        authority = SkillInvocationAuthorityV1.model_validate(
            self.model_dump(
                include=set(SkillInvocationAuthorityV1.model_fields) - {"schema_version"}
            )
        )
        return {
            "skill_input_hash": self.input_hash,
            "skill_authority_hash": canonical_sha256(authority),
        }


class ReadOnlySkillScopeBindingV1(ExecutionScopeBinding, SkillInvocationAuthorityV1):
    schema_version: Literal["read-only-skill-scope-binding.v1"] = "read-only-skill-scope-binding.v1"
    plan_ref: PlanRef
    runtime_ref: RuntimeLineageRefV1
    row_policy_refs: tuple[VersionedArtifactRefV1, ...] = ()
    field_policy_refs: tuple[VersionedArtifactRefV1, ...] = ()

    @model_validator(mode="after")
    def _routing_authority(self):
        decision, directive = self.analysis_directive_decision, self.analysis_directive
        if (
            decision.outcome != "ready"
            or decision.directive_ref != directive.to_ref()
            or decision.route_plan_id != self.route_plan_id
            or decision.route_plan_revision != self.route_plan_revision
            or directive.subject_refs != self.authorized_source_ids
            or directive.analysis_kind != "grounded_answer"
            or directive.derivation == "legacy_fallback"
            or directive.completeness_policy != "allow_limited"
            or directive.dimension_ids
            or directive.dimension_requirements
            or not set(directive.requested_output_shapes) <= {"answer", "table"}
        ):
            raise ValueError("SKILL_ROUTING_AUTHORITY_MISMATCH")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=f"skill-scope:{self.request_ref.request_id}",
            revision=1,
            artifact_schema_version=self.schema_version,
            artifact_hash=canonical_sha256(self),
        )
