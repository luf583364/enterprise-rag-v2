"""Replaceable Analysis proposal and verification ports."""

from __future__ import annotations

from typing import Protocol, runtime_checkable
from collections.abc import Iterator

from app.domain.agent_run.analysis import AnalysisInputV1
from app.domain.agent_run.knowledge_goal_query_binding import KnowledgeGoalQueryBindingV1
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
from app.domain.agent_run.attachment_request_coverage import AttachmentRequestCoverageV1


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
class BatchSemanticEntailmentVerifierPort(Protocol):
    """Verify one dependency-ready group within the shared deadline, in input order."""

    verifier_id: str
    verifier_version: str

    def verify_many(
        self,
        claims: tuple[CandidateClaimV1, ...],
        evidence: GovernedEvidenceBundle,
        *,
        timeout_ms: int | None = None,
    ) -> tuple[SemanticVerificationDecisionV1, ...]: ...


@runtime_checkable
class IncrementalBatchSemanticEntailmentVerifierPort(Protocol):
    """Analysis-local batch completion; indices identify original claims, once each.

    Keep verify_many for consumers requiring a complete ordered receipt. Each
    yielded decision has already passed the same complete batch validation.
    """

    def verify_many_iter(
        self,
        claims: tuple[CandidateClaimV1, ...],
        evidence: GovernedEvidenceBundle,
        *,
        timeout_ms: int | None = None,
    ) -> Iterator[tuple[int, SemanticVerificationDecisionV1]]: ...


@runtime_checkable
class AnalysisScopedSemanticVerifierPort(Protocol):
    """Optional Analysis-local binding; returned verifier must not mutate shared state."""

    def for_analysis(self, analysis_input: AnalysisInputV1) -> SemanticEntailmentVerifierPort: ...


@runtime_checkable
class RequestCoverageVerifierPort(Protocol):
    """Review completeness against the same approved request, without changing its plan."""

    def review_request_coverage(
        self,
        analysis_input: AnalysisInputV1,
        candidates: AnalysisCandidateSetV1,
        *,
        timeout_ms: int | None = None,
    ) -> AttachmentRequestCoverageV1: ...


@runtime_checkable
class GoalQueryScopedAnalysisStrategyPort(Protocol):
    """Return a request-local strategy for an approved Goal, keeping the parent input."""

    def for_goal_query(self, binding: KnowledgeGoalQueryBindingV1) -> AnalysisStrategyPort: ...


@runtime_checkable
class GoalQueryScopedSemanticVerifierPort(Protocol):
    """Return a new verifier with the same approved question as proposal."""

    def for_goal_query(
        self,
        binding: KnowledgeGoalQueryBindingV1,
    ) -> SemanticEntailmentVerifierPort: ...


@runtime_checkable
class CalculationVerifierPort(Protocol):
    verifier_id: str
    verifier_version: str

    def verify(
        self,
        calculation: CandidateCalculationV1,
        evidence: GovernedEvidenceBundle,
    ) -> CalculationVerificationDecisionV1: ...
