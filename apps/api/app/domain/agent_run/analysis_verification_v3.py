"""Unique deterministic fact-verification kernel for the V2 Analysis slice."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.analysis_candidates import (
    AnalysisCandidateSetV2,
    CandidateFactV2,
    analytics_fact_text,
    structural_analysis_strategy_ref_v2,
)
from app.domain.agent_run.analysis_input_v2 import AnalysisInputV2
from app.domain.agent_run.claims import (
    ClaimRejectionV2,
    EvidenceReferenceV2,
    VerifiedClaimV2,
)
from app.domain.agent_run.evidence_v2 import GovernedEvidenceItemV2
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.tokens.estimator import estimate_tokens

ANALYSIS_VERIFICATION_RESULT_V3_SCHEMA_VERSION = "analysis-verification-result.v3"
AnalysisVerificationOutcomeV3 = Literal[
    "verified",
    "verified_with_limitations",
    "budget_exceeded",
    "refused",
]


class AnalysisVerificationResultV3(ContractModel):
    """Fact-only deterministic verification result for AnalysisInputV2."""

    schema_version: Literal[ANALYSIS_VERIFICATION_RESULT_V3_SCHEMA_VERSION] = (
        ANALYSIS_VERIFICATION_RESULT_V3_SCHEMA_VERSION
    )
    verification_result_id: ContractId
    revision: int = Field(default=1, ge=1)
    analysis_input_ref: VersionedArtifactRefV1
    candidate_set_ref: VersionedArtifactRefV1
    outcome: AnalysisVerificationOutcomeV3
    verified_claims: tuple[VerifiedClaimV2, ...] = ()
    rejected_claims: tuple[ClaimRejectionV2, ...] = ()
    evidence_refs: tuple[EvidenceReferenceV2, ...] = ()
    limitations: tuple[NonEmptyStr, ...] = ()
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)
    data_as_of: datetime | None = None

    @field_validator("data_as_of")
    @classmethod
    def _data_as_of_is_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("Analysis V3 data_as_of must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _verification_is_closed(self) -> "AnalysisVerificationResultV3":
        groups = (
            tuple(item.claim_id for item in self.verified_claims),
            tuple(item.claim_id for item in self.rejected_claims),
            tuple(item.evidence_id for item in self.evidence_refs),
            self.limitations,
            self.reason_codes,
        )
        if any(len(group) != len(set(group)) for group in groups):
            raise ValueError("Analysis V3 verification values must be unique")
        if {item.claim_id for item in self.verified_claims} & {
            item.claim_id for item in self.rejected_claims
        }:
            raise ValueError("Analysis V3 verified and rejected Claim IDs overlap")
        evidence = {item.evidence_id: item for item in self.evidence_refs}
        if any(
            evidence.get(reference.evidence_id) != reference
            for claim in self.verified_claims
            for reference in claim.evidence_refs
        ):
            raise ValueError("Analysis V3 Claim references undeclared Evidence")
        verified = self.outcome in {"verified", "verified_with_limitations"}
        if verified != bool(self.verified_claims):
            raise ValueError("Analysis V3 verified outcome requires verified Claims")
        if verified != (self.data_as_of is not None):
            raise ValueError("Analysis V3 verified outcome requires one data_as_of")
        if self.outcome == "verified" and self.limitations:
            raise ValueError("fully verified Analysis V3 cannot carry limitations")
        if self.outcome == "verified_with_limitations" and not self.limitations:
            raise ValueError("limited Analysis V3 requires limitations")
        return self

    @property
    def verification_result_hash(self) -> str:
        return canonical_sha256(self)

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.verification_result_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.verification_result_hash,
        )


def verify_analysis_facts_v3(
    analysis_input: AnalysisInputV2,
    candidates: AnalysisCandidateSetV2,
    *,
    revalidate: bool = True,
) -> AnalysisVerificationResultV3:
    """Return the sole deterministic V3 verification result.

    Boundary callers use the default rebuilding path. A containing contract
    that has just rebuilt both embedded artifacts may skip only that duplicate
    parse; every semantic, member-hash and budget check below still runs.
    """

    if revalidate:
        analysis_input = AnalysisInputV2.model_validate(
            analysis_input.model_dump(mode="python", round_trip=True)
        )
        candidates = AnalysisCandidateSetV2.model_validate(
            candidates.model_dump(mode="python", round_trip=True)
        )
    _validate_candidate_binding(analysis_input, candidates)
    if candidates.strategy_ref != structural_analysis_strategy_ref_v2():
        raise ValueError("Analysis V2 Candidate strategy ref is not approved")
    if candidates.outcome == "budget_exceeded":
        return _build_result(
            analysis_input,
            candidates,
            outcome="budget_exceeded",
            reason_codes=candidates.reason_codes,
        )
    if candidates.outcome == "unsupported":
        return _build_result(
            analysis_input,
            candidates,
            outcome="refused",
            reason_codes=candidates.reason_codes,
        )

    try:
        data_as_of = analysis_input.evidence_data_as_of()
    except ValueError:
        return _build_result(
            analysis_input,
            candidates,
            outcome="refused",
            reason_codes=("ANALYSIS_V2_DATA_AS_OF_UNRESOLVED",),
        )
    evidence = {item.evidence_id: item for item in analysis_input.evidence.items}
    expected_fact_keys = {
        (item.evidence_id, item.candidate.content.observation.observation_id)
        for item in analysis_input.evidence.items
        if item.candidate.content.observation.null_state == "present"
    }
    actual_fact_keys = {
        (item.evidence_ref.evidence_id, item.observation_id) for item in candidates.facts
    }
    expected_limitations = set(analysis_input.limitations)
    if len(expected_fact_keys) != len(analysis_input.evidence.items):
        expected_limitations.add("ANALYSIS_OBSERVATION_VALUE_MISSING")
    required_tokens = sum(estimate_tokens(item.text) for item in candidates.facts)
    budget_closed = (
        candidates.budget_usage.required_claims == len(candidates.facts)
        and candidates.budget_usage.produced_claims == len(candidates.facts)
        and candidates.budget_usage.required_output_tokens == required_tokens
        and candidates.budget_usage.produced_output_tokens == required_tokens
        and candidates.budget_usage.required_claims <= analysis_input.budget.max_claims
        and required_tokens <= analysis_input.budget.max_output_tokens
        and candidates.budget_usage.elapsed_ms <= analysis_input.budget.max_duration_ms
    )
    set_closed = (
        len(candidates.facts) == len(actual_fact_keys) == len(expected_fact_keys)
        and actual_fact_keys == expected_fact_keys
        and set(candidates.limitations) == expected_limitations
        and budget_closed
    )

    rejected: list[ClaimRejectionV2] = []
    verified: list[VerifiedClaimV2] = []
    for fact in candidates.facts:
        reason = _verify_fact(fact, evidence, analysis_input, data_as_of=data_as_of)
        if reason is not None:
            rejected.append(
                ClaimRejectionV2(
                    claim_id=fact.claim_id,
                    statement_kind="fact",
                    text=fact.text,
                    reason_code=reason,
                    evidence_ids=(fact.evidence_ref.evidence_id,),
                )
            )
            continue
        verified.append(
            VerifiedClaimV2(
                claim_id=fact.claim_id,
                statement_kind="fact",
                text=fact.text,
                scope=fact.scope,
                evidence_refs=(fact.evidence_ref,),
                verification_reason_code="ANALYSIS_EXACT_OBSERVATION_VERIFIED",
            )
        )

    if not set_closed or rejected or len(verified) != len(candidates.facts):
        if not rejected:
            rejected = [
                ClaimRejectionV2(
                    claim_id=item.claim_id,
                    statement_kind="fact",
                    text=item.text,
                    reason_code="ANALYSIS_V2_CANDIDATE_SET_NOT_CLOSED",
                    evidence_ids=(item.evidence_ref.evidence_id,),
                )
                for item in candidates.facts
            ]
        return _build_result(
            analysis_input,
            candidates,
            outcome="refused",
            rejected_claims=tuple(rejected),
            reason_codes=("ANALYSIS_V2_FACT_VERIFICATION_FAILED",),
        )
    evidence_refs = tuple(
        EvidenceReferenceV2(
            evidence_id=item.evidence_id,
            evidence_hash=item.evidence_hash,
            requirement_id=item.candidate.requirement_id,
        )
        for item in analysis_input.evidence.items
    )
    limitations = tuple(sorted(expected_limitations))
    return _build_result(
        analysis_input,
        candidates,
        outcome="verified_with_limitations" if limitations else "verified",
        verified_claims=tuple(verified),
        evidence_refs=evidence_refs,
        limitations=limitations,
        reason_codes=(
            "ANALYSIS_V2_FACTS_VERIFIED_WITH_LIMITATIONS"
            if limitations
            else "ANALYSIS_V2_FACTS_VERIFIED",
        ),
        data_as_of=data_as_of,
    )


def _validate_candidate_binding(
    analysis_input: AnalysisInputV2,
    candidates: AnalysisCandidateSetV2,
) -> None:
    if candidates.analysis_input_ref != analysis_input.to_ref():
        raise ValueError("Analysis V2 Candidate Set input ref mismatch")
    if candidates.analysis_input_hash != analysis_input.content_hash:
        raise ValueError("Analysis V2 Candidate Set input hash mismatch")


def _verify_fact(
    fact: CandidateFactV2,
    evidence: dict[str, GovernedEvidenceItemV2],
    analysis_input: AnalysisInputV2,
    *,
    data_as_of: datetime,
) -> str | None:
    item = evidence.get(fact.evidence_ref.evidence_id)
    if item is None:
        return "ANALYSIS_V2_EVIDENCE_MISSING"
    expected_ref = EvidenceReferenceV2(
        evidence_id=item.evidence_id,
        evidence_hash=item.evidence_hash,
        requirement_id=item.candidate.requirement_id,
    )
    if fact.evidence_ref != expected_ref:
        return "ANALYSIS_V2_EVIDENCE_IDENTITY_MISMATCH"
    coverage = next(
        (
            value
            for value in analysis_input.evidence.requirement_coverage
            if value.requirement_id == item.candidate.requirement_id
        ),
        None,
    )
    if (
        coverage is None
        or item.evidence_id not in coverage.matching_item_ids
        or item.evidence_id not in {*coverage.qualified_item_ids, *coverage.limited_item_ids}
    ):
        return "ANALYSIS_V2_REQUIREMENT_COVERAGE_MISMATCH"
    observation = item.candidate.content.observation
    expected_limitations = tuple(
        dict.fromkeys(
            (
                *item.candidate.warning_codes,
                *item.candidate.limitation_codes,
                *item.admission_limitation_codes,
                *observation.limitation_codes,
            )
        )
    )
    expected_text = (
        analytics_fact_text(
            metric_id=observation.metric_id,
            metric_definition_version=observation.metric_definition_version,
            period_start=observation.period_start,
            value_decimal=observation.value_decimal,
            unit_code=observation.unit_code,
            unit_semantics_status=observation.unit_semantics_status,
        )
        if observation.value_decimal is not None
        else ""
    )
    exact = (
        observation.null_state == "present"
        and observation.value_decimal is not None
        and fact.observation_id == observation.observation_id
        and fact.observation_member_hash == item.candidate.observation_member_hash
        and fact.observation_member_hash == canonical_sha256(observation)
        and fact.metric_id == observation.metric_id
        and fact.metric_definition_version == observation.metric_definition_version
        and type(fact.value_decimal) is type(observation.value_decimal)
        and fact.value_decimal == observation.value_decimal
        and fact.unit_code == observation.unit_code
        and fact.unit_semantics_status == observation.unit_semantics_status
        and fact.period_start == observation.period_start
        and fact.period_end == observation.period_end
        and fact.timezone == observation.timezone
        and fact.dimension_coordinates == observation.dimension_coordinates
        and fact.limitation_codes == expected_limitations
        and fact.text == expected_text
        and fact.scope.subject_refs == item.candidate.subject_refs
        and fact.scope.entity_refs == ()
        and fact.scope.period_start == observation.period_start
        and fact.scope.period_end == observation.period_end
        and fact.scope.data_as_of == data_as_of
        and coverage.metric_id == observation.metric_id
        and coverage.metric_definition_version == observation.metric_definition_version
        and coverage.required_period_start <= observation.period_start
        and coverage.required_period_end >= observation.period_end
    )
    return None if exact else "ANALYSIS_V2_OBSERVATION_CLOSURE_MISMATCH"


def _build_result(
    analysis_input: AnalysisInputV2,
    candidates: AnalysisCandidateSetV2,
    *,
    outcome: AnalysisVerificationOutcomeV3,
    verified_claims: tuple[VerifiedClaimV2, ...] = (),
    rejected_claims: tuple[ClaimRejectionV2, ...] = (),
    evidence_refs: tuple[EvidenceReferenceV2, ...] = (),
    limitations: tuple[str, ...] = (),
    reason_codes: tuple[str, ...],
    data_as_of: datetime | None = None,
) -> AnalysisVerificationResultV3:
    fingerprint = canonical_sha256(
        {
            "analysis_input_ref": analysis_input.to_ref().model_dump(mode="json"),
            "candidate_set_ref": candidates.to_ref().model_dump(mode="json"),
            "outcome": outcome,
            "verified_claims": [item.model_dump(mode="json") for item in verified_claims],
            "rejected_claims": [item.model_dump(mode="json") for item in rejected_claims],
            "limitations": limitations,
            "reason_codes": reason_codes,
            "data_as_of": data_as_of.isoformat() if data_as_of is not None else None,
        }
    )
    return AnalysisVerificationResultV3(
        verification_result_id=f"analysis-verification-{fingerprint[:24]}",
        analysis_input_ref=analysis_input.to_ref(),
        candidate_set_ref=candidates.to_ref(),
        outcome=outcome,
        verified_claims=verified_claims,
        rejected_claims=rejected_claims,
        evidence_refs=evidence_refs,
        limitations=limitations,
        reason_codes=reason_codes,
        data_as_of=data_as_of,
    )
