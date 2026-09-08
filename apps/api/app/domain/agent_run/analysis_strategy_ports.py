"""Replaceable Analysis proposal and verification ports."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.domain.agent_run.analysis import AnalysisInputV1
from app.domain.agent_run.analysis_candidates import (
    AnalysisCandidateSetV1,
    CandidateCalculationV1,
    CandidateClaimV1,
)
from app.domain.agent_run.evidence import GovernedEvidenceBundle
from app.domain.agent_run.analysis_verification import (
    CalculationVerificationDecisionV1,
    SemanticVerificationDecisionV1,
)


@runtime_checkable
class AnalysisStrategyPort(Protocol):
    strategy_id: str
    strategy_version: str

    def propose(self, analysis_input: AnalysisInputV1) -> AnalysisCandidateSetV1: ...


@runtime_checkable
class SemanticEntailmentVerifierPort(Protocol):
    """Independently check candidate text, including premise-bound interpretations.

    Verified premises establish eligibility, not textual support. Every new
    assertion and material number must still be supported by the bound Evidence.
    Provider errors must never be returned as a successful support decision.
    """

    verifier_id: str
    verifier_version: str

    def verify(
        self,
        claim: CandidateClaimV1,
        evidence: GovernedEvidenceBundle,
        *,
        timeout_ms: int | None = None,
    ) -> SemanticVerificationDecisionV1: ...


@runtime_checkable
class CalculationVerifierPort(Protocol):
    verifier_id: str
    verifier_version: str

    def verify(
        self,
        calculation: CandidateCalculationV1,
        evidence: GovernedEvidenceBundle,
    ) -> CalculationVerificationDecisionV1: ...
