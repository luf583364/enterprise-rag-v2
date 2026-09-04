"""Versioned contracts crossing the Evidence -> Analysis boundary.

These DTOs deliberately carry no database, vector-store, tool, provider, or
delivery-framework objects.  Analysis receives one sealed Evidence revision
and the sufficiency decision that authorizes either a full or limited handoff.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.evidence import GovernedEvidenceBundle
from app.domain.agent_run.execution_result import (
    ArtifactRef,
    PlanRef,
    RequestRef,
    RuntimeRef,
    ScopeGrantRef,
)
from app.domain.agent_run.sufficiency import EvidenceSufficiencyDecision
from app.domain.query_routing.analysis_directive import (
    ANALYSIS_DIRECTIVE_SCHEMA_VERSION,
    AnalysisDirective,
    AnalysisKind,
    AnalysisOutputShape,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

__all__ = [
    "ANALYSIS_DIRECTIVE_SCHEMA_VERSION",
    "AnalysisDirective",
    "AnalysisKind",
    "AnalysisOutputShape",
]

ANALYSIS_BUDGET_SCHEMA_VERSION = "analysis-budget.v1"
SUFFICIENCY_DECISION_REF_SCHEMA_VERSION = "sufficiency-decision-ref.v1"
ANALYSIS_INPUT_SCHEMA_VERSION = "analysis-input.v1"
ANALYSIS_HANDOFF_DECISION_SCHEMA_VERSION = "analysis-handoff-decision.v1"

AnalysisHandoffMode = Literal["full", "limited"]
AnalysisHandoffOutcome = Literal[
    "accepted",
    "accepted_with_limitations",
    "not_ready",
    "refused",
]


class SufficiencyDecisionRef(ContractModel):
    schema_version: Literal[SUFFICIENCY_DECISION_REF_SCHEMA_VERSION] = (
        SUFFICIENCY_DECISION_REF_SCHEMA_VERSION
    )
    decision_id: ContractId
    decision_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class AnalysisBudget(ContractModel):
    schema_version: Literal[ANALYSIS_BUDGET_SCHEMA_VERSION] = ANALYSIS_BUDGET_SCHEMA_VERSION
    max_claims: int = Field(ge=1, le=1_024)
    max_comparison_cells: int = Field(ge=1, le=16_384)
    max_output_tokens: int = Field(ge=256, le=65_536)
    max_duration_ms: int = Field(ge=1, le=3_600_000)


class AnalysisInputV1(ContractModel):
    """The only ordinary-data input accepted by the future Analysis layer."""

    schema_version: Literal[ANALYSIS_INPUT_SCHEMA_VERSION] = ANALYSIS_INPUT_SCHEMA_VERSION
    analysis_input_id: ContractId
    request_ref: RequestRef
    plan_ref: PlanRef
    scope_grant_ref: ScopeGrantRef
    runtime_ref: RuntimeRef
    evidence_bundle_ref: ArtifactRef
    evidence_bundle_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    sufficiency_decision_ref: SufficiencyDecisionRef
    sufficiency_decision: EvidenceSufficiencyDecision
    directive: AnalysisDirective
    evidence: GovernedEvidenceBundle
    handoff_mode: AnalysisHandoffMode
    limitations: tuple[NonEmptyStr, ...] = ()
    budget: AnalysisBudget
    handoff_at: datetime

    @field_validator("handoff_at")
    @classmethod
    def _handoff_time_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Analysis handoff timestamp must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _handoff_is_closed_and_authorized(self) -> "AnalysisInputV1":
        bundle = self.evidence
        decision = self.sufficiency_decision
        actual_bundle_ref = ArtifactRef(
            artifact_id=bundle.bundle_id,
            revision=bundle.revision,
            artifact_hash=bundle.bundle_hash,
        )
        if (
            self.evidence_bundle_ref != actual_bundle_ref
            or self.evidence_bundle_hash != bundle.bundle_hash
        ):
            raise ValueError("Evidence Bundle ref or hash mismatch")
        if decision.bundle_ref != actual_bundle_ref or decision.bundle_hash != bundle.bundle_hash:
            raise ValueError("Sufficiency Decision must reference the handed-off Bundle")
        if self.sufficiency_decision_ref != SufficiencyDecisionRef(
            decision_id=decision.decision_id,
            decision_hash=decision.decision_hash,
        ):
            raise ValueError("Sufficiency Decision ref or hash mismatch")
        if self.request_ref != bundle.request_ref:
            raise ValueError("Analysis request ref must match Evidence Bundle")
        if self.plan_ref != bundle.plan_ref:
            raise ValueError("Analysis plan ref must match Evidence Bundle")
        if self.scope_grant_ref != bundle.scope_grant_ref:
            raise ValueError("Analysis ScopeGrant ref must match Evidence Bundle")
        if self.runtime_ref != bundle.runtime_ref:
            raise ValueError("Analysis runtime ref must match Evidence Bundle")
        if self.directive.analysis_kind in {"comparison", "document_analysis"}:
            requirement_subjects = {
                subject_ref
                for requirement in bundle.requirements
                if (
                    self.directive.analysis_kind != "document_analysis"
                    or requirement.evidence_kind == "temporary_attachment"
                )
                for subject_ref in requirement.subject_refs
            }
            subjects_are_covered = set(self.directive.subject_refs) <= requirement_subjects
            if self.directive.analysis_kind == "document_analysis":
                subjects_are_covered = (
                    bool(requirement_subjects)
                    and set(self.directive.subject_refs) == requirement_subjects
                )
            if not subjects_are_covered:
                raise ValueError("Analysis subjects must be declared by Evidence requirements")
        if decision.outcome not in {"sufficient", "stop_with_limitations"}:
            raise ValueError(f"Evidence outcome {decision.outcome!r} cannot enter Analysis")
        expected_mode: AnalysisHandoffMode = (
            "limited" if decision.outcome == "stop_with_limitations" else "full"
        )
        if self.handoff_mode != expected_mode:
            raise ValueError("Analysis handoff mode must match Evidence sufficiency outcome")
        if self.handoff_mode == "limited" and not self.limitations:
            raise ValueError("limited Analysis handoff requires limitations")
        if len(self.limitations) != len(set(self.limitations)):
            raise ValueError("Analysis limitations must be unique")
        if decision.assessed_at > self.handoff_at:
            raise ValueError("Analysis handoff cannot predate its sufficiency decision")
        if self.handoff_at >= self.scope_grant_ref.expires_at:
            raise ValueError("Analysis handoff requires an unexpired ScopeGrant")
        return self

    @property
    def analysis_input_hash(self) -> str:
        return canonical_sha256(self)


class AnalysisHandoffDecision(ContractModel):
    """Safe result of validating an Analysis boundary handoff."""

    schema_version: Literal[ANALYSIS_HANDOFF_DECISION_SCHEMA_VERSION] = (
        ANALYSIS_HANDOFF_DECISION_SCHEMA_VERSION
    )
    handoff_decision_id: ContractId
    request_ref: RequestRef
    plan_ref: PlanRef
    scope_grant_ref: ScopeGrantRef
    runtime_ref: RuntimeRef
    evidence_bundle_ref: ArtifactRef
    sufficiency_decision_ref: SufficiencyDecisionRef
    analysis_input_ref: ArtifactRef | None = None
    outcome: AnalysisHandoffOutcome
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)
    decided_at: datetime

    @field_validator("decided_at")
    @classmethod
    def _decision_time_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Analysis handoff decision timestamp must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _decision_is_closed(self) -> "AnalysisHandoffDecision":
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("Analysis handoff reason codes must be unique")
        accepted = self.outcome in {"accepted", "accepted_with_limitations"}
        if accepted != (self.analysis_input_ref is not None):
            raise ValueError(
                "accepted handoff requires an Analysis input ref and terminal handoff forbids one"
            )
        return self

    @property
    def decision_hash(self) -> str:
        return canonical_sha256(self)
