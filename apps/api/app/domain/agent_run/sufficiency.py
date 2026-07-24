"""Deterministic Evidence sufficiency decisions; no LLM, tool or memory access."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal, overload

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.domain.agent_run.evidence import (
    EvidenceBundle,
    GovernedEvidenceBundle,
    RequirementCoverage,
)
from app.domain.agent_run.execution_result import (
    ArtifactRef,
    PlanRef,
    RequestRef,
    RuntimeRef,
    ScopeGrantRef,
)
from app.domain.agent_run.state import NextAction
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

EVIDENCE_GAIN_SCHEMA_VERSION = "evidence-gain.v1"
SUFFICIENCY_CONTEXT_SCHEMA_VERSION = "evidence-sufficiency-context.v1"
EVIDENCE_SUFFICIENCY_DECISION_SCHEMA_VERSION = "evidence-sufficiency-decision.v1"

SufficiencyOutcomeV1 = Literal[
    "sufficient", "delta_required", "stop_with_limitations", "refused"
]


class EvidenceGain(ContractModel):
    """Safe comparison between two immutable Bundle revisions."""

    schema_version: Literal[EVIDENCE_GAIN_SCHEMA_VERSION] = EVIDENCE_GAIN_SCHEMA_VERSION
    previous_bundle_ref: ArtifactRef
    current_bundle_ref: ArtifactRef
    new_evidence_hashes: tuple[str, ...] = ()
    newly_covered_requirement_ids: tuple[ContractId, ...] = ()
    resolved_conflict_ids: tuple[ContractId, ...] = ()
    freshness_upgraded_requirement_ids: tuple[ContractId, ...] = ()

    @model_validator(mode="after")
    def _gain_refs_are_ordered_and_unique(self) -> "EvidenceGain":
        if (
            self.current_bundle_ref.artifact_id != self.previous_bundle_ref.artifact_id
            or self.current_bundle_ref.revision != self.previous_bundle_ref.revision + 1
        ):
            raise ValueError("Evidence gain requires adjacent revisions in one lineage")
        groups = (
            self.new_evidence_hashes,
            self.newly_covered_requirement_ids,
            self.resolved_conflict_ids,
            self.freshness_upgraded_requirement_ids,
        )
        if any(len(values) != len(set(values)) for values in groups):
            raise ValueError("Evidence gain fields must be unique")
        return self

    @property
    def has_gain(self) -> bool:
        return any(
            (
                self.new_evidence_hashes,
                self.newly_covered_requirement_ids,
                self.resolved_conflict_ids,
                self.freshness_upgraded_requirement_ids,
            )
        )

    @property
    def gain_hash(self) -> str:
        return canonical_sha256(self)


class SufficiencyEvaluationContext(ContractModel):
    schema_version: Literal[SUFFICIENCY_CONTEXT_SCHEMA_VERSION] = (
        SUFFICIENCY_CONTEXT_SCHEMA_VERSION
    )
    expected_bundle_ref: ArtifactRef
    request_ref: RequestRef
    plan_ref: PlanRef
    scope_grant_ref: ScopeGrantRef
    runtime_ref: RuntimeRef
    assessed_at: datetime
    delta_attempts_used: int = Field(ge=0, le=1)
    remaining_calls: int = Field(ge=0)
    remaining_elapsed_ms: int = Field(ge=0)
    evidence_gain: EvidenceGain | None = None
    leakage_risk_detected: bool = False

    @field_validator("assessed_at")
    @classmethod
    def _assessed_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("sufficiency assessed_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _delta_requires_gain(self) -> "SufficiencyEvaluationContext":
        if self.delta_attempts_used == 0 and self.evidence_gain is not None:
            raise ValueError("initial sufficiency evaluation cannot carry Evidence gain")
        if self.delta_attempts_used > 0 and self.evidence_gain is None:
            raise ValueError("post-delta sufficiency evaluation requires Evidence gain")
        if (
            self.evidence_gain is not None
            and self.evidence_gain.current_bundle_ref != self.expected_bundle_ref
        ):
            raise ValueError("Evidence gain must terminate at the expected bundle")
        return self


class EvidenceSufficiencyDecision(ContractModel):
    schema_version: Literal[EVIDENCE_SUFFICIENCY_DECISION_SCHEMA_VERSION] = (
        EVIDENCE_SUFFICIENCY_DECISION_SCHEMA_VERSION
    )
    decision_id: ContractId
    bundle_ref: ArtifactRef
    bundle_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    outcome: SufficiencyOutcomeV1
    requirement_coverage: tuple[RequirementCoverage, ...]
    unresolved_requirement_ids: tuple[ContractId, ...] = ()
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)
    next_action: NextAction
    assessed_at: datetime

    @field_validator("assessed_at")
    @classmethod
    def _decision_time_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("sufficiency decision timestamp must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _outcome_matches_action_and_coverage(self) -> "EvidenceSufficiencyDecision":
        action = {
            "sufficient": "continue_to_analysis",
            "delta_required": "request_bounded_delta",
            "stop_with_limitations": "continue_to_analysis_limited",
            "refused": "refuse",
        }[self.outcome]
        if self.next_action.action != action:
            raise ValueError("sufficiency outcome does not match NextAction")
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("sufficiency reason codes must be unique")
        coverage_unresolved = {
            item.requirement_id
            for item in self.requirement_coverage
            if item.status != "covered"
        }
        if self.outcome == "sufficient" and (
            self.unresolved_requirement_ids or coverage_unresolved
        ):
            raise ValueError("sufficient decision requires all requirements covered")
        if self.outcome in {"delta_required", "stop_with_limitations"} and set(
            self.unresolved_requirement_ids
        ) != coverage_unresolved:
            raise ValueError("unresolved requirements must match Bundle coverage")
        return self

    @property
    def decision_hash(self) -> str:
        return canonical_sha256(self)


def calculate_evidence_gain(
    previous: GovernedEvidenceBundle,
    current: GovernedEvidenceBundle,
) -> EvidenceGain:
    """Measure only material Evidence improvement, never revision metadata churn."""

    previous_ref = _bundle_ref(previous)
    current_ref = _bundle_ref(current)
    if current.parent_bundle_ref != previous_ref:
        raise ValueError("current Evidence Bundle does not reference previous revision")

    previous_hashes = {item.evidence_hash for item in previous.items}
    current_hashes = {item.evidence_hash for item in current.items}
    previous_coverage = {
        item.requirement_id: item.status for item in previous.requirement_coverage
    }
    current_coverage = {
        item.requirement_id: item.status for item in current.requirement_coverage
    }
    newly_covered = tuple(
        sorted(
            requirement_id
            for requirement_id, status in current_coverage.items()
            if status == "covered" and previous_coverage.get(requirement_id) != "covered"
        )
    )
    freshness_upgraded = tuple(
        sorted(
            requirement_id
            for requirement_id, status in current_coverage.items()
            if previous_coverage.get(requirement_id) == "limited"
            and status not in {"limited", "missing"}
        )
    )
    return EvidenceGain(
        previous_bundle_ref=previous_ref,
        current_bundle_ref=current_ref,
        new_evidence_hashes=tuple(sorted(current_hashes - previous_hashes)),
        newly_covered_requirement_ids=newly_covered,
        resolved_conflict_ids=tuple(
            sorted(
                {item.conflict_id for item in previous.conflicts}
                - {item.conflict_id for item in current.conflicts}
            )
        ),
        freshness_upgraded_requirement_ids=freshness_upgraded,
    )


class EvidenceSufficiencyJudge:
    """Checks only sealed contracts and emits a framework-neutral NextAction."""

    @overload
    def judge(
        self,
        bundle: GovernedEvidenceBundle,
        scope: SufficiencyEvaluationContext,
        *,
        new_evidence_available: bool = True,
    ) -> EvidenceSufficiencyDecision: ...

    @overload
    def judge(
        self,
        bundle: EvidenceBundle,
        scope: "SufficiencyScope",
        *,
        new_evidence_available: bool = True,
    ) -> "SufficiencyDecision": ...

    def judge(
        self,
        bundle: GovernedEvidenceBundle | EvidenceBundle,
        scope: SufficiencyEvaluationContext | "SufficiencyScope",
        *,
        new_evidence_available: bool = True,
    ) -> EvidenceSufficiencyDecision | "SufficiencyDecision":
        if isinstance(bundle, GovernedEvidenceBundle):
            if not isinstance(scope, SufficiencyEvaluationContext):
                raise TypeError("governed Bundle requires SufficiencyEvaluationContext")
            return self._judge_governed(bundle, scope)
        if not isinstance(scope, SufficiencyScope):
            raise TypeError("legacy Bundle requires SufficiencyScope")
        return _judge_legacy(bundle, scope, new_evidence_available=new_evidence_available)

    @staticmethod
    def _judge_governed(
        bundle: GovernedEvidenceBundle,
        context: SufficiencyEvaluationContext,
    ) -> EvidenceSufficiencyDecision:
        validated = GovernedEvidenceBundle.model_validate(bundle.model_dump())
        refusal_reasons = _governance_refusals(validated, context)
        unresolved = tuple(
            sorted(
                item.requirement_id
                for item in validated.requirement_coverage
                if item.status != "covered"
            )
        )
        if refusal_reasons:
            outcome: SufficiencyOutcomeV1 = "refused"
            reasons = refusal_reasons
        elif not unresolved:
            outcome = "sufficient"
            reasons = ("EVIDENCE_SUFFICIENT",)
        elif context.evidence_gain is not None and not context.evidence_gain.has_gain:
            outcome = "stop_with_limitations"
            reasons = ("DELTA_PRODUCED_NO_EVIDENCE_GAIN",)
        elif context.delta_attempts_used >= 1:
            outcome = "stop_with_limitations"
            reasons = ("DELTA_ATTEMPT_LIMIT_REACHED",)
        elif context.remaining_calls == 0 or context.remaining_elapsed_ms == 0:
            outcome = "stop_with_limitations"
            reasons = ("DELTA_BUDGET_UNAVAILABLE",)
        else:
            outcome = "delta_required"
            reasons = ("UNRESOLVED_EVIDENCE_REQUIRES_BOUNDED_DELTA",)

        action = {
            "sufficient": "continue_to_analysis",
            "delta_required": "request_bounded_delta",
            "stop_with_limitations": "continue_to_analysis_limited",
            "refused": "refuse",
        }[outcome]
        fingerprint = canonical_sha256(
            {
                "bundle_hash": validated.bundle_hash,
                "outcome": outcome,
                "unresolved": unresolved,
                "reasons": reasons,
                "assessed_at": context.assessed_at.isoformat(),
                "gain_hash": (
                    context.evidence_gain.gain_hash if context.evidence_gain else None
                ),
            }
        )
        return EvidenceSufficiencyDecision(
            decision_id=f"sufficiency-{fingerprint[:24]}",
            bundle_ref=_bundle_ref(validated),
            bundle_hash=validated.bundle_hash,
            outcome=outcome,
            requirement_coverage=validated.requirement_coverage,
            unresolved_requirement_ids=(
                () if outcome == "refused" else unresolved
            ),
            reason_codes=reasons,
            next_action=NextAction(
                action=action,
                reason_code=reasons[0],
                target_ref=validated.bundle_id,
            ),
            assessed_at=context.assessed_at,
        )


def _governance_refusals(
    bundle: GovernedEvidenceBundle,
    context: SufficiencyEvaluationContext,
) -> tuple[str, ...]:
    reasons: list[str] = []
    actual_ref = _bundle_ref(bundle)
    if actual_ref != context.expected_bundle_ref:
        reasons.append("EVIDENCE_BUNDLE_REF_OR_HASH_MISMATCH")
    if bundle.request_ref != context.request_ref:
        reasons.append("EVIDENCE_REQUEST_SCOPE_MISMATCH")
    if bundle.plan_ref != context.plan_ref:
        reasons.append("EVIDENCE_PLAN_SCOPE_MISMATCH")
    if bundle.scope_grant_ref != context.scope_grant_ref:
        reasons.append("EVIDENCE_SCOPE_GRANT_MISMATCH")
    if bundle.runtime_ref != context.runtime_ref:
        reasons.append("EVIDENCE_RUNTIME_SCOPE_MISMATCH")
    if context.assessed_at >= context.scope_grant_ref.expires_at:
        reasons.append("EVIDENCE_SCOPE_GRANT_EXPIRED")
    if context.leakage_risk_detected:
        reasons.append("EVIDENCE_DATA_LEAKAGE_RISK")
    if any(item.candidate.data_classification == "restricted" for item in bundle.items):
        reasons.append("RESTRICTED_EVIDENCE_IN_ORDINARY_BUNDLE")
    return tuple(dict.fromkeys(reasons))


def _bundle_ref(bundle: GovernedEvidenceBundle) -> ArtifactRef:
    return ArtifactRef(
        artifact_id=bundle.bundle_id,
        revision=bundle.revision,
        artifact_hash=bundle.bundle_hash,
    )


# Legacy DTOs remain only for the still-authoritative pre-cutover path.
SufficiencyOutcome = Literal[
    "sufficient", "requery", "clarify", "conflict", "stop_with_limitations"
]


class SufficiencyScope(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    permission_scope: str
    entity_refs: list[str] = Field(default_factory=list)
    period_start: date | None = None
    period_end: date | None = None
    minimum_data_as_of: datetime | None = None


class SufficiencyDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    outcome: SufficiencyOutcome
    requirement_coverage: dict[str, Literal["covered", "missing"]]
    missing_requirement_ids: list[str] = Field(default_factory=list)
    reason_codes: list[str] = Field(default_factory=list)


def _judge_legacy(
    bundle: EvidenceBundle,
    scope: SufficiencyScope,
    *,
    new_evidence_available: bool,
) -> SufficiencyDecision:
    if _legacy_scope_mismatch(bundle, scope):
        return SufficiencyDecision(
            outcome="clarify",
            requirement_coverage=bundle.requirement_coverage,
            reason_codes=["EVIDENCE_SCOPE_MISMATCH"],
        )
    if _legacy_conflict(bundle):
        return SufficiencyDecision(
            outcome="conflict",
            requirement_coverage=bundle.requirement_coverage,
            reason_codes=["EVIDENCE_NUMERIC_CONFLICT"],
        )
    missing = [
        requirement_id
        for requirement_id, status in bundle.requirement_coverage.items()
        if status != "covered"
    ]
    if not missing:
        return SufficiencyDecision(
            outcome="sufficient", requirement_coverage=bundle.requirement_coverage
        )
    if not new_evidence_available:
        return SufficiencyDecision(
            outcome="stop_with_limitations",
            requirement_coverage=bundle.requirement_coverage,
            missing_requirement_ids=missing,
            reason_codes=["NO_NEW_EVIDENCE_AVAILABLE"],
        )
    return SufficiencyDecision(
        outcome="requery",
        requirement_coverage=bundle.requirement_coverage,
        missing_requirement_ids=missing,
        reason_codes=["REQUIREMENT_EVIDENCE_MISSING"],
    )


def _legacy_scope_mismatch(bundle: EvidenceBundle, scope: SufficiencyScope) -> bool:
    return any(
        item.permission_scope != scope.permission_scope
        or item.entity_refs != scope.entity_refs
        or item.period_start != scope.period_start
        or item.period_end != scope.period_end
        or item.data_as_of is None
        or (
            scope.minimum_data_as_of is not None
            and item.data_as_of < scope.minimum_data_as_of
        )
        for item in bundle.items
    )


def _legacy_conflict(bundle: EvidenceBundle) -> bool:
    values: dict[tuple[str, str], set[str]] = {}
    for item in bundle.items:
        content = item.content
        result = content.get("result") if isinstance(content, dict) else None
        kpis = result.get("kpis") if isinstance(result, dict) else None
        if not isinstance(kpis, list):
            continue
        for kpi in kpis:
            if isinstance(kpi, dict) and kpi.get("id") is not None and kpi.get("value") is not None:
                values.setdefault((item.requirement_id, str(kpi["id"])), set()).add(
                    str(kpi["value"])
                )
    return any(len(distinct) > 1 for distinct in values.values())
