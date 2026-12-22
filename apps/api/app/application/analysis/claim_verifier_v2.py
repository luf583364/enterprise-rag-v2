"""Deterministic verification of Analysis candidates against governed Evidence."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import copy_context

from app.domain.network_policy.errors import EgressPolicyDenied

from app.domain.agent_run.analysis import AnalysisInputV1
from app.domain.agent_run.analysis_input_v2 import AnalysisInputV2
from app.domain.agent_run.analysis_candidates import (
    ATTACHMENT_SEMANTIC_ANSWER_UNAVAILABLE,
    AnalysisCandidateSetV1,
    AnalysisCandidateSetV2,
    CandidateCalculationV1,
    CandidateClaimV1,
    CandidateComparisonCellV1,
)
from app.domain.agent_run.analysis_strategy_ports import (
    AnalysisScopedSemanticVerifierPort,
    BatchSemanticEntailmentVerifierPort,
    IncrementalBatchSemanticEntailmentVerifierPort,
    GoalQueryScopedSemanticVerifierPort,
    CalculationVerifierPort,
    SemanticEntailmentVerifierPort,
    RequestCoverageVerifierPort,
)
from app.domain.agent_run.attachment_request_coverage import (
    AttachmentRequestCoverageV1,
    ATTACHMENT_REQUEST_COVERAGE_VERSION,
    citation_scope_is_informational,
)
from app.domain.agent_run.attachment_analysis_draft import (
    ATTACHMENT_SELECTED_RANGE_ONLY,
    ATTACHMENT_CITATION_SCOPE_INFO,
)
from app.domain.agent_run.attachment_document_proposal import AttachmentRecordCandidateV1
from app.domain.agent_run.knowledge_goal_query_binding import KnowledgeGoalQueryBindingV1
from app.domain.agent_run.analysis_verification import (
    AnalysisVerificationResultV2,
    AnalysisVerificationResultV3,
    SemanticVerificationDecisionV1,
)
from app.domain.agent_run.analysis_verification_v3 import verify_analysis_facts_v3
from app.domain.agent_run.claims import (
    CalculationLineageV2,
    ClaimRejectionV2,
    ComparisonCellV2,
    ComparisonMatrixV2,
    EvidenceReferenceV2,
    VerifiedClaimV2,
)
from app.domain.agent_run.verified_section import VerifiedAnalysisSectionV1, VerifiedSectionConsumer
from app.domain.agent_run.evidence import GovernedEvidenceBundle, GovernedEvidenceItem
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.agent_run.execution_result import Freshness, TemporalScope
from app.domain.evidence.candidates import (
    AttachmentChunkSupportContentV1,
    AttachmentRetrievedChunkSupportContentV1,
    BusinessRecordContent,
    DocumentSupportContent,
    MetricObservationContent,
    PublicWebSupportContentV1,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.knowledge_inventory import INVENTORY_MISSING_PREFIX


# Operational failures are not evidence judgments. Keep their exact causes in
# verification diagnostics and a stable, material limitation in the Snapshot.
SEMANTIC_VERIFICATION_INCOMPLETE_REASONS = frozenset(
    {
        "ANALYSIS_SEMANTIC_VERIFIER_UNAVAILABLE",
        "ANALYSIS_SEMANTIC_VERIFIER_EMPTY_SUPPORT",
        "ATTACHMENT_SEMANTIC_VERIFIER_TIMEOUT",
        "ATTACHMENT_SEMANTIC_VERIFIER_PROVIDER_UNAVAILABLE",
        "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_EMPTY",
        "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INCOMPLETE",
        "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID",
        "ATTACHMENT_SEMANTIC_VERIFIER_INPUT_BUDGET_EXCEEDED",
        "ATTACHMENT_SEMANTIC_VERIFIER_OUTPUT_BUDGET_EXCEEDED",
        "ATTACHMENT_SEMANTIC_VERIFICATION_BUDGET_EXCEEDED",
        "KNOWLEDGE_SEMANTIC_INPUT_BUDGET_EXCEEDED",
        "KNOWLEDGE_SEMANTIC_PROVIDER_UNAVAILABLE",
        "KNOWLEDGE_SEMANTIC_SOURCE_EGRESS_DENIED",
        "KNOWLEDGE_SEMANTIC_RESPONSE_EMPTY",
        "KNOWLEDGE_SEMANTIC_RESPONSE_INVALID",
        "KNOWLEDGE_SEMANTIC_OUTPUT_BUDGET_EXCEEDED",
        "KNOWLEDGE_SEMANTIC_DURATION_BUDGET_EXCEEDED",
        "KNOWLEDGE_SEMANTIC_QUERY_CONTEXT_UNBOUND",
    }
)


class ClaimVerifierV2:
    def __init__(
        self,
        *,
        semantic_verifier: SemanticEntailmentVerifierPort | None = None,
        calculation_verifier: CalculationVerifierPort | None = None,
        monotonic_clock_ns: Callable[[], int] = time.monotonic_ns,
        max_semantic_concurrency: int = 1,
    ) -> None:
        if not 1 <= max_semantic_concurrency <= 4:
            raise ValueError("semantic verification concurrency must be between 1 and 4")
        self._semantic_verifier = semantic_verifier
        self._calculation_verifier = calculation_verifier
        self._clock = monotonic_clock_ns
        self._max_semantic_concurrency = max_semantic_concurrency

    def for_goal_query(self, binding: KnowledgeGoalQueryBindingV1) -> "ClaimVerifierV2":
        if not isinstance(self._semantic_verifier, GoalQueryScopedSemanticVerifierPort):
            raise TypeError("semantic verifier cannot bind an approved Goal question")
        semantic = self._semantic_verifier.for_goal_query(binding)
        if not isinstance(semantic, SemanticEntailmentVerifierPort):
            raise TypeError("Goal-bound verifier does not implement the semantic port")
        return ClaimVerifierV2(
            semantic_verifier=semantic,
            calculation_verifier=self._calculation_verifier,
            monotonic_clock_ns=self._clock,
            max_semantic_concurrency=self._max_semantic_concurrency,
        )

    def verify(
        self,
        analysis_input: AnalysisInputV1,
        candidates: AnalysisCandidateSetV1,
        *,
        deadline_ns: int | None = None,
        section_consumer: VerifiedSectionConsumer | None = None,
        require_request_coverage: bool = False,
        attachment_records: tuple[AttachmentRecordCandidateV1, ...] = (),
    ) -> AnalysisVerificationResultV2:
        _validate_candidate_binding(analysis_input, candidates)
        if candidates.outcome == "budget_exceeded":
            return _terminal_result(
                analysis_input,
                candidates,
                outcome="budget_exceeded",
                reason_codes=candidates.reason_codes,
            )
        if candidates.outcome == "unsupported":
            return _terminal_result(
                analysis_input,
                candidates,
                outcome="refused",
                reason_codes=candidates.reason_codes,
            )

        semantic_verifier = self._semantic_verifier
        if isinstance(semantic_verifier, AnalysisScopedSemanticVerifierPort):
            try:
                semantic_verifier = semantic_verifier.for_analysis(analysis_input)
                if not isinstance(semantic_verifier, SemanticEntailmentVerifierPort):
                    raise TypeError("analysis-bound verifier does not implement the port")
            except EgressPolicyDenied:
                raise
            except Exception:
                return _terminal_result(
                    analysis_input,
                    candidates,
                    outcome="refused",
                    reason_codes=("ANALYSIS_SEMANTIC_VERIFIER_UNAVAILABLE",),
                )

        evidence = {item.evidence_id: item for item in analysis_input.evidence.items}
        matrices, matrix_rejections = _verify_matrices(candidates, evidence)
        calculations, calculation_rejections = self._verify_calculations(
            candidates.calculations,
            evidence,
            analysis_input.evidence,
        )
        verified: list[VerifiedClaimV2] = []
        rejected: list[ClaimRejectionV2] = [
            *matrix_rejections,
            *calculation_rejections,
        ]
        pending_semantic_claims: list[CandidateClaimV1] = []
        matrix_by_id = {matrix.matrix_id: matrix for matrix in matrices}
        calculation_by_id = {item.calculation_id: item for item in calculations}

        independent_claims: list[CandidateClaimV1] = []
        for claim in candidates.claims:
            if (
                claim.verification_mode in {"semantic_entailment", "premise_bound_interpretation"}
                and claim.premise_claim_ids
            ):
                pending_semantic_claims.append(claim)
                continue
            independent_claims.append(claim)
        for claim, (accepted, reason_code, refs, unsupported_summary) in self._verify_claim_group(
            independent_claims,
            evidence,
            analysis_input.evidence,
            matrix_by_id=matrix_by_id,
            calculation_by_id=calculation_by_id,
            deadline_ns=deadline_ns,
            semantic_verifier=semantic_verifier,
            completion_order=section_consumer is not None,
        ):
            if accepted:
                verified.append(
                    _verified_claim(
                        claim,
                        refs,
                        reason_code=reason_code,
                    )
                )
                if section_consumer is not None and claim.statement_kind == "fact":
                    section_consumer(
                        VerifiedAnalysisSectionV1(
                            analysis_input_ref=ArtifactRef(
                                artifact_id=analysis_input.analysis_input_id,
                                revision=1,
                                artifact_hash=analysis_input.analysis_input_hash,
                            ),
                            claim=verified[-1],
                        )
                    )
            else:
                rejected.append(_rejection(claim, reason_code, unsupported_summary))

        # Transport completion order must not change the final snapshot or its hash.
        candidate_order = {claim.claim_id: index for index, claim in enumerate(candidates.claims)}
        verified.sort(key=lambda claim: candidate_order[claim.claim_id])
        rejected_claim_order = {
            claim.claim_id: index for index, claim in enumerate(independent_claims)
        }
        rejected.sort(key=lambda claim: rejected_claim_order.get(claim.claim_id, -1))
        verified_by_id = {claim.claim_id: claim for claim in verified}
        while pending_semantic_claims:
            deferred: list[CandidateClaimV1] = []
            eligible: list[CandidateClaimV1] = []
            progress = False
            for claim in pending_semantic_claims:
                if not set(claim.premise_claim_ids) <= set(verified_by_id):
                    deferred.append(claim)
                    continue
                premise_evidence_ids = {
                    ref.evidence_id
                    for premise_id in claim.premise_claim_ids
                    for ref in verified_by_id[premise_id].evidence_refs
                }
                if (
                    claim.verification_mode == "premise_bound_interpretation"
                    and not set(claim.evidence_ids) <= premise_evidence_ids
                ):
                    rejected.append(_rejection(claim, "ANALYSIS_PREMISE_EVIDENCE_MISMATCH"))
                    progress = True
                    continue
                # The contract permits premise-only bindings. Resolve them from
                # already verified support without acquiring any new Evidence.
                if not claim.evidence_ids:
                    claim = claim.model_copy(
                        update={"evidence_ids": tuple(sorted(premise_evidence_ids))}
                    )
                eligible.append(claim)
            for claim, (
                accepted,
                reason_code,
                refs,
                unsupported_summary,
            ) in self._verify_claim_group(
                eligible,
                evidence,
                analysis_input.evidence,
                matrix_by_id=matrix_by_id,
                calculation_by_id=calculation_by_id,
                deadline_ns=deadline_ns,
                semantic_verifier=semantic_verifier,
            ):
                if accepted:
                    verified_claim = _verified_claim(
                        claim,
                        refs,
                        reason_code=reason_code,
                    )
                    verified.append(verified_claim)
                    verified_by_id[verified_claim.claim_id] = verified_claim
                else:
                    rejected.append(_rejection(claim, reason_code, unsupported_summary))
                progress = True
            if not progress:
                rejected.extend(
                    _rejection(claim, "ANALYSIS_PREMISE_NOT_VERIFIED") for claim in deferred
                )
                break
            pending_semantic_claims = deferred

        # Dependency evaluation order is not the requested reading order.
        verified.sort(key=lambda claim: candidate_order[claim.claim_id])
        used_evidence_ids = {
            reference.evidence_id for claim in verified for reference in claim.evidence_refs
        }
        for matrix in matrices:
            used_evidence_ids.update(
                evidence_id for cell in matrix.cells for evidence_id in cell.evidence_ids
            )
        for calculation in calculations:
            used_evidence_ids.update(calculation.input_evidence_ids)
        evidence_refs = tuple(
            _evidence_ref(evidence[evidence_id])
            for evidence_id in sorted(used_evidence_ids)
            if evidence_id in evidence
        )
        # Coverage governs whole-task completion, not delivery of independently verified facts.
        request_coverage = None
        if require_request_coverage:
            failure = "ATTACHMENT_REQUEST_COVERAGE_UNAVAILABLE"
            try:
                remaining = (
                    None
                    if deadline_ns is None
                    else max(0, (deadline_ns - self._clock()) // 1_000_000)
                )
                if isinstance(semantic_verifier, RequestCoverageVerifierPort):
                    request_coverage = semantic_verifier.review_request_coverage(
                        analysis_input, candidates, timeout_ms=remaining
                    )
                    if (
                        request_coverage.analysis_input_hash != analysis_input.analysis_input_hash
                        or request_coverage.candidate_set_hash != candidates.candidate_set_hash
                    ):
                        raise ValueError("coverage authority mismatch")
                else:
                    raise TypeError("coverage review is unavailable")
            except EgressPolicyDenied:
                raise
            except Exception:
                request_coverage = AttachmentRequestCoverageV1(
                    schema_version=ATTACHMENT_REQUEST_COVERAGE_VERSION,
                    analysis_input_hash=analysis_input.analysis_input_hash,
                    candidate_set_hash=candidates.candidate_set_hash,
                    failure_code=failure,
                )
            if request_coverage.failure_code:
                logging.getLogger(__name__).warning(
                    "attachment request coverage unavailable request_id=%s reason=%s",
                    analysis_input.request_ref.request_id,
                    request_coverage.failure_code,
                )

        limitations = list(candidates.limitations)
        if ATTACHMENT_SELECTED_RANGE_ONLY in limitations and citation_scope_is_informational(
            analysis_input.evidence,
            request_coverage,
            {claim.claim_id for claim in verified},
            rejected,
        ):
            limitations[limitations.index(ATTACHMENT_SELECTED_RANGE_ONLY)] = (
                ATTACHMENT_CITATION_SCOPE_INFO
            )
        if request_coverage is not None:
            limitations.extend(request_coverage.limitations({claim.claim_id for claim in verified}))
        # Exact source premises close the Evidence bundle, but do not answer a
        # semantic request when every proposed interpretation/finding was rejected.
        # Decide this before sealing Verification; Delivery consumes the decision.
        # Both attachment semantic producers create exact claims only as server
        # coverage premises in _candidate_claims; models cannot propose them.
        # Structural/targeted excerpt strategies have a different strategy kind.
        semantic_ids = {
            claim.claim_id
            for claim in candidates.claims
            if claim.verification_mode in {"semantic_entailment", "premise_bound_interpretation"}
        }
        exact_ids = {
            claim.claim_id
            for claim in candidates.claims
            if claim.verification_mode == "exact_excerpt"
        }
        if (
            candidates.strategy_ref.strategy_kind == "model_proposed_attachment_semantics"
            and semantic_ids
            and semantic_ids <= {claim.claim_id for claim in rejected}
            and verified
            and {claim.claim_id for claim in verified} <= exact_ids
            and not matrices
            and not calculations
        ):
            limitations.append(ATTACHMENT_SEMANTIC_ANSWER_UNAVAILABLE)
        if "KNOWLEDGE_DOCUMENT_INVENTORY_FACETS" in analysis_input.directive.reason_codes:
            covered_dimensions = {claim.dimension_id for claim in verified}
            limitations.extend(
                f"{INVENTORY_MISSING_PREFIX}{dimension}"
                for dimension in analysis_input.directive.dimension_ids
                if dimension not in covered_dimensions
            )
        if rejected:
            limitations.append("ANALYSIS_CANDIDATE_CLAIMS_REJECTED")
            if attachment_records:
                accepted_ids = {claim.claim_id for claim in verified}
                total_rows = sum(len(record.record_set.rows) for record in attachment_records)
                verified_rows = sum(
                    len(record.record_set.rows)
                    for record in attachment_records
                    if record.claim_id in accepted_ids
                )
                if verified_rows < total_rows:
                    limitations.append(
                        f"表格候选共 {total_rows} 行，本次通过核验 {verified_rows} 行，"
                        f"其余 {total_rows - verified_rows} 行未交付。"
                    )
        incomplete_reasons = tuple(
            dict.fromkeys(
                item.reason_code
                for item in rejected
                if item.reason_code in SEMANTIC_VERIFICATION_INCOMPLETE_REASONS
            )
        )
        if incomplete_reasons:
            limitations.append("ANALYSIS_SEMANTIC_VERIFICATION_INCOMPLETE")
        if any(cell.status != "supported" for matrix in matrices for cell in matrix.cells):
            limitations.append("ANALYSIS_COMPARISON_HAS_UNRESOLVED_CELLS")
        data_as_of = _data_as_of(
            evidence[evidence_id] for evidence_id in used_evidence_ids if evidence_id in evidence
        )
        if data_as_of is None:
            limitations.append("ANALYSIS_DATA_AS_OF_UNKNOWN")
        limitations = list(dict.fromkeys(limitations))

        has_output = bool(verified or matrices)
        outcome = (
            "refused"
            if not has_output
            else "verified_with_limitations"
            if limitations
            else "verified"
        )
        reasons = (
            ("ANALYSIS_VERIFICATION_REFUSED",)
            if outcome == "refused"
            else (
                ("ANALYSIS_VERIFIED_WITH_LIMITATIONS",) if limitations else ("ANALYSIS_VERIFIED",)
            )
        )
        return _build_result(
            analysis_input,
            candidates,
            outcome=outcome,
            verified_claims=tuple(verified) if has_output else (),
            rejected_claims=tuple(rejected),
            comparison_matrices=matrices if has_output else (),
            calculations=calculations if has_output else (),
            evidence_refs=evidence_refs if has_output else (),
            limitations=tuple(limitations) if has_output else (),
            reason_codes=tuple(
                dict.fromkeys(
                    (
                        *reasons,
                        *incomplete_reasons,
                        *(
                            (request_coverage.failure_code,)
                            if request_coverage and request_coverage.failure_code
                            else ()
                        ),
                    )
                )
            ),
            data_as_of=data_as_of if has_output else None,
            request_coverage=request_coverage,
        )

    def _verify_claim_group(
        self,
        claims: list[CandidateClaimV1],
        evidence: dict[str, GovernedEvidenceItem],
        bundle: GovernedEvidenceBundle,
        *,
        matrix_by_id: dict[str, ComparisonMatrixV2],
        calculation_by_id: dict[str, CalculationLineageV2],
        deadline_ns: int | None,
        semantic_verifier: SemanticEntailmentVerifierPort | None,
        completion_order: bool = False,
    ) -> Iterable[
        tuple[CandidateClaimV1, tuple[bool, str, tuple[EvidenceReferenceV2, ...], str | None]]
    ]:
        """Check one dependency-ready group without changing its output order.

        Every worker goes through the existing scope checks and reads the same
        absolute deadline when it actually starts. No new Evidence is acquired.
        The provider must honor timeout_ms; the attachment adapter already does.
        """

        def verify(claim: CandidateClaimV1):
            return self._verify_claim(
                claim,
                evidence,
                bundle,
                matrix_by_id=matrix_by_id,
                calculation_by_id=calculation_by_id,
                deadline_ns=deadline_ns,
                semantic_verifier=semantic_verifier,
            )

        semantic_claims = tuple(
            claim
            for claim in claims
            if claim.verification_mode in {"semantic_entailment", "premise_bound_interpretation"}
        )
        if len(semantic_claims) > 1 and isinstance(
            semantic_verifier, BatchSemanticEntailmentVerifierPort
        ):
            remaining_ms = (
                None if deadline_ns is None else max(0, (deadline_ns - self._clock()) // 1_000_000)
            )
            if (
                completion_order
                and (remaining_ms is None or remaining_ms > 0)
                and isinstance(semantic_verifier, IncrementalBatchSemanticEntailmentVerifierPort)
            ):
                for claim in claims:
                    if claim not in semantic_claims:
                        yield claim, verify(claim)
                seen = set()
                try:
                    for index, decision in semantic_verifier.verify_many_iter(
                        semantic_claims, bundle, timeout_ms=remaining_ms
                    ):
                        if (
                            type(index) is not int
                            or not 0 <= index < len(semantic_claims)
                            or index in seen
                        ):
                            raise ValueError("invalid incremental verification identity")
                        claim = semantic_claims[index]
                        checked = self._semantic_decision_result(claim, evidence, decision)
                        seen.add(index)
                        yield claim, checked
                except EgressPolicyDenied:
                    raise
                except Exception:
                    if len(seen) == len(semantic_claims):
                        raise
                for index, claim in enumerate(semantic_claims):
                    if index not in seen:
                        yield claim, (False, "ANALYSIS_SEMANTIC_VERIFIER_UNAVAILABLE", (), None)
                return
            if remaining_ms is not None and remaining_ms < 1:
                reason = "ATTACHMENT_SEMANTIC_VERIFICATION_BUDGET_EXCEEDED"
                decisions = tuple(
                    SemanticVerificationDecisionV1(
                        outcome="unsupported",
                        reason_code=reason,
                        evidence_ids=(),
                        verifier_id=semantic_verifier.verifier_id,
                        verifier_version=semantic_verifier.verifier_version,
                    )
                    for _ in semantic_claims
                )
            else:
                try:
                    decisions = semantic_verifier.verify_many(
                        semantic_claims,
                        bundle,
                        timeout_ms=remaining_ms,
                    )
                except EgressPolicyDenied:
                    raise
                except Exception:
                    decisions = ()
            if len(decisions) != len(semantic_claims):
                decisions = tuple(
                    SemanticVerificationDecisionV1(
                        outcome="unsupported",
                        reason_code="ANALYSIS_SEMANTIC_VERIFIER_UNAVAILABLE",
                        evidence_ids=(),
                        verifier_id=semantic_verifier.verifier_id,
                        verifier_version=semantic_verifier.verifier_version,
                    )
                    for _ in semantic_claims
                )
            batched = {
                claim.claim_id: self._semantic_decision_result(claim, evidence, decision)
                for claim, decision in zip(semantic_claims, decisions, strict=True)
            }
            for claim in claims:
                if claim.claim_id in batched:
                    yield claim, batched[claim.claim_id]
                else:
                    yield claim, verify(claim)
            return

        if self._max_semantic_concurrency == 1 or len(claims) < 2:
            yield from zip(claims, map(verify, claims), strict=True)
        else:
            with ThreadPoolExecutor(max_workers=self._max_semantic_concurrency) as executor:
                tasks = tuple(
                    executor.submit(copy_context().run, verify, claim) for claim in claims
                )
                if completion_order:
                    by_task = dict(zip(tasks, claims, strict=True))
                    for task in as_completed(tasks):
                        yield by_task[task], task.result()
                else:
                    yield from zip(claims, (task.result() for task in tasks), strict=True)

    @staticmethod
    def _semantic_decision_result(
        claim: CandidateClaimV1,
        evidence: dict[str, GovernedEvidenceItem],
        decision: SemanticVerificationDecisionV1,
    ) -> tuple[bool, str, tuple[EvidenceReferenceV2, ...], str | None]:
        referenced = tuple(
            evidence[evidence_id] for evidence_id in claim.evidence_ids if evidence_id in evidence
        )
        if len(referenced) != len(claim.evidence_ids):
            return False, "ANALYSIS_EVIDENCE_REFERENCE_MISSING", (), None
        if decision.outcome == "supported" and not decision.evidence_ids:
            return False, "ANALYSIS_SEMANTIC_VERIFIER_EMPTY_SUPPORT", (), None
        if not set(decision.evidence_ids) <= set(claim.evidence_ids) or (
            decision.outcome == "supported"
            and set(decision.evidence_ids) != set(claim.evidence_ids)
        ):
            return False, "ANALYSIS_SEMANTIC_VERIFIER_SCOPE_MISMATCH", (), None
        approved_refs = tuple(
            _evidence_ref(evidence[evidence_id]) for evidence_id in sorted(decision.evidence_ids)
        )
        return (
            decision.outcome == "supported",
            decision.reason_code,
            approved_refs if decision.outcome == "supported" else (),
            decision.unsupported_summary,
        )

    def verify_v2(
        self,
        analysis_input: AnalysisInputV2,
        candidates: AnalysisCandidateSetV2,
    ) -> AnalysisVerificationResultV3:
        """Verify every V2 fact against its exact governed observation member."""

        return verify_analysis_facts_v3(analysis_input, candidates)

    def _verify_claim(
        self,
        claim: CandidateClaimV1,
        evidence: dict[str, GovernedEvidenceItem],
        bundle,
        *,
        matrix_by_id: dict[str, ComparisonMatrixV2],
        calculation_by_id: dict[str, CalculationLineageV2],
        deadline_ns: int | None,
        semantic_verifier: SemanticEntailmentVerifierPort | None,
    ) -> tuple[bool, str, tuple[EvidenceReferenceV2, ...], str | None]:
        referenced = tuple(
            evidence[evidence_id] for evidence_id in claim.evidence_ids if evidence_id in evidence
        )
        if len(referenced) != len(claim.evidence_ids):
            return False, "ANALYSIS_EVIDENCE_REFERENCE_MISSING", (), None
        refs = tuple(_evidence_ref(item) for item in referenced)
        if claim.verification_mode == "exact_scalar":
            supported = any(_exact_scalar_supported(claim, item) for item in referenced)
            return (
                supported,
                (
                    "ANALYSIS_EXACT_SCALAR_VERIFIED"
                    if supported
                    else "ANALYSIS_SCALAR_OR_SCOPE_NOT_BACKED"
                ),
                refs if supported else (),
                None,
            )
        if claim.verification_mode == "exact_excerpt":
            supported = any(_exact_excerpt_supported(claim, item) for item in referenced)
            return (
                supported,
                (
                    "ANALYSIS_EXACT_EXCERPT_VERIFIED"
                    if supported
                    else "ANALYSIS_EXCERPT_OR_SCOPE_NOT_BACKED"
                ),
                refs if supported else (),
                None,
            )
        if claim.verification_mode == "comparison_cell":
            matrix = matrix_by_id.get(claim.comparison_matrix_ref or "")
            if matrix is None:
                return False, "ANALYSIS_COMPARISON_MATRIX_NOT_VERIFIED", (), None
            matrix_ids = {evidence_id for cell in matrix.cells for evidence_id in cell.evidence_ids}
            return (
                True,
                "ANALYSIS_COMPARISON_MATRIX_VERIFIED",
                tuple(_evidence_ref(evidence[item_id]) for item_id in sorted(matrix_ids)),
                None,
            )
        if claim.verification_mode == "registered_calculation":
            calculation = calculation_by_id.get(claim.calculation_ref)
            supported = (
                calculation is not None
                and claim.statement_kind == "calculation"
                and claim.text == calculation.result
                and claim.unit == calculation.unit
                and set(claim.scope.subject_refs)
                == {ref for item in referenced for ref in item.candidate.subject_refs}
                and set(claim.evidence_ids) == set(calculation.input_evidence_ids)
                and (deadline_ns is None or self._clock() < deadline_ns)
            )
            return (
                supported,
                (
                    "ANALYSIS_REGISTERED_CALCULATION_VERIFIED"
                    if supported
                    else "ANALYSIS_CALCULATION_NOT_VERIFIED"
                ),
                refs if supported else (),
                None,
            )
        if claim.verification_mode in {"semantic_entailment", "premise_bound_interpretation"}:
            if semantic_verifier is None:
                return False, "ANALYSIS_SEMANTIC_VERIFIER_UNAVAILABLE", (), None
            try:
                if deadline_ns is None:
                    decision = semantic_verifier.verify(claim, bundle)
                else:
                    remaining_ms = max(0, (deadline_ns - self._clock()) // 1_000_000)
                    if remaining_ms < 1:
                        return False, "ATTACHMENT_SEMANTIC_VERIFICATION_BUDGET_EXCEEDED", (), None
                    decision = semantic_verifier.verify(
                        claim,
                        bundle,
                        timeout_ms=remaining_ms,
                    )
            except EgressPolicyDenied:
                raise
            except Exception:
                return False, "ANALYSIS_SEMANTIC_VERIFIER_UNAVAILABLE", (), None
            if decision.outcome == "supported" and not decision.evidence_ids:
                return False, "ANALYSIS_SEMANTIC_VERIFIER_EMPTY_SUPPORT", (), None
            if not set(decision.evidence_ids) <= set(claim.evidence_ids):
                return False, "ANALYSIS_SEMANTIC_VERIFIER_SCOPE_MISMATCH", (), None
            approved_refs = tuple(
                _evidence_ref(evidence[evidence_id])
                for evidence_id in sorted(decision.evidence_ids)
            )
            return (
                decision.outcome == "supported",
                decision.reason_code,
                approved_refs if decision.outcome == "supported" else (),
                decision.unsupported_summary,
            )
        return False, "ANALYSIS_VERIFICATION_MODE_UNSUPPORTED", (), None

    def _verify_calculations(
        self,
        candidates: tuple[CandidateCalculationV1, ...],
        evidence: dict[str, GovernedEvidenceItem],
        bundle,
    ) -> tuple[tuple[CalculationLineageV2, ...], list[ClaimRejectionV2]]:
        verified: list[CalculationLineageV2] = []
        rejected: list[ClaimRejectionV2] = []
        for calculation in candidates:
            if not set(calculation.input_evidence_ids) <= set(evidence):
                rejected.append(
                    ClaimRejectionV2(
                        claim_id=f"calculation:{calculation.calculation_id}",
                        statement_kind="calculation",
                        text=calculation.formula_id,
                        reason_code="ANALYSIS_CALCULATION_EVIDENCE_MISSING",
                        evidence_ids=calculation.input_evidence_ids,
                    )
                )
                continue
            if self._calculation_verifier is None:
                rejected.append(
                    ClaimRejectionV2(
                        claim_id=f"calculation:{calculation.calculation_id}",
                        statement_kind="calculation",
                        text=calculation.formula_id,
                        reason_code="ANALYSIS_CALCULATION_VERIFIER_UNAVAILABLE",
                        evidence_ids=calculation.input_evidence_ids,
                    )
                )
                continue
            decision = self._calculation_verifier.verify(
                calculation,
                bundle,
            )
            if decision.outcome != "supported":
                rejected.append(
                    ClaimRejectionV2(
                        claim_id=f"calculation:{calculation.calculation_id}",
                        statement_kind="calculation",
                        text=calculation.formula_id,
                        reason_code=decision.reason_code,
                        evidence_ids=calculation.input_evidence_ids,
                    )
                )
                continue
            verified.append(
                CalculationLineageV2(
                    calculation_id=calculation.calculation_id,
                    formula_id=calculation.formula_id,
                    input_evidence_ids=calculation.input_evidence_ids,
                    result=calculation.result,
                    unit=calculation.unit,
                )
            )
        return tuple(verified), rejected


def _verify_matrices(
    candidates: AnalysisCandidateSetV1,
    evidence: dict[str, GovernedEvidenceItem],
) -> tuple[tuple[ComparisonMatrixV2, ...], list[ClaimRejectionV2]]:
    matrices: list[ComparisonMatrixV2] = []
    rejected: list[ClaimRejectionV2] = []
    for matrix in candidates.comparison_matrices:
        cells: list[ComparisonCellV2] = []
        valid = True
        for cell in matrix.cells:
            verified_cell = _verify_matrix_cell(cell, evidence)
            if verified_cell is None:
                valid = False
                rejected.append(
                    ClaimRejectionV2(
                        claim_id=(
                            f"matrix:{matrix.matrix_id}:{cell.subject_ref}:{cell.dimension_id}"
                        ),
                        statement_kind="comparison",
                        text=f"{cell.subject_ref}/{cell.dimension_id}",
                        reason_code="ANALYSIS_COMPARISON_CELL_NOT_BACKED",
                        evidence_ids=cell.evidence_ids,
                    )
                )
            else:
                cells.append(verified_cell)
        if valid:
            matrices.append(
                ComparisonMatrixV2(
                    matrix_id=matrix.matrix_id,
                    subject_refs=matrix.subject_refs,
                    dimension_ids=matrix.dimension_ids,
                    cells=tuple(cells),
                )
            )
    return tuple(matrices), rejected


def _verify_matrix_cell(
    cell: CandidateComparisonCellV1,
    evidence: dict[str, GovernedEvidenceItem],
) -> ComparisonCellV2 | None:
    if not set(cell.evidence_ids) <= set(evidence):
        return None
    if cell.status == "missing":
        return ComparisonCellV2(
            subject_ref=cell.subject_ref,
            dimension_id=cell.dimension_id,
            status="missing",
            reason_code=cell.reason_code,
        )
    if cell.status == "ambiguous_subject":
        if not all(
            cell.subject_ref in evidence[item_id].candidate.subject_refs
            and len(evidence[item_id].candidate.subject_refs) > 1
            for item_id in cell.evidence_ids
        ):
            return None
        return ComparisonCellV2(
            subject_ref=cell.subject_ref,
            dimension_id=cell.dimension_id,
            status="missing",
            reason_code="ANALYSIS_AMBIGUOUS_SUBJECT_BINDING",
        )
    observations = [
        (item_id, value, unit)
        for item_id in cell.evidence_ids
        for value, unit in _subject_dimension_values(
            evidence[item_id],
            cell.subject_ref,
            cell.dimension_id,
        )
    ]
    if cell.status == "supported":
        if not any(value == cell.value and unit == cell.unit for _, value, unit in observations):
            return None
        return ComparisonCellV2(
            subject_ref=cell.subject_ref,
            dimension_id=cell.dimension_id,
            value=cell.value,
            unit=cell.unit,
            status="supported",
            evidence_ids=cell.evidence_ids,
        )
    distinct = {canonical_sha256({"value": value, "unit": unit}) for _, value, unit in observations}
    if len(distinct) < 2:
        return None
    return ComparisonCellV2(
        subject_ref=cell.subject_ref,
        dimension_id=cell.dimension_id,
        status="conflicted",
        evidence_ids=cell.evidence_ids,
        reason_code=cell.reason_code,
    )


def _subject_dimension_values(
    item: GovernedEvidenceItem,
    subject_ref: str,
    dimension_id: str,
) -> tuple[tuple[object, str | None], ...]:
    candidate = item.candidate
    if candidate.subject_refs != (subject_ref,):
        return ()
    content = candidate.content
    if isinstance(content, MetricObservationContent) and content.metric_id == dimension_id:
        return ((content.value, content.unit),)
    if isinstance(content, BusinessRecordContent) and dimension_id in content.values:
        return ((content.values[dimension_id], None),)
    return ()


def _exact_scalar_supported(
    claim: CandidateClaimV1,
    item: GovernedEvidenceItem,
) -> bool:
    if not _scope_matches(claim, item):
        return False
    content = item.candidate.content
    if isinstance(content, MetricObservationContent):
        return (
            content.metric_id == claim.metric_id
            and content.value == claim.asserted_value
            and content.unit == claim.unit
        )
    if isinstance(content, BusinessRecordContent):
        return (
            claim.metric_id in content.values
            and content.values[claim.metric_id] == claim.asserted_value
            and claim.unit is None
        )
    return False


def _exact_excerpt_supported(
    claim: CandidateClaimV1,
    item: GovernedEvidenceItem,
) -> bool:
    content = item.candidate.content
    if isinstance(content, PublicWebSupportContentV1):
        if content.fetch_status == "fetched":
            source_text = content.fetched_text
        elif content.fetch_status == "snippet_only":
            source_text = content.snippet
        else:
            source_text = None
        return _scope_matches(claim, item) and source_text is not None and claim.text in source_text
    if isinstance(content, DocumentSupportContent):
        return exact_document_excerpt_supported(
            claim,
            content=content,
            subject_refs=item.candidate.subject_refs,
            entity_refs=item.candidate.entity_refs,
            temporal_scope=item.candidate.temporal_scope,
            freshness=item.candidate.freshness,
        )
    return (
        _scope_matches(claim, item)
        and isinstance(
            content,
            (AttachmentChunkSupportContentV1, AttachmentRetrievedChunkSupportContentV1),
        )
        and claim.text in content.text
    )


def exact_document_excerpt_supported(
    claim: CandidateClaimV1,
    *,
    content: DocumentSupportContent,
    subject_refs: tuple[str, ...],
    entity_refs: tuple[str, ...],
    temporal_scope: TemporalScope,
    freshness: Freshness,
) -> bool:
    """Shared exact-excerpt rule for old Bundle and new Goal Evidence."""
    return (
        claim.scope.subject_refs == subject_refs
        and claim.scope.entity_refs == entity_refs
        and claim.scope.period_start == temporal_scope.period_start
        and claim.scope.period_end == temporal_scope.period_end
        and claim.scope.data_as_of == freshness.data_as_of
        and claim.text in content.text
    )


def _scope_matches(claim: CandidateClaimV1, item: GovernedEvidenceItem) -> bool:
    candidate = item.candidate
    if isinstance(candidate.content, AttachmentRetrievedChunkSupportContentV1):
        # A targeted candidate retains the complete requested universe in its
        # requirement binding, while one claim may truthfully concern only the
        # attachment that supplied its cited hit.  Full-text attachment
        # candidates keep the original exact-universe comparison below.
        return (
            candidate.content.attachment_ref in claim.scope.subject_refs
            and set(claim.scope.subject_refs)
            <= set(candidate.content.retrieval_scope_attachment_refs)
            and claim.scope.entity_refs == candidate.entity_refs
            and claim.scope.period_start == candidate.temporal_scope.period_start
            and claim.scope.period_end == candidate.temporal_scope.period_end
            and claim.scope.data_as_of == candidate.freshness.data_as_of
        )
    return (
        claim.scope.subject_refs == candidate.subject_refs
        and claim.scope.entity_refs == candidate.entity_refs
        and claim.scope.period_start == candidate.temporal_scope.period_start
        and claim.scope.period_end == candidate.temporal_scope.period_end
        and claim.scope.data_as_of == candidate.freshness.data_as_of
    )


def _verified_claim(
    claim: CandidateClaimV1,
    evidence_refs: tuple[EvidenceReferenceV2, ...],
    *,
    reason_code: str,
) -> VerifiedClaimV2:
    return VerifiedClaimV2(
        claim_id=claim.claim_id,
        statement_kind=claim.statement_kind,
        text=claim.text,
        dimension_id=claim.dimension_id,
        scope=claim.scope,
        evidence_refs=evidence_refs,
        calculation_ref=claim.calculation_ref,
        comparison_matrix_ref=claim.comparison_matrix_ref,
        premise_claim_ids=claim.premise_claim_ids,
        verification_reason_code=reason_code,
    )


def _rejection(
    claim: CandidateClaimV1, reason_code: str, unsupported_summary: str | None = None
) -> ClaimRejectionV2:
    return ClaimRejectionV2(
        claim_id=claim.claim_id,
        statement_kind=claim.statement_kind,
        text=claim.text,
        reason_code=reason_code,
        evidence_ids=claim.evidence_ids,
        unsupported_summary=(
            unsupported_summary if reason_code == "ATTACHMENT_SEMANTIC_NOT_ENTAILED" else None
        ),
    )


def _evidence_ref(item: GovernedEvidenceItem) -> EvidenceReferenceV2:
    return EvidenceReferenceV2(
        evidence_id=item.evidence_id,
        evidence_hash=item.evidence_hash,
        requirement_id=item.candidate.requirement_binding.requirement_id,
    )


def _data_as_of(items: Iterable[GovernedEvidenceItem]):
    known = [
        item.candidate.freshness.data_as_of
        for item in items
        if item.candidate.freshness.data_as_of is not None
    ]
    return min(known) if known else None


def _validate_candidate_binding(
    analysis_input: AnalysisInputV1,
    candidates: AnalysisCandidateSetV1,
) -> None:
    if candidates.analysis_input_ref != ArtifactRef(
        artifact_id=analysis_input.analysis_input_id,
        revision=1,
        artifact_hash=analysis_input.analysis_input_hash,
    ):
        raise ValueError("Analysis Candidate Set input ref mismatch")
    if candidates.analysis_input_hash != analysis_input.analysis_input_hash:
        raise ValueError("Analysis Candidate Set input hash mismatch")
    if any(
        claim.dimension_id is not None
        and claim.dimension_id not in analysis_input.directive.dimension_ids
        for claim in candidates.claims
    ):
        raise ValueError("Analysis Claim dimension is outside the approved directive")


def _terminal_result(
    analysis_input: AnalysisInputV1,
    candidates: AnalysisCandidateSetV1,
    *,
    outcome: str,
    reason_codes: tuple[str, ...],
) -> AnalysisVerificationResultV2:
    return _build_result(
        analysis_input,
        candidates,
        outcome=outcome,
        reason_codes=reason_codes,
    )


def _build_result(
    analysis_input: AnalysisInputV1,
    candidates: AnalysisCandidateSetV1,
    *,
    outcome: str,
    verified_claims: tuple[VerifiedClaimV2, ...] = (),
    rejected_claims: tuple[ClaimRejectionV2, ...] = (),
    comparison_matrices: tuple[ComparisonMatrixV2, ...] = (),
    calculations: tuple[CalculationLineageV2, ...] = (),
    evidence_refs: tuple[EvidenceReferenceV2, ...] = (),
    limitations: tuple[str, ...] = (),
    reason_codes: tuple[str, ...],
    data_as_of=None,
    request_coverage: AttachmentRequestCoverageV1 | None = None,
) -> AnalysisVerificationResultV2:
    fingerprint = canonical_sha256(
        {
            "analysis_input_hash": analysis_input.analysis_input_hash,
            "candidate_set_hash": candidates.candidate_set_hash,
            "outcome": outcome,
            "verified_claims": [item.model_dump(mode="json") for item in verified_claims],
            "rejected_claims": [item.model_dump(mode="json") for item in rejected_claims],
            "matrices": [item.model_dump(mode="json") for item in comparison_matrices],
            "calculations": [item.model_dump(mode="json") for item in calculations],
            "limitations": limitations,
            "reason_codes": reason_codes,
            "data_as_of": data_as_of.isoformat() if data_as_of is not None else None,
            **(
                {"request_coverage": request_coverage.model_dump(mode="json")}
                if request_coverage
                else {}
            ),
        }
    )
    return AnalysisVerificationResultV2(
        verification_result_id=f"analysis-verification-{fingerprint[:24]}",
        analysis_input_ref=ArtifactRef(
            artifact_id=analysis_input.analysis_input_id,
            revision=1,
            artifact_hash=analysis_input.analysis_input_hash,
        ),
        analysis_input_hash=analysis_input.analysis_input_hash,
        candidate_set_ref=ArtifactRef(
            artifact_id=candidates.candidate_set_id,
            revision=1,
            artifact_hash=candidates.candidate_set_hash,
        ),
        candidate_set_hash=candidates.candidate_set_hash,
        outcome=outcome,
        verified_claims=verified_claims,
        rejected_claims=rejected_claims,
        comparison_matrices=comparison_matrices,
        calculations=calculations,
        evidence_refs=evidence_refs,
        limitations=limitations,
        reason_codes=reason_codes,
        data_as_of=data_as_of,
        request_coverage=request_coverage,
    )
