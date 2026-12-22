"""Request-scoped knowledge Analysis for the new Goal path."""

import time
import re
from decimal import Decimal
from app.domain.observability.sink import observe_result
from app.domain.observability.operation_result_projection import goal_analysis
from app.domain.evidence.freshness import (
    DOCUMENT_CONTENT_DATE_UNREVIEWED,
    is_undated_document_content,
)
from collections.abc import Callable

from app.application.analysis.claim_verifier_v2 import SEMANTIC_VERIFICATION_INCOMPLETE_REASONS
from app.application.analysis.goal_analysis_handoff import verify_goal_exact_excerpt_claim
from app.application.analysis.document_lookup import (
    document_lookup,
    lookup_row_matches,
    metric_observations,
)
from app.application.analysis.knowledge_semantic_analysis import (
    KnowledgeQuestionAnswerStrategy,
    KnowledgeSemanticEntailmentVerifier,
    goal_analysis_call_scope,
    require_goal_candidate_binding,
)
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.knowledge_coverage_feedback import KnowledgeCoverageFeedbackV1
from app.domain.agent_run.knowledge_evidence_gap import RetainedEvidenceAssessmentV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.intent_taxonomy import bound_point_difference, document_field_lookup
from app.domain.agent_run.analysis_candidates import CandidateClaimV1
from app.domain.agent_run.analysis_verification import SemanticVerificationDecisionV1
from app.domain.agent_run.claims import (
    CalculationLineageV2,
    ClaimScopeV2,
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
from app.domain.agent_run.goal_selection_analysis import GoalAnalysisRequestV6, GoalAnalysisBatchV4
from app.domain.agent_run.goal_analysis_result import (
    GoalAnalysisBatchV1,
    GoalAnalysisBatchV2,
    GoalAnalysisResultV1,
    GoalAnalysisResultV2,
    GoalAnalysisResultV3,
    GoalAnalysisBatchV3,
    SubjectFactResultV1,
    fact_analysis_outcome,
    ANSWER_INCOMPLETE_REASONS,
    has_limited_answer,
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


@observe_result("chat.goal_analysis", goal_analysis)
def analyze_goal_documents(
    request: GoalAnalysisRequestV1
    | GoalAnalysisRequestV2
    | GoalAnalysisRequestV3
    | GoalAnalysisRequestV4
    | GoalAnalysisRequestV6,
    strategy: KnowledgeQuestionAnswerStrategy,
    verifier: KnowledgeSemanticEntailmentVerifier,
    *,
    monotonic_clock_ns: Callable[[], int] = time.monotonic_ns,
    subject_clarification_v1: bool = False,
    fact_partial_delivery_v1: bool = False,
    record_range_lookup_v1: bool = False,
    quality_v1: bool = False,
    document_synthesis_v1: bool = False,
    check_active: Callable[[], None] | None = None,
    section_consumer: Callable[[GoalAnalysisResultV1], None] | None = None,
    coverage_consumer: Callable[[KnowledgeCoverageFeedbackV1], None] | None = None,
    evidence_gap_consumer: Callable[
        [KnowledgeCoverageFeedbackV1, RetainedEvidenceAssessmentV1], None
    ]
    | None = None,
) -> GoalAnalysisBatchV1 | GoalAnalysisBatchV2 | GoalAnalysisBatchV4:
    """Produce verified per-Goal Claims without Delivery or a second orchestrator."""
    request = require_goal_analysis_request(request)
    ready_entries = (
        request.ready_entries if type(request) is GoalAnalysisRequestV2 else request.entries
    )
    if document_synthesis_v1 and not quality_v1:
        raise ValueError("GOAL_DOCUMENT_SYNTHESIS_REQUIRES_QUALITY")
    if (
        document_synthesis_v1
        and fact_partial_delivery_v1
        and any(e.goal.output_intent in {"summary", "comparison"} for e in ready_entries)
    ):
        raise ValueError("GOAL_DOCUMENT_SYNTHESIS_REQUIRES_JOINT_ANALYSIS")
    if fact_partial_delivery_v1 and (
        not subject_clarification_v1
        or any(e.outcome != "ready" for e in request.status_batch.entries)
    ):
        raise ValueError("GOAL_FACT_PARTIAL_ADMISSION_NOT_READY")
    terminal = (
        tuple(_failed_execution_entry(request, goal) for goal in request.terminal_goals)
        if type(request) is GoalAnalysisRequestV2
        else ()
    )
    if isinstance(request, (GoalAnalysisRequestV3, GoalAnalysisRequestV6)):
        terminal = tuple(
            _terminal_requirement_entry(request, status)
            for status in request.status_batch.entries
            if status.outcome != "ready"
        )
    started = monotonic_clock_ns()
    try:
        if type(request) is GoalAnalysisRequestV6:
            original_goals = sorted(request.route_plan.goals, key=lambda goal: goal.ordinal)
            allocations = split_goal_analysis_budget(request.budget, len(original_goals))
            by_goal = {
                goal.goal_id: budget
                for goal, budget in zip(original_goals, allocations, strict=True)
            }
            budgets = tuple(by_goal[entry.goal.goal_id] for entry in ready_entries)
        else:
            budgets = split_goal_analysis_budget(request.budget, len(ready_entries))
    except ValueError:
        entries = tuple(_budget_failed_entry(request, entry) for entry in ready_entries)
        return _batch(
            request,
            tuple(sorted((*entries, *terminal), key=lambda item: item.ordinal)),
            elapsed_ms=_elapsed_ms(started, monotonic_clock_ns),
            fact_partial_delivery_v1=fact_partial_delivery_v1,
        )

    results = []
    for entry, budget in zip(ready_entries, budgets, strict=True):
        metric = bound_point_difference(entry.goal)
        paired_fields = (
            entry.goal.goal_type == "knowledge.question_answer"
            and entry.goal.output_intent == "answer"
            and entry.goal.document_answer_purpose == "document_content"
            and document_field_lookup(entry.goal.standalone_query)
        )
        if quality_v1:
            (check_active or _check_worker_active)()
            if _elapsed_ms(started, monotonic_clock_ns) >= request.budget.max_duration_ms:
                results.append(_budget_failed_entry(request, entry))
                continue
        if entry.goal.goal_type == "business.order.lookup":
            results.append(
                _analyze_record_rows(request, entry, budget)
                if record_range_lookup_v1
                else _terminal_entry(
                    request,
                    entry,
                    None,
                    None,
                    outcome="refused",
                    reason_codes=("RECORD_RANGE_LOOKUP_DISABLED",),
                    elapsed_ms=0,
                )
            )
        elif (
            (entry.goal.output_intent == "comparison" or metric or paired_fields)
            and not document_synthesis_v1
            or paired_fields
            and not fact_partial_delivery_v1
        ):
            results.append(
                _terminal_entry(
                    request,
                    entry,
                    None,
                    None,
                    outcome="failed",
                    reason_codes=("KNOWLEDGE_DOCUMENT_SYNTHESIS_DISABLED",),
                    elapsed_ms=0,
                )
            )
        elif metric:
            results.append(_analyze_point_difference(request, entry, budget, metric))
        elif paired_fields and not _has_distinct_field_sources(request, entry.goal):
            results.append(
                _terminal_entry(
                    request,
                    entry,
                    None,
                    None,
                    outcome="refused",
                    reason_codes=("KNOWLEDGE_EVIDENCE_DOES_NOT_ANSWER_QUERY",),
                    elapsed_ms=0,
                )
            )
        elif (
            fact_partial_delivery_v1
            and entry.goal.subjects
            and not (
                document_synthesis_v1 and entry.goal.output_intent in {"summary", "comparison"}
            )
        ):
            results.append(
                _analyze_subjects(
                    request,
                    entry,
                    budget,
                    strategy,
                    verifier,
                    paired_fields=paired_fields,
                    monotonic_clock_ns=monotonic_clock_ns,
                    quality_v1=quality_v1,
                    check_active=check_active,
                    coverage_consumer=coverage_consumer,
                    evidence_gap_consumer=evidence_gap_consumer,
                )
            )
        else:
            results.append(
                _analyze_goal_entry(
                    request,
                    entry,
                    budget,
                    strategy,
                    verifier,
                    subject_clarification_v1=subject_clarification_v1,
                    document_synthesis=(
                        document_synthesis_v1
                        and entry.goal.output_intent in {"summary", "comparison"}
                    ),
                    monotonic_clock_ns=monotonic_clock_ns,
                    quality_v1=quality_v1,
                    check_active=check_active,
                    coverage_consumer=coverage_consumer,
                    evidence_gap_consumer=evidence_gap_consumer,
                )
            )
        if section_consumer is not None:
            section_consumer(results[-1])
    return _batch(
        request,
        tuple(sorted((*results, *terminal), key=lambda item: item.ordinal)),
        elapsed_ms=_elapsed_ms(started, monotonic_clock_ns),
        fact_partial_delivery_v1=fact_partial_delivery_v1,
    )


def _metric_operand(items, subject, metric):
    """Accept a single explicit observation, never a chart axis, range or forecast."""
    values = {}
    for item in items:
        if (
            item.subject_refs != (subject.subject_id,)
            or item.content.file_name != subject.display_label
        ):
            continue
        for observation in metric_observations(item.content.text, metric):
            value = re.search(r"([+-]?\d+(?:\.\d+)?)\s*[%％]$", observation)[1]
            values.setdefault(Decimal(value), item)
    return next(iter(values.items())) if len(values) == 1 else None


def _analyze_point_difference(request, entry, budget, metric):
    goal = entry.goal
    items = tuple(i for i in request.evidence_view.items if i.goal_id == goal.goal_id)
    inputs = tuple(_metric_operand(items, subject, metric) for subject in goal.subjects)
    digest = canonical_sha256(
        {"goal": canonical_sha256(goal), "evidence": [i.evidence_hash for i in items]}
    )
    if not all(inputs) or inputs[0][1].content.file_id == inputs[1][1].content.file_id:
        return _terminal_entry(
            request,
            entry,
            budget,
            digest,
            outcome="refused",
            reason_codes=("KNOWLEDGE_EVIDENCE_DOES_NOT_ANSWER_QUERY",),
            elapsed_ms=0,
        )
    (first, left), (second, right) = inputs
    delta = second - first
    direction = "高" if delta > 0 else "低"
    difference = (
        f"后者的{metric}比前者{direction} {abs(delta):f} 个百分点"
        if delta
        else f"两份文档的{metric}相同，差值为 0 个百分点"
    )
    text = f"{difference}。前一份文档为 {first:f}%，后一份文档为 {second:f}%。"
    if budget.max_comparison_cells < 2 or len(text.encode("utf-8")) > budget.max_output_tokens:
        return _budget_failed_entry(request, entry)
    calculation = CalculationLineageV2(
        calculation_id="point-difference:" + digest[:24],
        formula_id="second_minus_first_percentage_points",
        input_evidence_ids=(left.evidence_id, right.evidence_id),
        result=format(delta, "f"),
        unit="百分点",
    )
    claim = VerifiedClaimV2(
        claim_id="calculated-claim:" + digest[:24],
        statement_kind="calculation",
        text=text,
        calculation_ref=calculation.calculation_id,
        scope=ClaimScopeV2(subject_refs=tuple(s.subject_id for s in goal.subjects)),
        evidence_refs=tuple(
            EvidenceReferenceV2(
                evidence_id=i.evidence_id,
                evidence_hash=i.evidence_hash,
                requirement_id=goal.requirement_id,
            )
            for i in (left, right)
        ),
        verification_reason_code="ANALYSIS_PERCENTAGE_POINT_DIFFERENCE_VERIFIED",
    )
    limited = any(is_undated_document_content(i.freshness, i.temporal_scope) for i in items)
    return _result_entry(
        request,
        entry,
        budget,
        digest,
        outcome="verified",
        verified_claims=(claim,),
        calculations=(calculation,),
        limitation_codes=(DOCUMENT_CONTENT_DATE_UNREVIEWED,) if limited else (),
        reason_codes=("GOAL_ANALYSIS_VERIFIED",),
        elapsed_ms=0,
    )


def _analyze_record_rows(request, entry, budget):
    """Verify exact cell projections from admitted rows, without another model."""
    from datetime import date
    from app.domain.generation.evidence_table import project_evidence_table
    from app.domain.retrieval.record_query import filter_record_rows, RecordQueryUnavailable

    items = tuple(i for i in request.evidence_view.items if i.goal_id == entry.goal.goal_id)
    period = (
        tuple(date.fromisoformat(v) for v in entry.directive.time_scope.split("/"))
        if entry.directive.time_scope
        else (None, None)
    )
    candidate_hash = canonical_sha256(
        {
            "directive": entry.directive.model_dump(mode="json"),
            "evidence": tuple(i.evidence_hash for i in items),
        }
    )
    try:
        selected = filter_record_rows(
            entry.goal.standalone_query, items, start=period[0], end=period[1]
        )
        if selected != items:
            raise RecordQueryUnavailable("RECORD_FILTER_BINDING_CHANGED")
        table = project_evidence_table(
            entry.goal.standalone_query,
            items,
            require_query_match=False,
            require_all_fields=True,
        )
        if table is None:
            raise RecordQueryUnavailable("RECORD_REQUESTED_FIELDS_UNAVAILABLE")
        texts = tuple(
            "；".join(
                f"{header}：{value or '未提供'}"
                for header, value in zip(table.headers, row.cells, strict=True)
            )
            for row in table.rows
        )
        if (
            len(texts) > budget.max_claims
            or sum(len(t.encode("utf-8")) for t in texts) > budget.max_output_tokens
        ):
            raise RecordQueryUnavailable("RECORD_RESULT_BUDGET_EXCEEDED")
    except RecordQueryUnavailable as exc:
        return _terminal_entry(
            request,
            entry,
            budget,
            candidate_hash,
            outcome="refused",
            reason_codes=(exc.code,),
            elapsed_ms=0,
        )
    by_id = {i.evidence_id: i for i in items}
    claims = tuple(
        VerifiedClaimV2(
            claim_id="record-claim:"
            + canonical_sha256(
                {
                    "goal": entry.goal.goal_id,
                    "row": row.evidence_id,
                }
            )[:24],
            statement_kind="fact",
            text=text,
            scope=ClaimScopeV2(
                subject_refs=tuple(s.subject_id for s in entry.goal.subjects),
                entity_refs=entry.goal.entity_refs,
                period_start=period[0],
                period_end=period[1],
            ),
            evidence_refs=(
                EvidenceReferenceV2(
                    evidence_id=row.evidence_id,
                    evidence_hash=by_id[row.evidence_id].evidence_hash,
                    requirement_id=entry.goal.requirement_id,
                ),
            ),
            verification_reason_code="ANALYSIS_RECORD_ROW_VERIFIED",
        )
        for row, text in zip(table.rows, texts, strict=True)
    )
    return _result_entry(
        request,
        entry,
        budget,
        candidate_hash,
        outcome="verified",
        verified_claims=claims,
        limitation_codes=("RECORD_RETRIEVAL_COVERAGE_LIMITED", "RECORD_SOURCE_UPDATE_TIME_UNKNOWN"),
        reason_codes=("ANALYSIS_RECORD_ROW_VERIFIED",),
        elapsed_ms=0,
    )


def _check_worker_active():
    import anyio

    try:
        anyio.from_thread.check_cancelled()
    except RuntimeError:
        # Synchronous/offline callers have no AnyIO host cancellation scope.
        pass


def _analyze_goal_entry(
    request, entry, budget, strategy, verifier, *, quality_v1=False, check_active=None, **kwargs
):
    if not quality_v1:
        return _analyze_goal_entry_impl(request, entry, budget, strategy, verifier, **kwargs)
    with goal_analysis_call_scope(
        budget,
        clock=kwargs.get("monotonic_clock_ns", time.monotonic_ns),
        check_active=check_active or _check_worker_active,
    ):
        return _analyze_goal_entry_impl(
            request, entry, budget, strategy, verifier, quality_v1=True, **kwargs
        )


def _verify_lookup(request, entry, budget, facts, started, clock):
    """Verify literal spans or exact projections of admitted canonical row cells."""
    claims = []
    cells = 0
    for item, value in facts:
        scope = ClaimScopeV2(
            subject_refs=item.subject_refs,
            entity_refs=item.entity_refs,
            period_start=item.temporal_scope.period_start,
            period_end=item.temporal_scope.period_end,
            data_as_of=item.freshness.data_as_of,
        )
        text = value if isinstance(value, str) else value.text
        claim_id = "lookup:" + canonical_sha256((item.evidence_hash, text))[:24]
        if isinstance(value, str):
            claim = verify_goal_exact_excerpt_claim(
                request,
                entry.goal.requirement_id,
                CandidateClaimV1(
                    claim_id=claim_id,
                    statement_kind="fact",
                    text=text,
                    scope=scope,
                    verification_mode="exact_excerpt",
                    evidence_ids=(item.evidence_id,),
                ),
            )
        else:
            cells += len(value.cells)
            if not lookup_row_matches(item, value):
                break
            claim = VerifiedClaimV2(
                claim_id=claim_id,
                statement_kind="fact",
                text=text,
                scope=scope,
                evidence_refs=(
                    EvidenceReferenceV2(
                        evidence_id=item.evidence_id,
                        evidence_hash=item.evidence_hash,
                        requirement_id=item.requirement_id,
                    ),
                ),
                verification_reason_code="ANALYSIS_RECORD_ROW_VERIFIED",
            )
        if isinstance(claim, ClaimRejectionV2):
            break
        claims.append(claim)
    elapsed = _elapsed_ms(started, clock)
    if (
        len(claims) > budget.max_claims
        or cells > budget.max_comparison_cells
        or sum(len(c.text.encode("utf-8")) for c in claims) > budget.max_output_tokens
        or elapsed >= budget.max_duration_ms
    ):
        return _budget_failed_entry(request, entry)
    if len(claims) != len(facts):
        return _terminal_entry(
            request,
            entry,
            budget,
            None,
            outcome="refused",
            reason_codes=("ANALYSIS_EXCERPT_OR_SCOPE_NOT_BACKED",),
            elapsed_ms=elapsed,
        )
    limited = any(is_undated_document_content(i.freshness, i.temporal_scope) for i, _ in facts)
    return _result_entry(
        request,
        entry,
        budget,
        canonical_sha256([c.claim_id for c in claims]),
        outcome="verified",
        verified_claims=tuple(claims),
        limitation_codes=(DOCUMENT_CONTENT_DATE_UNREVIEWED,) if limited else (),
        reason_codes=("GOAL_ANALYSIS_VERIFIED",),
        elapsed_ms=elapsed,
    )


def _analyze_goal_entry_impl(
    request,
    entry,
    budget,
    strategy,
    verifier,
    *,
    subject_clarification_v1=True,
    subject_id=None,
    paired_prior: tuple[VerifiedClaimV2, ...] | None = None,
    quality_v1=False,
    document_synthesis=False,
    coverage_consumer=None,
    evidence_gap_consumer=None,
    monotonic_clock_ns=time.monotonic_ns,
):
    results = []
    goal_started = monotonic_clock_ns()
    if subject_id is not None and (facts := document_lookup(request)):
        facts = tuple(pair for pair in facts if pair[0].subject_refs == (subject_id,))
        return _verify_lookup(request, entry, budget, facts, goal_started, monotonic_clock_ns)
    candidates = strategy.propose_goal(
        request,
        entry.goal.requirement_id,
        budget=budget,
        **({"subject_id": subject_id} if subject_id is not None else {}),
        **({"document_synthesis": True} if document_synthesis else {}),
    )
    require_goal_candidate_binding(
        candidates,
        request,
        entry.goal.requirement_id,
        budget=budget,
    )
    if candidates.outcome in {"unsupported", "budget_exceeded"}:
        failed = candidates.outcome == "budget_exceeded" or any(
            reason in SEMANTIC_VERIFICATION_INCOMPLETE_REASONS for reason in candidates.reason_codes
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
        return results[0]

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
            **({"document_synthesis": True} if document_synthesis else {}),
            **({"paired_subject_id": subject_id} if paired_prior is not None else {}),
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
    if (
        verified
        and subject_clarification_v1
        and not document_synthesis
        and entry.goal.subjects
        and {
            s.subject_id
            for s in entry.goal.subjects
            if subject_id is None or s.subject_id == subject_id
        }
        != {sid for claim in verified for sid in claim.scope.subject_refs}
    ):
        verified = []
        reasons = (*reasons, "KNOWLEDGE_SUBJECT_ANSWER_INCOMPLETE")
    coverage_limitations = ()
    if quality_v1 and verified and paired_prior is not None:
        # The first document contributes verified facts only. Use the second
        # document's existing coverage slot for the complete, source-bound pair.
        if paired_prior and not rejected:
            coverage_reason = verifier.assess_paired_coverage(
                request, entry, paired_prior, tuple(verified)
            )
            if coverage_reason:
                reasons = (coverage_reason,)
                verified = []
    elif quality_v1 and verified:
        missing_codes = []

        def report_coverage(feedback):
            missing_codes.extend(
                point.missing_code
                for point in entry.goal.overview_points
                if point in feedback.missing_dimension_ids
            )
            if coverage_consumer is not None:
                coverage_consumer(feedback)

        coverage_reason = verifier.assess_goal_coverage(
            request,
            entry,
            tuple(verified),
            subject_id=subject_id,
            **({"document_synthesis": True} if document_synthesis else {}),
            **(
                {"feedback_consumer": report_coverage}
                if entry.goal.overview_points or (coverage_consumer is not None and not rejected)
                else {}
            ),
            **(
                {"evidence_gap_consumer": evidence_gap_consumer}
                if evidence_gap_consumer is not None
                and (not rejected or entry.goal.overview_points)
                else {}
            ),
        )
        if coverage_reason:
            reasons = tuple(dict.fromkeys((*reasons, coverage_reason)))
            if (
                coverage_reason == "KNOWLEDGE_ANSWER_INCOMPLETE"
                and entry.directive.completeness_policy == "allow_limited"
            ):
                coverage_limitations = (coverage_reason, *missing_codes)
                reasons = (*reasons, *missing_codes)
            else:
                verified = []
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
                limitation_codes=(
                    coverage_limitations
                    + (("ANALYSIS_CANDIDATE_CLAIMS_REJECTED",) if rejected else ())
                    + (
                        (DOCUMENT_CONTENT_DATE_UNREVIEWED,)
                        if any(
                            item.goal_id == entry.goal.goal_id
                            and is_undated_document_content(item.freshness, item.temporal_scope)
                            for item in request.evidence_view.items
                        )
                        else ()
                    )
                ),
                reason_codes=("GOAL_ANALYSIS_VERIFIED", *reasons),
                elapsed_ms=_elapsed_ms(goal_started, monotonic_clock_ns),
            )
        )
    else:
        failed = bool(reasons) and all(
            reason in SEMANTIC_VERIFICATION_INCOMPLETE_REASONS
            or reason in ANSWER_INCOMPLETE_REASONS
            or reason
            in {"KNOWLEDGE_ANSWER_COVERAGE_INVALID", "KNOWLEDGE_ANSWER_COVERAGE_SCOPE_MISMATCH"}
            for reason in reasons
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
                reason_codes=(("GOAL_ANALYSIS_FAILED",) if failed else ("GOAL_ANALYSIS_REFUSED",))
                + reasons,
                elapsed_ms=_elapsed_ms(goal_started, monotonic_clock_ns),
            )
        )
    return results[0]


def _has_distinct_field_sources(request, goal) -> bool:
    """Each subject must map to exactly one separately admitted document."""
    if len(goal.subjects) != 2 or goal.depends_on_goal_ids:
        return False
    labels = {(subject.subject_id,): subject.display_label for subject in goal.subjects}
    files = {}
    for item in request.evidence_view.items:
        if item.goal_id != goal.goal_id:
            continue
        file_id = item.content.file_id
        if (
            not file_id
            or item.subject_refs not in labels
            or labels[item.subject_refs] != item.content.file_name
            or files.setdefault(item.subject_refs, file_id) != file_id
        ):
            return False
    return len(set(files.values())) == 2


def _analyze_subjects(
    request,
    entry,
    budget,
    strategy,
    verifier,
    *,
    monotonic_clock_ns,
    paired_fields=None,
    quality_v1=False,
    check_active=None,
    coverage_consumer=None,
    evidence_gap_consumer=None,
):
    """Reuse the same proposal/verification path with disjoint subject budgets."""
    started = monotonic_clock_ns()
    try:
        budgets = split_goal_analysis_budget(budget, len(entry.goal.subjects))
    except ValueError:
        return _budget_failed_entry(request, entry)
    parts, subjects = [], []
    scope_codes = {
        "fields": ("DOCUMENT_EXCERPT_FIELDS_VERIFIED",),
        "measurement": ("DOCUMENT_EXCERPT_FIELDS_VERIFIED", "DOCUMENT_MEASUREMENT_UNCONFIRMED"),
    }.get(paired_fields, ())
    for subject, subject_budget in zip(entry.goal.subjects, budgets, strict=True):
        part = _analyze_goal_entry(
            request,
            entry,
            subject_budget,
            strategy,
            verifier,
            subject_id=subject.subject_id,
            paired_prior=(parts[0].verified_claims if parts else ()) if paired_fields else None,
            monotonic_clock_ns=monotonic_clock_ns,
            quality_v1=quality_v1,
            check_active=check_active,
            coverage_consumer=coverage_consumer,
            evidence_gap_consumer=evidence_gap_consumer,
        )
        parts.append(part)
        # Only the explicit no-fact result is insufficiency. A rejected Claim,
        # malformed model output, scope mismatch or timeout is never relabelled.
        missing = part.reason_codes == ("KNOWLEDGE_EVIDENCE_DOES_NOT_ANSWER_QUERY",)
        if paired_fields and (missing or "KNOWLEDGE_ANSWER_INCOMPLETE" in part.limitation_codes):
            return _terminal_entry(
                request,
                entry,
                budget,
                canonical_sha256([p.candidate_set_hash for p in parts]),
                outcome="refused",
                reason_codes=("KNOWLEDGE_ANSWER_INCOMPLETE",),
                elapsed_ms=_elapsed_ms(started, monotonic_clock_ns),
            )
        if not missing and (part.outcome != "verified" or part.rejected_claims):
            return GoalAnalysisResultV3(
                **{
                    **part.model_dump(),
                    "allocated_budget": budget,
                    "outcome": "failed" if part.outcome == "failed" else "refused",
                    "reason_codes": tuple(
                        "GOAL_ANALYSIS_REFUSED" if code == "GOAL_ANALYSIS_VERIFIED" else code
                        for code in part.reason_codes
                    ),
                    "verified_claims": (),
                    "candidate_set_hash": canonical_sha256([p.candidate_set_hash for p in parts]),
                    "elapsed_ms": _elapsed_ms(started, monotonic_clock_ns),
                }
            )
        subjects.append(
            SubjectFactResultV1(
                subject_id=subject.subject_id,
                display_label=subject.display_label,
                outcome="insufficient" if missing else "verified",
                verified_claim_ids=tuple(c.claim_id for c in part.verified_claims),
                reason_codes=part.reason_codes + scope_codes,
            )
        )
    values = parts[0].model_dump()
    values.update(
        allocated_budget=budget,
        candidate_set_hash=canonical_sha256([p.candidate_set_hash for p in parts]),
        outcome=fact_analysis_outcome(subjects),
        subject_results=tuple(subjects),
        verified_claims=tuple(c for p in parts for c in p.verified_claims),
        limitation_codes=tuple(dict.fromkeys(c for p in parts for c in p.limitation_codes)),
        reason_codes=("GOAL_SUBJECT_FACTS_ASSESSED",),
        elapsed_ms=_elapsed_ms(started, monotonic_clock_ns),
    )
    return GoalAnalysisResultV3(**values)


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
    status = next(
        item for item in request.status_batch.entries if item.goal_id == entry.goal.goal_id
    )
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
    status = next(
        item for item in request.status_batch.entries if item.goal_id == entry.goal.goal_id
    )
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
    status = next(item for item in request.status_batch.entries if item.goal_id == goal.goal_id)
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


def _batch(request, entries, *, elapsed_ms, fact_partial_delivery_v1=False) -> GoalAnalysisBatchV1:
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
    if outcome == "verified" and has_limited_answer(entries):
        outcome = "partial"
    if fact_partial_delivery_v1:
        entries = tuple(
            GoalAnalysisResultV3.model_validate(item.model_dump(mode="json")) for item in entries
        )
        outcome = fact_analysis_outcome(entries)
    batch_type = (
        GoalAnalysisBatchV4
        if type(request) is GoalAnalysisRequestV6
        else GoalAnalysisBatchV3
        if fact_partial_delivery_v1
        else GoalAnalysisBatchV2
        if isinstance(request, GoalAnalysisRequestV3)
        else GoalAnalysisBatchV1
    )
    if batch_type in {GoalAnalysisBatchV2, GoalAnalysisBatchV4}:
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
        **(
            {"selection_context": request.selection_context}
            if batch_type is GoalAnalysisBatchV4
            else {}
        ),
    )


def _elapsed_ms(started: int, clock: Callable[[], int]) -> int:
    return max(0, (clock() - started) // 1_000_000)
