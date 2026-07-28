"""Framework-neutral contracts for the Evidence -> Analysis handoff.

These contracts are orchestration data, not orchestration framework state.
Current services and a future graph runtime may project them into their own
state representation without changing the domain boundary.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.analysis import (
    AnalysisBudget,
    AnalysisDirective,
    AnalysisHandoffDecision,
    AnalysisHandoffOutcome,
    AnalysisInputV1,
    SufficiencyDecisionRef,
)
from app.domain.agent_run.evidence import GovernedEvidenceBundle
from app.domain.agent_run.execution_result import (
    ArtifactRef,
    PlanRef,
    RequestRef,
    RuntimeRef,
    ScopeGrantRef,
)
from app.domain.agent_run.state import NextAction
from app.domain.agent_run.sufficiency import EvidenceSufficiencyDecision
from app.domain.query_routing.analysis_directive import (
    AnalysisDirectiveDecision,
    AnalysisDirectiveDecisionRef,
    AnalysisDirectiveRef,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

ANALYSIS_HANDOFF_REQUEST_SCHEMA_VERSION = "analysis-handoff-request.v1"
ANALYSIS_HANDOFF_RESULT_SCHEMA_VERSION = "analysis-handoff-result.v1"
ANALYSIS_HANDOFF_STATE_PROJECTION_SCHEMA_VERSION = "analysis-handoff-state-projection.v1"
ANALYSIS_HANDOFF_REQUEST_V2_SCHEMA_VERSION = "analysis-handoff-request.v2"
ANALYSIS_HANDOFF_DECISION_V2_SCHEMA_VERSION = "analysis-handoff-decision.v2"
ANALYSIS_HANDOFF_RESULT_V2_SCHEMA_VERSION = "analysis-handoff-result.v2"
ANALYSIS_HANDOFF_STATE_PROJECTION_V2_SCHEMA_VERSION = "analysis-handoff-state-projection.v2"


class AnalysisHandoffRequestV1(ContractModel):
    """Closed inputs needed to make one deterministic handoff decision."""

    schema_version: Literal[ANALYSIS_HANDOFF_REQUEST_SCHEMA_VERSION] = (
        ANALYSIS_HANDOFF_REQUEST_SCHEMA_VERSION
    )
    idempotency_key: NonEmptyStr
    evidence: GovernedEvidenceBundle
    sufficiency_decision: EvidenceSufficiencyDecision
    directive: AnalysisDirective
    budget: AnalysisBudget
    limitations: tuple[NonEmptyStr, ...] = ()
    handoff_at: datetime

    @field_validator("handoff_at")
    @classmethod
    def _handoff_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Analysis handoff timestamp must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _request_is_closed(self) -> "AnalysisHandoffRequestV1":
        expected_bundle_ref = ArtifactRef(
            artifact_id=self.evidence.bundle_id,
            revision=self.evidence.revision,
            artifact_hash=self.evidence.bundle_hash,
        )
        decision = self.sufficiency_decision
        if (
            decision.bundle_ref != expected_bundle_ref
            or decision.bundle_hash != self.evidence.bundle_hash
        ):
            raise ValueError("Sufficiency Decision must reference the handed-off Bundle")
        if decision.assessed_at > self.handoff_at:
            raise ValueError("Analysis handoff cannot predate its sufficiency decision")
        if len(self.limitations) != len(set(self.limitations)):
            raise ValueError("Analysis handoff limitations must be unique")
        return self

    @property
    def request_hash(self) -> str:
        return canonical_sha256(self)


class AnalysisHandoffResultV1(ContractModel):
    """Typed normal outcome; only accepted results carry Analysis input."""

    schema_version: Literal[ANALYSIS_HANDOFF_RESULT_SCHEMA_VERSION] = (
        ANALYSIS_HANDOFF_RESULT_SCHEMA_VERSION
    )
    idempotency_key: NonEmptyStr
    request_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    decision: AnalysisHandoffDecision
    analysis_input: AnalysisInputV1 | None = None

    @model_validator(mode="after")
    def _result_is_closed(self) -> "AnalysisHandoffResultV1":
        accepted = self.decision.outcome in {
            "accepted",
            "accepted_with_limitations",
        }
        if accepted != (self.analysis_input is not None):
            raise ValueError("accepted handoff requires exactly one Analysis input")
        if self.analysis_input is None:
            if self.decision.analysis_input_ref is not None:
                raise ValueError("terminal handoff cannot reference an Analysis input")
            return self
        expected_ref = ArtifactRef(
            artifact_id=self.analysis_input.analysis_input_id,
            revision=1,
            artifact_hash=self.analysis_input.analysis_input_hash,
        )
        if self.decision.analysis_input_ref != expected_ref:
            raise ValueError("Handoff Decision must reference the returned Analysis input")
        if self.decision.request_ref != self.analysis_input.request_ref:
            raise ValueError("Handoff result request ref mismatch")
        if self.decision.plan_ref != self.analysis_input.plan_ref:
            raise ValueError("Handoff result plan ref mismatch")
        if self.decision.scope_grant_ref != self.analysis_input.scope_grant_ref:
            raise ValueError("Handoff result ScopeGrant ref mismatch")
        if self.decision.runtime_ref != self.analysis_input.runtime_ref:
            raise ValueError("Handoff result runtime ref mismatch")
        if self.decision.evidence_bundle_ref != self.analysis_input.evidence_bundle_ref:
            raise ValueError("Handoff result Evidence Bundle ref mismatch")
        if self.decision.sufficiency_decision_ref != self.analysis_input.sufficiency_decision_ref:
            raise ValueError("Handoff result Sufficiency Decision ref mismatch")
        return self

    @property
    def result_hash(self) -> str:
        return canonical_sha256(self)


AnalysisHandoffLifecycle = Literal[
    "ready_for_analysis",
    "delta_required",
    "refused",
]


class AnalysisHandoffStateProjectionV1(ContractModel):
    """Portable state update that current and graph runtimes may both consume."""

    schema_version: Literal[ANALYSIS_HANDOFF_STATE_PROJECTION_SCHEMA_VERSION] = (
        ANALYSIS_HANDOFF_STATE_PROJECTION_SCHEMA_VERSION
    )
    idempotency_key: NonEmptyStr
    handoff_result_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    target_lifecycle: AnalysisHandoffLifecycle
    next_action: NextAction
    evidence_bundle_ref: ArtifactRef
    sufficiency_decision_ref: SufficiencyDecisionRef
    analysis_input_ref: ArtifactRef | None = None
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _projection_is_closed(self) -> "AnalysisHandoffStateProjectionV1":
        expected_action = {
            "ready_for_analysis": {
                "continue_to_analysis",
                "continue_to_analysis_limited",
            },
            "delta_required": {"request_bounded_delta"},
            "refused": {"refuse"},
        }[self.target_lifecycle]
        if self.next_action.action not in expected_action:
            raise ValueError("handoff lifecycle does not match NextAction")
        ready = self.target_lifecycle == "ready_for_analysis"
        if ready != (self.analysis_input_ref is not None):
            raise ValueError("only analysis-ready projection carries Analysis input")
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("Analysis handoff projection reason codes must be unique")
        return self

    @property
    def projection_hash(self) -> str:
        return canonical_sha256(self)


class _AnalysisHandoffRequestPayloadV2(ContractModel):
    handoff_request_id: ContractId
    idempotency_key: NonEmptyStr
    evidence: GovernedEvidenceBundle
    sufficiency_decision: EvidenceSufficiencyDecision
    directive_decision: AnalysisDirectiveDecision
    directive: AnalysisDirective
    budget: AnalysisBudget
    limitations: tuple[NonEmptyStr, ...] = ()
    handoff_at: datetime

    @field_validator("handoff_at")
    @classmethod
    def _handoff_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Analysis handoff timestamp must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _request_is_closed(self) -> "_AnalysisHandoffRequestPayloadV2":
        expected_bundle_ref = ArtifactRef(
            artifact_id=self.evidence.bundle_id,
            revision=self.evidence.revision,
            artifact_hash=self.evidence.bundle_hash,
        )
        sufficiency = self.sufficiency_decision
        if (
            sufficiency.bundle_ref != expected_bundle_ref
            or sufficiency.bundle_hash != self.evidence.bundle_hash
        ):
            raise ValueError("Sufficiency Decision must reference the handed-off Bundle")
        if sufficiency.assessed_at > self.handoff_at:
            raise ValueError("Analysis handoff cannot predate its sufficiency decision")
        if len(self.limitations) != len(set(self.limitations)):
            raise ValueError("Analysis handoff limitations must be unique")

        routing_decision = self.directive_decision
        if routing_decision.outcome != "ready":
            raise ValueError("Analysis handoff requires a ready Routing directive decision")
        plan_ref = self.evidence.plan_ref
        if (
            routing_decision.route_plan_id != plan_ref.route_plan_id
            or routing_decision.route_plan_revision != plan_ref.route_plan_revision
        ):
            raise ValueError("Routing directive decision must reference the Evidence RoutePlan")
        if routing_decision.directive_ref != self.directive.to_ref():
            raise ValueError(
                "Routing Directive ref must match the handed-off Analysis Directive ref"
            )
        return self


class AnalysisHandoffRequestV2(_AnalysisHandoffRequestPayloadV2):
    """Self-verifying Evidence -> Analysis request with Routing authority."""

    schema_version: Literal[ANALYSIS_HANDOFF_REQUEST_V2_SCHEMA_VERSION] = (
        ANALYSIS_HANDOFF_REQUEST_V2_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create(cls, **values: object) -> "AnalysisHandoffRequestV2":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _AnalysisHandoffRequestPayloadV2.model_validate(values)
        return cls(
            **payload.model_dump(),
            content_hash=canonical_sha256(payload),
        )

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "AnalysisHandoffRequestV2":
        payload = _AnalysisHandoffRequestPayloadV2(
            **self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Analysis handoff request content hash mismatch")
        return self

    def to_ref(self) -> ArtifactRef:
        return ArtifactRef(
            artifact_id=self.handoff_request_id,
            revision=1,
            artifact_hash=self.content_hash,
        )


class AnalysisHandoffDecisionV2(ContractModel):
    """Safe decision that retains Routing and Handoff authority lineage."""

    schema_version: Literal[ANALYSIS_HANDOFF_DECISION_V2_SCHEMA_VERSION] = (
        ANALYSIS_HANDOFF_DECISION_V2_SCHEMA_VERSION
    )
    handoff_decision_id: ContractId
    handoff_request_ref: ArtifactRef
    request_ref: RequestRef
    plan_ref: PlanRef
    scope_grant_ref: ScopeGrantRef
    runtime_ref: RuntimeRef
    directive_decision_ref: AnalysisDirectiveDecisionRef
    directive_ref: AnalysisDirectiveRef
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
    def _decision_is_closed(self) -> "AnalysisHandoffDecisionV2":
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("Analysis handoff reason codes must be unique")
        accepted = self.outcome in {"accepted", "accepted_with_limitations"}
        if accepted != (self.analysis_input_ref is not None):
            raise ValueError(
                "accepted handoff requires an Analysis input ref and terminal handoff forbids one"
            )
        if (
            self.directive_decision_ref.route_plan_id != self.plan_ref.route_plan_id
            or self.directive_decision_ref.route_plan_revision != self.plan_ref.route_plan_revision
        ):
            raise ValueError("Directive Decision ref must match the Analysis RoutePlan")
        if self.directive_decision_ref.directive_ref != self.directive_ref:
            raise ValueError("Directive Decision ref must match the Analysis Directive ref")
        return self

    @property
    def decision_hash(self) -> str:
        return canonical_sha256(self)


class _AnalysisHandoffResultPayloadV2(ContractModel):
    handoff_result_id: ContractId
    idempotency_key: NonEmptyStr
    handoff_request_ref: ArtifactRef
    decision: AnalysisHandoffDecisionV2
    analysis_input: AnalysisInputV1 | None = None

    @model_validator(mode="after")
    def _result_is_closed(self) -> "_AnalysisHandoffResultPayloadV2":
        if self.decision.handoff_request_ref != self.handoff_request_ref:
            raise ValueError("Handoff Request ref mismatch")
        accepted = self.decision.outcome in {
            "accepted",
            "accepted_with_limitations",
        }
        if accepted != (self.analysis_input is not None):
            raise ValueError("accepted handoff requires exactly one Analysis input")
        if self.analysis_input is None:
            if self.decision.analysis_input_ref is not None:
                raise ValueError("terminal handoff cannot reference an Analysis input")
            return self

        analysis_input = self.analysis_input
        expected_input_ref = ArtifactRef(
            artifact_id=analysis_input.analysis_input_id,
            revision=1,
            artifact_hash=analysis_input.analysis_input_hash,
        )
        if self.decision.analysis_input_ref != expected_input_ref:
            raise ValueError("Handoff Decision must reference the returned Analysis input")
        if self.decision.directive_ref != analysis_input.directive.to_ref():
            raise ValueError("Handoff result Directive ref mismatch")
        comparisons = (
            (
                self.decision.request_ref,
                analysis_input.request_ref,
                "Handoff result request ref mismatch",
            ),
            (
                self.decision.plan_ref,
                analysis_input.plan_ref,
                "Handoff result plan ref mismatch",
            ),
            (
                self.decision.scope_grant_ref,
                analysis_input.scope_grant_ref,
                "Handoff result ScopeGrant ref mismatch",
            ),
            (
                self.decision.runtime_ref,
                analysis_input.runtime_ref,
                "Handoff result runtime ref mismatch",
            ),
            (
                self.decision.evidence_bundle_ref,
                analysis_input.evidence_bundle_ref,
                "Handoff result Evidence Bundle ref mismatch",
            ),
            (
                self.decision.sufficiency_decision_ref,
                analysis_input.sufficiency_decision_ref,
                "Handoff result Sufficiency Decision ref mismatch",
            ),
        )
        for actual, expected, message in comparisons:
            if actual != expected:
                raise ValueError(message)
        return self


class AnalysisHandoffResultV2(_AnalysisHandoffResultPayloadV2):
    """Self-verifying handoff result; no unverifiable naked request hash."""

    schema_version: Literal[ANALYSIS_HANDOFF_RESULT_V2_SCHEMA_VERSION] = (
        ANALYSIS_HANDOFF_RESULT_V2_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create(cls, **values: object) -> "AnalysisHandoffResultV2":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _AnalysisHandoffResultPayloadV2.model_validate(values)
        return cls(
            **payload.model_dump(),
            content_hash=canonical_sha256(payload),
        )

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "AnalysisHandoffResultV2":
        payload = _AnalysisHandoffResultPayloadV2(
            **self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Analysis handoff result content hash mismatch")
        return self

    def to_ref(self) -> ArtifactRef:
        return ArtifactRef(
            artifact_id=self.handoff_result_id,
            revision=1,
            artifact_hash=self.content_hash,
        )


class AnalysisHandoffStateProjectionV2(ContractModel):
    """Checkpoint-safe refs only; full evidence and directives stay out of state."""

    schema_version: Literal[ANALYSIS_HANDOFF_STATE_PROJECTION_V2_SCHEMA_VERSION] = (
        ANALYSIS_HANDOFF_STATE_PROJECTION_V2_SCHEMA_VERSION
    )
    idempotency_key: NonEmptyStr
    handoff_request_ref: ArtifactRef
    handoff_result_ref: ArtifactRef
    target_lifecycle: AnalysisHandoffLifecycle
    next_action: NextAction
    evidence_bundle_ref: ArtifactRef
    sufficiency_decision_ref: SufficiencyDecisionRef
    directive_decision_ref: AnalysisDirectiveDecisionRef
    analysis_input_ref: ArtifactRef | None = None
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _projection_is_closed(self) -> "AnalysisHandoffStateProjectionV2":
        expected_action = {
            "ready_for_analysis": {
                "continue_to_analysis",
                "continue_to_analysis_limited",
            },
            "delta_required": {"request_bounded_delta"},
            "refused": {"refuse"},
        }[self.target_lifecycle]
        if self.next_action.action not in expected_action:
            raise ValueError("handoff lifecycle does not match NextAction")
        ready = self.target_lifecycle == "ready_for_analysis"
        if ready != (self.analysis_input_ref is not None):
            raise ValueError("only analysis-ready projection carries Analysis input")
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("Analysis handoff projection reason codes must be unique")
        return self

    @property
    def projection_hash(self) -> str:
        return canonical_sha256(self)
