"""Query-specific candidate generation over admitted targeted attachment hits."""

from __future__ import annotations

import json
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.domain.agent_run.analysis import AnalysisInputV1
from app.domain.agent_run.analysis_candidates import (
    AnalysisBudgetUsageV1,
    AnalysisCandidateSetV1,
    AnalysisStrategyRefV1,
    CandidateClaimV1,
)
from app.domain.agent_run.analysis_strategy_ports import AnalysisStrategyPort
from app.domain.agent_run.attachment_semantic_analysis_ports import (
    AttachmentSemanticCompletionPort,
    AttachmentSemanticCompletionRequest,
)
from app.domain.agent_run.claims import ClaimScopeV2
from app.domain.context.temporary_attachment_scope import TEMPORARY_ATTACHMENT_TARGETED_GOAL
from app.domain.evidence.candidates import AttachmentRetrievedChunkSupportContentV1
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.query_routing.hashing import canonical_sha256


class _TargetedAnswerClaim(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    text: str = Field(min_length=1, max_length=16_000)
    evidence_ids: tuple[str, ...] = Field(min_length=1, max_length=8)

    @field_validator("evidence_ids")
    @classmethod
    def _evidence_ids_are_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("targeted answer claim Evidence IDs must be unique")
        return value


class _TargetedAnswerResponse(BaseModel):
    """The only accepted target-answer provider response shape."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    claims: tuple[_TargetedAnswerClaim, ...] = Field(min_length=1, max_length=8)


@dataclass(frozen=True)
class _TargetedEvidence:
    evidence_id: str
    content: AttachmentRetrievedChunkSupportContentV1
    scope: ClaimScopeV2


class AttachmentTargetedAnalysisStrategy:
    """Produce only Claims bound to selected targeted-hit Evidence.

    With no semantic completion port, the strategy may expose an exact matched
    excerpt as the answer candidate.  When a port is supplied, its strict
    structured answer is marked for semantic verification; unsupported model
    output therefore cannot become an answer merely by naming an Evidence ID.
    """

    strategy_id = "attachment-targeted-analysis"
    strategy_version = "v1"

    def __init__(self, completion: AttachmentSemanticCompletionPort | None = None) -> None:
        self._completion = completion

    def propose(self, analysis_input: AnalysisInputV1) -> AnalysisCandidateSetV1:
        evidence = _validate_targeted_input(analysis_input)
        if not evidence:
            return _terminal(
                analysis_input,
                reason_code="ATTACHMENT_TARGETED_RETRIEVAL_NO_HIT",
            )
        if self._completion is None:
            return self._exact_excerpt_candidates(analysis_input, evidence)
        return self._semantic_candidates(analysis_input, evidence)

    def _exact_excerpt_candidates(
        self,
        analysis_input: AnalysisInputV1,
        evidence: tuple[_TargetedEvidence, ...],
    ) -> AnalysisCandidateSetV1:
        claims = tuple(
            CandidateClaimV1(
                claim_id=_claim_id(analysis_input, item.evidence_id, item.content.text),
                statement_kind="fact",
                text=item.content.text,
                scope=item.scope,
                evidence_ids=(item.evidence_id,),
                verification_mode="exact_excerpt",
            )
            for item in evidence
        )
        return _ready(
            analysis_input,
            claims=claims,
            reason_code="ATTACHMENT_TARGETED_EXCERPT_CANDIDATES_READY",
        )

    def _semantic_candidates(
        self,
        analysis_input: AnalysisInputV1,
        evidence: tuple[_TargetedEvidence, ...],
    ) -> AnalysisCandidateSetV1:
        prompt = _targeted_answer_prompt(analysis_input, evidence)
        try:
            response = _TargetedAnswerResponse.model_validate_json(
                self._completion.complete(
                    AttachmentSemanticCompletionRequest(
                        operation="targeted_answer",
                        prompt=prompt,
                        max_output_tokens=min(1_536, analysis_input.budget.max_output_tokens),
                        timeout_ms=min(15_000, analysis_input.budget.max_duration_ms),
                    )
                )
            )
        except (ValidationError, ValueError, TypeError, json.JSONDecodeError):
            return _terminal(
                analysis_input,
                reason_code="ATTACHMENT_TARGETED_ANSWER_RESPONSE_INVALID",
            )
        except Exception:
            # The port must map provider specifics before crossing Analysis.
            return _terminal(
                analysis_input,
                reason_code="ATTACHMENT_TARGETED_ANSWER_PROVIDER_FAILED",
            )

        evidence_by_id = {item.evidence_id: item for item in evidence}
        claims: list[CandidateClaimV1] = []
        for item in response.claims:
            if not set(item.evidence_ids) <= set(evidence_by_id):
                return _terminal(
                    analysis_input,
                    reason_code="ATTACHMENT_TARGETED_ANSWER_EVIDENCE_OUT_OF_SCOPE",
                )
            cited = tuple(evidence_by_id[evidence_id] for evidence_id in item.evidence_ids)
            subject_refs = tuple(
                sorted({subject for entry in cited for subject in entry.scope.subject_refs})
            )
            if not subject_refs:
                return _terminal(
                    analysis_input,
                    reason_code="ATTACHMENT_TARGETED_ANSWER_EVIDENCE_OUT_OF_SCOPE",
                )
            first_scope = cited[0].scope
            claims.append(
                CandidateClaimV1(
                    claim_id=_claim_id(analysis_input, ":".join(item.evidence_ids), item.text),
                    statement_kind="fact",
                    text=item.text,
                    scope=ClaimScopeV2(
                        subject_refs=subject_refs,
                        entity_refs=first_scope.entity_refs,
                        period_start=first_scope.period_start,
                        period_end=first_scope.period_end,
                        data_as_of=first_scope.data_as_of,
                    ),
                    evidence_ids=item.evidence_ids,
                    verification_mode="semantic_entailment",
                )
            )
        if len(claims) > analysis_input.budget.max_claims:
            return _terminal(
                analysis_input,
                reason_code="ANALYSIS_CLAIM_BUDGET_EXCEEDED",
                required_claims=len(claims),
            )
        return _ready(
            analysis_input,
            claims=tuple(claims),
            reason_code="ATTACHMENT_TARGETED_ANSWER_CANDIDATES_READY",
        )


def _validate_targeted_input(analysis_input: AnalysisInputV1) -> tuple[_TargetedEvidence, ...]:
    directive = analysis_input.directive
    if directive.analysis_kind != "grounded_answer" or directive.goal_refs != (
        TEMPORARY_ATTACHMENT_TARGETED_GOAL,
    ):
        raise ValueError(
            "targeted attachment Analysis strategy requires the targeted grounded-answer Goal"
        )
    requested_refs = tuple(sorted(set(directive.subject_refs)))
    evidence: list[_TargetedEvidence] = []
    for item in analysis_input.evidence.items:
        content = item.candidate.content
        if not isinstance(content, AttachmentRetrievedChunkSupportContentV1):
            raise ValueError("targeted attachment Analysis accepts only targeted-hit Evidence")
        if item.candidate.scope_grant_ref != analysis_input.scope_grant_ref:
            raise ValueError("targeted attachment Evidence ScopeGrant mismatch")
        if item.candidate.subject_refs != requested_refs:
            raise ValueError("targeted attachment Evidence requested-universe mismatch")
        if content.retrieval_scope_attachment_refs != requested_refs:
            raise ValueError("targeted attachment retrieval universe scope mismatch")
        evidence.append(
            _TargetedEvidence(
                evidence_id=item.evidence_id,
                content=content,
                scope=ClaimScopeV2(
                    subject_refs=(content.attachment_ref,),
                    entity_refs=item.candidate.entity_refs,
                    period_start=item.candidate.temporal_scope.period_start,
                    period_end=item.candidate.temporal_scope.period_end,
                    data_as_of=item.candidate.freshness.data_as_of,
                ),
            )
        )
    return tuple(evidence)


def _targeted_answer_prompt(
    analysis_input: AnalysisInputV1,
    evidence: tuple[_TargetedEvidence, ...],
) -> str:
    blocks = "\n\n".join(
        "[evidence_id={id}; attachment={attachment}; locator={locator}]\n{text}".format(
            id=item.evidence_id,
            attachment=item.content.attachment_ref,
            locator=item.content.source_span or item.content.chunk_id,
            text=item.content.text,
        )
        for item in evidence
    )
    return (
        "Answer only the exact user question from the governed retrieval hits. "
        'Return strict JSON: {"claims":[{"text":string,"evidence_ids":[string]}]}. '
        "Every claim must cite one or more supplied evidence IDs. Do not assert absence.\n"
        f"Question: {analysis_input.directive.resolved_query}\n\n"
        f"Retrieval hits:\n{blocks}"
    )


def _ready(
    analysis_input: AnalysisInputV1,
    *,
    claims: tuple[CandidateClaimV1, ...],
    reason_code: str,
) -> AnalysisCandidateSetV1:
    limitations = tuple(
        dict.fromkeys(
            (*analysis_input.limitations, "ATTACHMENT_TARGETED_RETRIEVAL_PARTIAL_COVERAGE")
        )
    )
    fingerprint = canonical_sha256(
        {
            "analysis_input_hash": analysis_input.analysis_input_hash,
            "claims": [item.model_dump(mode="json") for item in claims],
            "limitations": limitations,
            "reason_code": reason_code,
        }
    )
    return AnalysisCandidateSetV1(
        candidate_set_id=f"attachment-targeted-candidates-{fingerprint[:24]}",
        analysis_input_ref=ArtifactRef(
            artifact_id=analysis_input.analysis_input_id,
            revision=1,
            artifact_hash=analysis_input.analysis_input_hash,
        ),
        analysis_input_hash=analysis_input.analysis_input_hash,
        strategy_ref=AnalysisStrategyRefV1(
            strategy_id=AttachmentTargetedAnalysisStrategy.strategy_id,
            strategy_version=AttachmentTargetedAnalysisStrategy.strategy_version,
            strategy_kind="targeted_attachment_answer",
            implementation_revision="v1",
        ),
        outcome="ready_with_limitations",
        claims=claims,
        budget_usage=AnalysisBudgetUsageV1(
            required_claims=len(claims),
            produced_claims=len(claims),
            required_comparison_cells=0,
            produced_comparison_cells=0,
            elapsed_ms=0,
        ),
        limitations=limitations,
        reason_codes=(reason_code,),
    )


def _terminal(
    analysis_input: AnalysisInputV1,
    *,
    reason_code: str,
    required_claims: int = 0,
) -> AnalysisCandidateSetV1:
    fingerprint = canonical_sha256(
        {
            "analysis_input_hash": analysis_input.analysis_input_hash,
            "reason_code": reason_code,
            "required_claims": required_claims,
        }
    )
    return AnalysisCandidateSetV1(
        candidate_set_id=f"attachment-targeted-candidates-{fingerprint[:24]}",
        analysis_input_ref=ArtifactRef(
            artifact_id=analysis_input.analysis_input_id,
            revision=1,
            artifact_hash=analysis_input.analysis_input_hash,
        ),
        analysis_input_hash=analysis_input.analysis_input_hash,
        strategy_ref=AnalysisStrategyRefV1(
            strategy_id=AttachmentTargetedAnalysisStrategy.strategy_id,
            strategy_version=AttachmentTargetedAnalysisStrategy.strategy_version,
            strategy_kind="targeted_attachment_answer",
            implementation_revision="v1",
        ),
        outcome="unsupported",
        budget_usage=AnalysisBudgetUsageV1(
            required_claims=required_claims,
            produced_claims=0,
            required_comparison_cells=0,
            produced_comparison_cells=0,
            elapsed_ms=0,
        ),
        reason_codes=(reason_code,),
    )


def _claim_id(analysis_input: AnalysisInputV1, evidence_key: str, text: str) -> str:
    return (
        "attachment-targeted-claim-"
        + canonical_sha256(
            {
                "analysis_input_hash": analysis_input.analysis_input_hash,
                "evidence_key": evidence_key,
                "text": text,
            }
        )[:24]
    )


assert isinstance(AttachmentTargetedAnalysisStrategy(), AnalysisStrategyPort)

__all__ = ["AttachmentTargetedAnalysisStrategy"]
