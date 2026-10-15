"""Explicit, candidate-kind-specific Evidence freshness assessment."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.evidence.candidates import EvidenceCandidate, EvidenceCandidateKind
from app.domain.agent_run.execution_result import Freshness, TemporalScope
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

FRESHNESS_ASSESSMENT_SCHEMA_VERSION = "evidence-freshness-assessment.v1"
FRESHNESS_POLICY_SCHEMA_VERSION = "evidence-freshness-policy.v1"

AdmissionEffect = Literal["accept", "accept_with_limitation", "reject"]

DOCUMENT_CONTENT_DATE_UNREVIEWED = "DOCUMENT_CONTENT_DATE_UNREVIEWED"


def is_undated_document_content(freshness: Freshness, temporal: TemporalScope) -> bool:
    """Only the server-bound content-only exception; never a known business date."""
    return (
        freshness.status == "unknown"
        and freshness.reason_code == DOCUMENT_CONTENT_DATE_UNREVIEWED
        and temporal == TemporalScope()
    )


class FreshnessRule(ContractModel):
    candidate_kind: EvidenceCandidateKind
    max_age_seconds: int | None = Field(default=None, ge=0)
    unknown_effect: Literal["accept_with_limitation", "reject"]
    allow_not_applicable: bool = False


class EvidenceFreshnessPolicy(ContractModel):
    schema_version: Literal[FRESHNESS_POLICY_SCHEMA_VERSION] = FRESHNESS_POLICY_SCHEMA_VERSION
    policy_id: ContractId
    policy_version: NonEmptyStr
    rules: tuple[FreshnessRule, ...] = Field(min_length=1)
    max_future_skew_seconds: int = Field(default=30, ge=0, le=300)

    @model_validator(mode="after")
    def _rule_kinds_are_unique(self) -> "EvidenceFreshnessPolicy":
        kinds = [rule.candidate_kind for rule in self.rules]
        if len(kinds) != len(set(kinds)):
            raise ValueError("freshness policy candidate kinds must be unique")
        return self

    @property
    def policy_hash(self) -> str:
        return canonical_sha256(self)


class FreshnessAssessment(ContractModel):
    schema_version: Literal[FRESHNESS_ASSESSMENT_SCHEMA_VERSION] = (
        FRESHNESS_ASSESSMENT_SCHEMA_VERSION
    )
    assessment_id: ContractId
    candidate_id: ContractId
    outcome: Literal[
        "known_current",
        "known_stale",
        "unknown",
        "not_applicable",
        "invalid_future",
        "rule_missing",
    ]
    admission_effect: AdmissionEffect
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)
    data_as_of: datetime | None = None
    age_seconds: int | None = Field(default=None, ge=0)
    policy_id: ContractId
    policy_version: NonEmptyStr
    assessed_at: datetime

    @field_validator("data_as_of", "assessed_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("freshness assessment timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _assessment_is_consistent(self) -> "FreshnessAssessment":
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("freshness reason codes must be unique")
        if self.outcome.startswith("known_") and self.data_as_of is None:
            raise ValueError("known freshness assessment requires data_as_of")
        if self.outcome not in {"known_current", "known_stale"} and self.age_seconds is not None:
            raise ValueError("only known freshness assessment may carry age_seconds")
        return self

    @property
    def assessment_hash(self) -> str:
        return canonical_sha256(self)


def default_freshness_policy() -> EvidenceFreshnessPolicy:
    """Keep cutoffs explicit; documents with unknown dates remain visible but limited."""

    return EvidenceFreshnessPolicy(
        policy_id="evidence-freshness-default",
        policy_version="v1",
        rules=(
            FreshnessRule(
                candidate_kind="business_record",
                unknown_effect="reject",
            ),
            FreshnessRule(
                candidate_kind="metric_observation",
                unknown_effect="reject",
            ),
            FreshnessRule(
                candidate_kind="document_support",
                unknown_effect="accept_with_limitation",
            ),
            FreshnessRule(
                candidate_kind="public_web_support",
                unknown_effect="accept_with_limitation",
            ),
            FreshnessRule(
                candidate_kind="attachment_chunk_support",
                unknown_effect="reject",
                allow_not_applicable=True,
            ),
            FreshnessRule(
                candidate_kind="attachment_retrieved_chunk_support",
                unknown_effect="reject",
                allow_not_applicable=True,
            ),
            FreshnessRule(
                candidate_kind="context_reference",
                unknown_effect="reject",
                allow_not_applicable=True,
            ),
        ),
    )


def assess_freshness(
    candidate: EvidenceCandidate,
    policy: EvidenceFreshnessPolicy,
    *,
    assessed_at: datetime,
) -> FreshnessAssessment:
    _require_aware(assessed_at)
    rule = next(
        (item for item in policy.rules if item.candidate_kind == candidate.candidate_kind),
        None,
    )
    freshness = candidate.freshness
    outcome: str
    effect: AdmissionEffect
    reasons: tuple[str, ...]
    age_seconds: int | None = None
    if rule is None:
        outcome = "rule_missing"
        effect = "reject"
        reasons = ("FRESHNESS_RULE_MISSING",)
    elif freshness.status == "known":
        assert freshness.data_as_of is not None
        if freshness.data_as_of > assessed_at + timedelta(seconds=policy.max_future_skew_seconds):
            outcome = "invalid_future"
            effect = "reject"
            reasons = ("FRESHNESS_DATA_AS_OF_IN_FUTURE",)
        else:
            age_seconds = max(0, int((assessed_at - freshness.data_as_of).total_seconds()))
            if rule.max_age_seconds is not None and age_seconds > rule.max_age_seconds:
                outcome = "known_stale"
                effect = "reject"
                reasons = ("FRESHNESS_MAX_AGE_EXCEEDED",)
            else:
                outcome = "known_current"
                effect = "accept"
                reasons = ("FRESHNESS_CURRENT",)
    elif freshness.status == "unknown":
        outcome = "unknown"
        effect = rule.unknown_effect
        reasons = tuple(
            dict.fromkeys(
                (
                    freshness.reason_code or "FRESHNESS_UNKNOWN",
                    "FRESHNESS_UNKNOWN_NOT_COVERED",
                )
            )
        )
    else:
        outcome = "not_applicable"
        if rule.allow_not_applicable:
            effect = "accept"
            reasons = (freshness.reason_code or "FRESHNESS_NOT_APPLICABLE",)
        else:
            effect = "reject"
            reasons = ("FRESHNESS_NOT_APPLICABLE_NOT_ALLOWED",)
    fingerprint = canonical_sha256(
        {
            "candidate_id": candidate.candidate_id,
            "candidate_hash": candidate.candidate_hash,
            "policy_hash": policy.policy_hash,
            "assessed_at": assessed_at.isoformat(),
            "outcome": outcome,
            "admission_effect": effect,
            "reason_codes": reasons,
        }
    )
    return FreshnessAssessment(
        assessment_id=f"freshness-{fingerprint[:24]}",
        candidate_id=candidate.candidate_id,
        outcome=outcome,
        admission_effect=effect,
        reason_codes=reasons,
        data_as_of=freshness.data_as_of,
        age_seconds=age_seconds,
        policy_id=policy.policy_id,
        policy_version=policy.policy_version,
        assessed_at=assessed_at,
    )


def _require_aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("assessment timestamp must be timezone-aware")
