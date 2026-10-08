"""Request-scoped knowledge Analysis for the new Goal path."""

import time
from collections.abc import Callable

from app.application.claim_verifier_v2 import SEMANTIC_VERIFICATION_INCOMPLETE_REASONS
from app.application.goal_analysis_handoff import verify_goal_exact_excerpt_claim
from app.application.knowledge_semantic_analysis import (
    KnowledgeQuestionAnswerStrategy,
    KnowledgeSemanticEntailmentVerifier,
    require_goal_candidate_binding,
)
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.analysis_candidates import CandidateClaimV1
from app.domain.agent_run.analysis_verification import SemanticVerificationDecisionV1
from app.domain.agent_run.claims import (
    ClaimRejectionV2,
    EvidenceReferenceV2,
    VerifiedClaimV2,
)
from app.domain.agent_run.goal_analysis_request import (
    GoalAnalysisRequestV1,
    GoalAnalysisRequestV2,
    GoalAnalysisRequestV3,
)
from app.domain.agent_run.goal_analysis_request import require_goal_analysis_request
from app.domain.agent_run.goal_revision_analysis_request import GoalAnalysisRequestV4
from app.domain.agent_run.goal_analysis_result import (
    GoalAnalysisBatchV1,
    GoalAnalysisBatchV2,
    GoalAnalysisResultV1,
    GoalAnalysisResultV2,
)


def split_goal_analysis_budget(
    ceiling: AnalysisBudget,
    goal_count: int,
) -> tuple[AnalysisBudget, ...]:
    """Reserve disjoint per-Goal slices; no Goal can reopen the request ceiling."""
    if goal_count < 1:
        raise ValueError("GOAL_ANALYSIS_GOAL_COUNT_INVALID")
    claims = _split_budget(ceiling.max_claims, goal_count, minimum=1)
    cells = _split_budget(ceiling.max_comparison_cells, goal_count, minimum=1)
    tokens = _split_budget(ceiling.max_output_tokens, goal_count, minimum=256)
    durations = _split_budget(ceiling.max_duration_ms, goal_count, minimum=1)
    return tuple(
        AnalysisBudget(
            max_claims=claims[index],
            max_comparison_cells=cells[index],
            max_output_tokens=tokens[index],
            max_duration_ms=durations[index],
        )
        for index in range(goal_count)
    )


def analyze_goal_documents(
    request: GoalAnalysisRequestV1
    | GoalAnalysisRequestV2
    | GoalAnalysisRequestV3
    | GoalAnalysisRequestV4,
    strategy: KnowledgeQuestionAnswerStrategy,
    verifier: KnowledgeSemanticEntailmentVerifier,
    *,
    monotonic_clock_ns: Callable[[], int] = time.monotonic_ns,
) -> GoalAnalysisBatchV1 | GoalAnalysisBatchV2:
    """Produce verified per-Goal Claims without Delivery or a second orchestrator."""
    request = require_goal_analysis_request(request)
    ready_entries = (
        request.ready_entries if type(request) is GoalAnalysisRequestV2 else request.entries
    )
    terminal = (
        tuple(_failed_execution_entry(request, goal) for goal in request.terminal_goals)
        if type(request) is GoalAnalysisRequestV2
        else ()
    )
    if isinstance(request, GoalAnalysisRequestV3):
        terminal = tuple(
            _terminal_requirement_entry(request, status)
            for status in request.status_batch.entries
            if status.outcome != "ready"
        )
    started = monotonic_clock_ns()
    try:
        budgets = split_goal_analysis_budget(request.budget, len(ready_entries))
    except ValueError:
        entries = tuple(_budget_failed_entry(request, entry) for entry in ready_entries)
        return _batch(
            request,
            tuple(sorted((*entries, *terminal), key=lambda item: item.ordinal)),
            elapsed_ms=_elapsed_ms(started, monotonic_clock_ns),
        )

    results = []
    for entry, budget in zip(ready_entries, budgets, strict=True):
        goal_started = monotonic_clock_ns()
        candidates = strategy.propose_goal(
            request,
            entry.goal.requirement_id,
            budget=budget,
        )
        require_goal_candidate_binding(
            candidates,
            request,
            entry.goal.requirement_id,
            budget=budget,
        )
        if candidates.outcome in {"unsupported", "budget_exceeded"}:
            failed = candidates.outcome == "budget_exceeded" or any(
                reason in SEMANTIC_VERIFICATION_INCOMPLETE_REASONS
                for reason in candidates.reason_codes
            )
            results.append(
                _terminal_entry(
                    request,
                    entry,
                    budget,
                    candidates.candidate_set_hash,
                    outcome="failed" if failed else "refused",
                    reason_codes=candidates.reason_codes,
                    elapsed_ms=_elapsed_ms(goal_started, monotonic_clock_ns),
                )
            )
            continue

        semantic_claims = tuple(
            claim
            for claim in candidates.claims
            if claim.verification_mode in {"semantic_entailment", "premise_bound_interpretation"}
        )
        elapsed = _elapsed_ms(goal_started, monotonic_clock_ns)
        if semantic_claims and elapsed >= budget.max_duration_ms:
            decisions = tuple(_budget_decision() for _ in semantic_claims)
        else:
            decisions = verifier.verify_goal_many(
                candidates,
                request,
                entry.goal.requirement_id,
                budget=budget,
                timeout_ms=max(1, budget.max_duration_ms - elapsed),
            )
        by_claim = dict(zip((claim.claim_id for claim in semantic_claims), decisions, strict=True))
        verified: list[VerifiedClaimV2] = []
        rejected: list[ClaimRejectionV2] = []
        for claim in candidates.claims:
            if claim.verification_mode == "exact_excerpt":
                result = verify_goal_exact_excerpt_claim(
                    request,
                    entry.goal.requirement_id,
                    claim,
                )
            elif claim.claim_id in by_claim:
                result = _semantic_result(
                    request,
                    entry.goal.requirement_id,
                    claim,
                    by_claim[claim.claim_id],
                )
            else:
                result = _rejection(claim, "ANALYSIS_VERIFICATION_MODE_UNSUPPORTED")
            (verified if isinstance(result, VerifiedClaimV2) else rejected).append(result)

        reasons = tuple(dict.fromkeys(item.reason_code for item in rejected))
        if verified:
            results.append(
                _result_entry(
                    request,
                    entry,
                    budget,
                    candidates.candidate_set_hash,
                    verified_claims=tuple(verified),
                    rejected_claims=tuple(rejected),
                    outcome="verified",
                    limitation_codes=("ANALYSIS_CANDIDATE_CLAIMS_REJECTED",) if rejected else (),
                    reason_codes=("GOAL_ANALYSIS_VERIFIED", *reasons),
                    elapsed_ms=_elapsed_ms(goal_started, monotonic_clock_ns),
                )
            )
        else:
            failed = bool(reasons) and all(
                reason in SEMANTIC_VERIFICATION_INCOMPLETE_REASONS for reason in reasons
            )
            results.append(
                _result_entry(
                    request,
                    entry,
                    budget,
                    candidates.candidate_set_hash,
                    verified_claims=(),
                    rejected_claims=tuple(rejected),
                    outcome="failed" if failed else "refused",
                    reason_codes=(
                        ("GOAL_ANALYSIS_FAILED",) if failed else ("GOAL_ANALYSIS_REFUSED",)
                    )
                    + reasons,
                    elapsed_ms=_elapsed_ms(goal_started, monotonic_clock_ns),
                )
            )
    return _batch(
        request,
        tuple(sorted((*results, *terminal), key=lambda item: item.ordinal)),
        elapsed_ms=_elapsed_ms(started, monotonic_clock_ns),
    )


def _split_budget(total: int, count: int, *, minimum: int) -> tuple[int, ...]:
    if total < count * minimum:
        raise ValueError("GOAL_ANALYSIS_REQUEST_BUDGET_INSUFFICIENT")
    base, remainder = divmod(total, count)
    return tuple(base + (index < remainder) for index in range(count))


def _semantic_result(
    request: GoalAnalysisRequestV1
    | GoalAnalysisRequestV2
    | GoalAnalysisRequestV3
    | GoalAnalysisRequestV4,
    requirement_id: str,
    claim: CandidateClaimV1,
    decision: SemanticVerificationDecisionV1,
) -> VerifiedClaimV2 | ClaimRejectionV2:
    if decision.outcome != "supported":
        return _rejection(claim, decision.reason_code)
    allowed = {
        item.evidence_id: item
        for item in request.evidence_view.items
        if item.requirement_id == requirement_id
    }
    if set(decision.evidence_ids) != set(claim.evidence_ids) or not set(
        decision.evidence_ids
    ) <= set(allowed):
        return _rejection(claim, "ANALYSIS_SEMANTIC_VERIFIER_SCOPE_MISMATCH")
    return VerifiedClaimV2(
        claim_id=claim.claim_id,
        statement_kind=claim.statement_kind,
        text=claim.text,
        dimension_id=claim.dimension_id,
        scope=claim.scope,
        evidence_refs=tuple(
            EvidenceReferenceV2(
                evidence_id=evidence_id,
                evidence_hash=allowed[evidence_id].evidence_hash,
                requirement_id=requirement_id,
            )
            for evidence_id in decision.evidence_ids
        ),
        calculation_ref=claim.calculation_ref,
        comparison_matrix_ref=claim.comparison_matrix_ref,
        premise_claim_ids=claim.premise_claim_ids,
        verification_reason_code=decision.reason_code,
    )


def _rejection(claim: CandidateClaimV1, reason: str) -> ClaimRejectionV2:
    return ClaimRejectionV2(
        claim_id=claim.claim_id,
        statement_kind=claim.statement_kind,
        text=claim.text,
        reason_code=reason,
        evidence_ids=claim.evidence_ids,
    )


def _result_entry(request, entry, budget, candidate_hash, **values) -> GoalAnalysisResultV1:
    status = request.status_batch.entries[entry.goal.ordinal - 1]
    return GoalAnalysisResultV1(
        ordinal=entry.goal.ordinal,
        goal_id=entry.goal.goal_id,
        requirement_id=entry.goal.requirement_id,
        standalone_query=entry.goal.standalone_query,
        output_intent=entry.goal.output_intent,
        subject_ids=tuple(item.subject_id for item in entry.goal.subjects),
        depends_on_goal_ids=entry.goal.depends_on_goal_ids,
        allocated_budget=budget,
        candidate_set_hash=candidate_hash,
        evidence_ids=status.evidence_ids,
        citation_ids=status.citation_ids,
        **values,
    )


def _terminal_entry(
    request,
    entry,
    budget,
    candidate_hash,
    *,
    outcome,
    reason_codes,
    elapsed_ms,
) -> GoalAnalysisResultV1:
    return _result_entry(
        request,
        entry,
        budget,
        candidate_hash,
        outcome=outcome,
        reason_codes=reason_codes,
        elapsed_ms=elapsed_ms,
    )


def _budget_failed_entry(request, entry) -> GoalAnalysisResultV1:
    status = request.status_batch.entries[entry.goal.ordinal - 1]
    return GoalAnalysisResultV1(
        ordinal=entry.goal.ordinal,
        goal_id=entry.goal.goal_id,
        requirement_id=entry.goal.requirement_id,
        standalone_query=entry.goal.standalone_query,
        output_intent=entry.goal.output_intent,
        subject_ids=tuple(item.subject_id for item in entry.goal.subjects),
        depends_on_goal_ids=entry.goal.depends_on_goal_ids,
        outcome="failed",
        evidence_ids=status.evidence_ids,
        citation_ids=status.citation_ids,
        reason_codes=("GOAL_ANALYSIS_REQUEST_BUDGET_INSUFFICIENT",),
        elapsed_ms=0,
    )


def _failed_execution_entry(request: GoalAnalysisRequestV2, goal) -> GoalAnalysisResultV1:
    status = request.status_batch.entries[goal.ordinal - 1]
    return GoalAnalysisResultV1(
        ordinal=goal.ordinal,
        goal_id=goal.goal_id,
        requirement_id=goal.requirement_id,
        standalone_query=goal.standalone_query,
        output_intent=goal.output_intent,
        subject_ids=tuple(item.subject_id for item in goal.subjects),
        depends_on_goal_ids=(),
        outcome="failed",
        reason_codes=(status.reason_code,),
        elapsed_ms=0,
    )


def _terminal_requirement_entry(request: GoalAnalysisRequestV3, status) -> GoalAnalysisResultV2:
    goal = next((goal for goal in request.route_plan.goals if goal.goal_id == status.goal_id), None)
    return GoalAnalysisResultV2(
        ordinal=status.ordinal,
        goal_id=status.goal_id,
        requirement_id=status.requirement_id,
        standalone_query=goal.standalone_query if goal is not None else "未支持的请求目标",
        output_intent=goal.output_intent if goal is not None else "answer",
        subject_ids=tuple(item.subject_id for item in goal.subjects) if goal is not None else (),
        depends_on_goal_ids=goal.depends_on_goal_ids if goal is not None else (),
        outcome=status.outcome,
        reason_codes=(status.reason_code,),
        elapsed_ms=0,
    )


def _budget_decision() -> SemanticVerificationDecisionV1:
    return SemanticVerificationDecisionV1(
        outcome="unsupported",
        evidence_ids=(),
        reason_code="KNOWLEDGE_SEMANTIC_DURATION_BUDGET_EXCEEDED",
        verifier_id="knowledge-semantic-entailment",
        verifier_version="v1",
    )


def _batch(request, entries, *, elapsed_ms) -> GoalAnalysisBatchV1:
    outcomes = {entry.outcome for entry in entries}
    outcome = (
        "refused"
        if "refused" in outcomes
        else "failed"
        if "verified" not in outcomes
        else "partial"
        if outcomes != {"verified"}
        else "verified"
    )
    batch_type = (
        GoalAnalysisBatchV2 if isinstance(request, GoalAnalysisRequestV3) else GoalAnalysisBatchV1
    )
    if batch_type is GoalAnalysisBatchV2:
        entries = tuple(
            GoalAnalysisResultV2.model_validate(item.model_dump(mode="json")) for item in entries
        )
    return batch_type.build(
        request_id=request.request_id,
        trace_id=request.trace_id,
        actor_id=request.actor_id,
        release_id=request.release_id,
        route_hash=request.route_hash,
        grant_hash=request.grant_hash,
        analysis_request_hash=request.content_hash,
        handoff_at=request.handoff_at,
        budget_ceiling=request.budget,
        outcome=outcome,
        entries=entries,
        elapsed_ms=elapsed_ms,
    )


def _elapsed_ms(started: int, clock: Callable[[], int]) -> int:
    return max(0, (clock() - started) // 1_000_000)
