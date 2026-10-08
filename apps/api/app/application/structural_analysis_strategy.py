"""Deterministic typed-Evidence Analysis strategy.

It deliberately does not infer prose semantics.  Ambiguous subject binding,
missing cells and conflicts remain explicit candidate states.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from time import monotonic_ns
from collections.abc import Callable

from app.domain.agent_run.analysis import AnalysisInputV1
from app.domain.agent_run.analysis_input_v2 import AnalysisInputV2
from app.domain.agent_run.analysis_candidates import (
    AnalysisBudgetUsageV1,
    AnalysisBudgetUsageV2,
    AnalysisCandidateSetV1,
    AnalysisCandidateSetV2,
    AnalysisStrategyRefV1,
    CandidateFactV2,
    CandidateClaimV1,
    CandidateComparisonCellV1,
    CandidateComparisonMatrixV1,
    analytics_fact_text,
    structural_analysis_strategy_ref_v2,
)
from app.domain.agent_run.claims import ClaimScopeV2, EvidenceReferenceV2
from app.domain.agent_run.execution_result import ArtifactRef, ScalarValue
from app.domain.evidence.candidates import (
    AttachmentChunkSupportContentV1,
    BusinessRecordContent,
    DocumentSupportContent,
    MetricObservationContent,
    PublicWebSupportContentV1,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.tokens.estimator import estimate_tokens


@dataclass(frozen=True)
class _ObservedValue:
    value: ScalarValue
    unit: str | None
    evidence_id: str


class StructuralAnalysisStrategy:
    strategy_id = "structural-evidence-analysis"
    strategy_version = "v1"

    def __init__(
        self,
        *,
        monotonic_clock_ns: Callable[[], int] = monotonic_ns,
        include_document_excerpts: bool = True,
    ) -> None:
        self._monotonic_clock_ns = monotonic_clock_ns
        self._include_document_excerpts = include_document_excerpts

    def propose(self, analysis_input: AnalysisInputV1) -> AnalysisCandidateSetV1:
        if analysis_input.directive.analysis_kind == "comparison":
            return self._comparison(analysis_input)
        return self._facts(analysis_input)

    def propose_v2(self, analysis_input: AnalysisInputV2) -> AnalysisCandidateSetV2:
        """Produce only exact observation facts for the governed monthly slice."""

        resolved = AnalysisInputV2.model_validate(
            analysis_input.model_dump(mode="python", round_trip=True)
        )
        started_ns = self._monotonic_clock_ns()
        if resolved.directive.analysis_kind != "descriptive_analysis":
            return _terminal_v2(
                resolved,
                elapsed_ms=_elapsed_ms(started_ns, self._monotonic_clock_ns()),
                outcome="unsupported",
                reason_code="ANALYSIS_V2_KIND_UNSUPPORTED",
            )
        try:
            data_as_of = resolved.evidence_data_as_of()
        except ValueError:
            return _terminal_v2(
                resolved,
                elapsed_ms=_elapsed_ms(started_ns, self._monotonic_clock_ns()),
                outcome="unsupported",
                reason_code="ANALYSIS_V2_DATA_AS_OF_UNRESOLVED",
            )

        facts: list[CandidateFactV2] = []
        limitations = set(resolved.limitations)
        for item in sorted(resolved.evidence.items, key=lambda value: value.evidence_id):
            observation = item.candidate.content.observation
            if observation.null_state != "present":
                limitations.add("ANALYSIS_OBSERVATION_VALUE_MISSING")
                continue
            assert observation.value_decimal is not None
            fact_limitations = tuple(
                dict.fromkeys(
                    (
                        *item.candidate.warning_codes,
                        *item.candidate.limitation_codes,
                        *item.admission_limitation_codes,
                        *observation.limitation_codes,
                    )
                )
            )
            evidence_ref = EvidenceReferenceV2(
                evidence_id=item.evidence_id,
                evidence_hash=item.evidence_hash,
                requirement_id=item.candidate.requirement_id,
            )
            text = analytics_fact_text(
                metric_id=observation.metric_id,
                metric_definition_version=observation.metric_definition_version,
                period_start=observation.period_start,
                value_decimal=observation.value_decimal,
                unit_code=observation.unit_code,
                unit_semantics_status=observation.unit_semantics_status,
            )
            claim_id = (
                "analysis-fact-"
                + canonical_sha256(
                    {
                        "analysis_input_hash": resolved.content_hash,
                        "evidence_ref": evidence_ref.model_dump(mode="json"),
                        "observation_member_hash": item.candidate.observation_member_hash,
                    }
                )[:24]
            )
            facts.append(
                CandidateFactV2(
                    claim_id=claim_id,
                    text=text,
                    scope=ClaimScopeV2(
                        subject_refs=item.candidate.subject_refs,
                        period_start=observation.period_start,
                        period_end=observation.period_end,
                        data_as_of=data_as_of,
                    ),
                    evidence_ref=evidence_ref,
                    observation_id=observation.observation_id,
                    observation_member_hash=item.candidate.observation_member_hash,
                    metric_id=observation.metric_id,
                    metric_definition_version=observation.metric_definition_version,
                    value_decimal=observation.value_decimal,
                    unit_code=observation.unit_code,
                    unit_semantics_status=observation.unit_semantics_status,
                    period_start=observation.period_start,
                    period_end=observation.period_end,
                    timezone=observation.timezone,
                    dimension_coordinates=observation.dimension_coordinates,
                    limitation_codes=fact_limitations,
                )
            )

        required_claims = len(facts)
        required_tokens = sum(estimate_tokens(item.text) for item in facts)
        elapsed_ms = _elapsed_ms(started_ns, self._monotonic_clock_ns())
        exceeded = (
            required_claims > resolved.budget.max_claims
            or required_tokens > resolved.budget.max_output_tokens
            or elapsed_ms > resolved.budget.max_duration_ms
        )
        if exceeded:
            return _terminal_v2(
                resolved,
                elapsed_ms=elapsed_ms,
                outcome="budget_exceeded",
                reason_code="ANALYSIS_V2_BUDGET_EXCEEDED",
                required_claims=required_claims,
                required_tokens=required_tokens,
            )
        if not facts:
            return _terminal_v2(
                resolved,
                elapsed_ms=elapsed_ms,
                outcome="unsupported",
                reason_code="ANALYSIS_V2_NO_PRESENT_FACTS",
            )
        ordered_limitations = tuple(sorted(limitations))
        fingerprint = canonical_sha256(
            {
                "analysis_input_ref": resolved.to_ref().model_dump(mode="json"),
                "fact_ids": tuple(item.claim_id for item in facts),
            }
        )
        return AnalysisCandidateSetV2(
            candidate_set_id=f"analysis-candidates-{fingerprint[:24]}",
            analysis_input_ref=resolved.to_ref(),
            analysis_input_hash=resolved.content_hash,
            strategy_ref=_strategy_ref_v2(),
            outcome="ready_with_limitations" if ordered_limitations else "ready",
            facts=tuple(facts),
            budget_usage=AnalysisBudgetUsageV2(
                required_claims=required_claims,
                produced_claims=required_claims,
                required_output_tokens=required_tokens,
                produced_output_tokens=required_tokens,
                # Runtime duration decides the budget outcome above, but it is
                # not stable artifact identity material.
                elapsed_ms=0,
            ),
            limitations=ordered_limitations,
            reason_codes=(
                "ANALYSIS_V2_FACTS_READY_WITH_LIMITATIONS"
                if ordered_limitations
                else "ANALYSIS_V2_FACTS_READY",
            ),
        )

    def _comparison(self, analysis_input: AnalysisInputV1) -> AnalysisCandidateSetV1:
        directive = analysis_input.directive
        subjects = directive.subject_refs
        dimensions = directive.dimension_ids
        if not dimensions and any(
            requirement.selector == "shared_available"
            for requirement in directive.dimension_requirements
        ):
            dimensions = _shared_available_dimensions(analysis_input)
        if not dimensions:
            return self._terminal(
                analysis_input,
                outcome="unsupported",
                reason_codes=("ANALYSIS_COMPARISON_SHARED_DIMENSIONS_UNAVAILABLE",),
            )
        required_cells = len(subjects) * len(dimensions)
        if required_cells > analysis_input.budget.max_comparison_cells:
            return self._terminal(
                analysis_input,
                outcome="budget_exceeded",
                reason_codes=("ANALYSIS_COMPARISON_CELL_BUDGET_EXCEEDED",),
                required_cells=required_cells,
            )

        exact: dict[tuple[str, str], list[_ObservedValue]] = defaultdict(list)
        ambiguous: dict[tuple[str, str], list[str]] = defaultdict(list)
        requested_subjects = set(subjects)
        requested_dimensions = set(dimensions)
        for item in analysis_input.evidence.items:
            candidate = item.candidate
            values = _candidate_dimension_values(candidate.content, requested_dimensions)
            bound_subjects = tuple(
                subject for subject in candidate.subject_refs if subject in requested_subjects
            )
            for dimension_id, value, unit in values:
                if len(bound_subjects) == 1:
                    exact[(bound_subjects[0], dimension_id)].append(
                        _ObservedValue(value=value, unit=unit, evidence_id=item.evidence_id)
                    )
                elif len(bound_subjects) > 1:
                    for subject_ref in bound_subjects:
                        ambiguous[(subject_ref, dimension_id)].append(item.evidence_id)

        cells: list[CandidateComparisonCellV1] = []
        unresolved = False
        for subject_ref in subjects:
            for dimension_id in dimensions:
                observations = exact[(subject_ref, dimension_id)]
                distinct = {
                    canonical_sha256({"value": item.value, "unit": item.unit})
                    for item in observations
                }
                if len(distinct) == 1:
                    first = observations[0]
                    cells.append(
                        CandidateComparisonCellV1(
                            subject_ref=subject_ref,
                            dimension_id=dimension_id,
                            value=first.value,
                            unit=first.unit,
                            status="supported",
                            evidence_ids=tuple(
                                dict.fromkeys(item.evidence_id for item in observations)
                            ),
                        )
                    )
                elif len(distinct) > 1:
                    unresolved = True
                    cells.append(
                        CandidateComparisonCellV1(
                            subject_ref=subject_ref,
                            dimension_id=dimension_id,
                            status="conflicted",
                            evidence_ids=tuple(
                                dict.fromkeys(item.evidence_id for item in observations)
                            ),
                            reason_code="ANALYSIS_COMPARISON_VALUE_CONFLICT",
                        )
                    )
                elif ambiguous[(subject_ref, dimension_id)]:
                    unresolved = True
                    cells.append(
                        CandidateComparisonCellV1(
                            subject_ref=subject_ref,
                            dimension_id=dimension_id,
                            status="ambiguous_subject",
                            evidence_ids=tuple(
                                dict.fromkeys(ambiguous[(subject_ref, dimension_id)])
                            ),
                            reason_code="ANALYSIS_AMBIGUOUS_SUBJECT_BINDING",
                        )
                    )
                else:
                    unresolved = True
                    cells.append(
                        CandidateComparisonCellV1(
                            subject_ref=subject_ref,
                            dimension_id=dimension_id,
                            status="missing",
                            reason_code="ANALYSIS_COMPARISON_VALUE_MISSING",
                        )
                    )

        fingerprint = canonical_sha256(
            {
                "analysis_input_hash": analysis_input.analysis_input_hash,
                "subjects": subjects,
                "dimensions": dimensions,
            }
        )
        matrix = CandidateComparisonMatrixV1(
            matrix_id=f"analysis-matrix-{fingerprint[:24]}",
            subject_refs=subjects,
            dimension_ids=dimensions,
            cells=tuple(cells),
        )
        limitations = ("ANALYSIS_COMPARISON_HAS_UNRESOLVED_CELLS",) if unresolved else ()
        return self._result(
            analysis_input,
            outcome=("ready_with_limitations" if limitations else "ready"),
            comparison_matrices=(matrix,),
            required_cells=required_cells,
            produced_cells=required_cells,
            limitations=limitations,
            reason_codes=(
                "ANALYSIS_STRUCTURAL_COMPARISON_READY_WITH_LIMITATIONS"
                if limitations
                else "ANALYSIS_STRUCTURAL_COMPARISON_READY",
            ),
        )

    def _facts(self, analysis_input: AnalysisInputV1) -> AnalysisCandidateSetV1:
        claims: list[CandidateClaimV1] = []
        top_public_web_evidence_id = _top_public_web_evidence_id(analysis_input)
        for item in analysis_input.evidence.items:
            candidate = item.candidate
            scope = ClaimScopeV2(
                subject_refs=candidate.subject_refs,
                entity_refs=candidate.entity_refs,
                period_start=candidate.temporal_scope.period_start,
                period_end=candidate.temporal_scope.period_end,
                data_as_of=candidate.freshness.data_as_of,
            )
            content = candidate.content
            if isinstance(content, MetricObservationContent):
                claims.append(
                    _scalar_claim(
                        analysis_input,
                        item.evidence_id,
                        scope,
                        content.metric_id,
                        content.value,
                        content.unit,
                    )
                )
            elif isinstance(content, BusinessRecordContent):
                claims.extend(
                    _scalar_claim(
                        analysis_input,
                        item.evidence_id,
                        scope,
                        column,
                        content.values[column],
                        None,
                    )
                    for column in content.columns
                    if column in content.values and content.values[column] is not None
                )
            elif isinstance(
                content,
                (DocumentSupportContent, AttachmentChunkSupportContentV1),
            ):
                if not self._include_document_excerpts:
                    continue
                fingerprint = canonical_sha256(
                    {
                        "analysis_input_hash": analysis_input.analysis_input_hash,
                        "evidence_id": item.evidence_id,
                        "text": content.text,
                    }
                )
                claims.append(
                    CandidateClaimV1(
                        claim_id=f"analysis-claim-{fingerprint[:24]}",
                        statement_kind="fact",
                        text=content.text,
                        scope=scope,
                        evidence_ids=(item.evidence_id,),
                        verification_mode="exact_excerpt",
                    )
                )
            elif isinstance(content, PublicWebSupportContentV1):
                if item.evidence_id != top_public_web_evidence_id:
                    continue
                excerpt = _public_web_excerpt(content)
                if excerpt is None:
                    continue
                fingerprint = canonical_sha256(
                    {
                        "analysis_input_hash": analysis_input.analysis_input_hash,
                        "evidence_id": item.evidence_id,
                        "text": excerpt,
                    }
                )
                claims.append(
                    CandidateClaimV1(
                        claim_id=f"analysis-claim-{fingerprint[:24]}",
                        statement_kind="fact",
                        text=excerpt,
                        scope=scope,
                        evidence_ids=(item.evidence_id,),
                        verification_mode="exact_excerpt",
                    )
                )

        required_claims = len(claims)
        if required_claims > analysis_input.budget.max_claims:
            return self._terminal(
                analysis_input,
                outcome="budget_exceeded",
                reason_codes=("ANALYSIS_CLAIM_BUDGET_EXCEEDED",),
                required_claims=required_claims,
            )
        if not claims:
            return self._terminal(
                analysis_input,
                outcome="unsupported",
                reason_codes=("ANALYSIS_TYPED_EVIDENCE_UNSUPPORTED",),
            )
        public_web_limitations = tuple(
            code
            for item in analysis_input.evidence.items
            if (
                isinstance(item.candidate.content, PublicWebSupportContentV1)
                and item.evidence_id == top_public_web_evidence_id
            )
            for code in (
                *item.candidate.limitation_codes,
                *item.admission_limitation_codes,
            )
        )
        limitations = tuple(dict.fromkeys((*analysis_input.limitations, *public_web_limitations)))
        return self._result(
            analysis_input,
            outcome=("ready_with_limitations" if limitations else "ready"),
            claims=tuple(claims),
            required_claims=required_claims,
            produced_claims=required_claims,
            limitations=limitations,
            reason_codes=(
                "ANALYSIS_STRUCTURAL_FACTS_READY_WITH_LIMITATIONS"
                if limitations
                else "ANALYSIS_STRUCTURAL_FACTS_READY",
            ),
        )

    def _terminal(
        self,
        analysis_input: AnalysisInputV1,
        *,
        outcome: str,
        reason_codes: tuple[str, ...],
        required_claims: int = 0,
        required_cells: int = 0,
    ) -> AnalysisCandidateSetV1:
        return self._result(
            analysis_input,
            outcome=outcome,
            required_claims=required_claims,
            required_cells=required_cells,
            reason_codes=reason_codes,
        )

    def _result(
        self,
        analysis_input: AnalysisInputV1,
        *,
        outcome: str,
        claims: tuple[CandidateClaimV1, ...] = (),
        comparison_matrices: tuple[CandidateComparisonMatrixV1, ...] = (),
        required_claims: int = 0,
        produced_claims: int = 0,
        required_cells: int = 0,
        produced_cells: int = 0,
        limitations: tuple[str, ...] = (),
        reason_codes: tuple[str, ...],
    ) -> AnalysisCandidateSetV1:
        fingerprint = canonical_sha256(
            {
                "analysis_input_hash": analysis_input.analysis_input_hash,
                "strategy_id": self.strategy_id,
                "strategy_version": self.strategy_version,
                "outcome": outcome,
                "claims": [item.model_dump(mode="json") for item in claims],
                "matrices": [item.model_dump(mode="json") for item in comparison_matrices],
                "limitations": limitations,
                "reason_codes": reason_codes,
            }
        )
        return AnalysisCandidateSetV1(
            candidate_set_id=f"analysis-candidates-{fingerprint[:24]}",
            analysis_input_ref=_analysis_input_ref(analysis_input),
            analysis_input_hash=analysis_input.analysis_input_hash,
            strategy_ref=AnalysisStrategyRefV1(
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                strategy_kind="deterministic_structural",
                implementation_revision="v1",
            ),
            outcome=outcome,
            claims=claims,
            comparison_matrices=comparison_matrices,
            budget_usage=AnalysisBudgetUsageV1(
                required_claims=required_claims,
                produced_claims=produced_claims,
                required_comparison_cells=required_cells,
                produced_comparison_cells=produced_cells,
                elapsed_ms=0,
            ),
            limitations=limitations,
            reason_codes=reason_codes,
        )


def _public_web_excerpt(content: PublicWebSupportContentV1) -> str | None:
    if content.fetch_status == "fetched" and content.fetched_text is not None:
        return content.fetched_text[:180]
    if content.fetch_status == "snippet_only":
        return content.snippet[:180] if content.snippet is not None else None
    return None


def _top_public_web_evidence_id(analysis_input: AnalysisInputV1) -> str | None:
    ranked = (
        item
        for item in analysis_input.evidence.items
        if isinstance(item.candidate.content, PublicWebSupportContentV1)
        and item.candidate.content.fetch_status != "failed"
    )
    top = min(
        ranked,
        key=lambda item: (item.candidate.content.rank, item.evidence_id),
        default=None,
    )
    return None if top is None else top.evidence_id


def _strategy_ref_v2() -> AnalysisStrategyRefV1:
    return structural_analysis_strategy_ref_v2()


def _elapsed_ms(started_ns: int, completed_ns: int) -> int:
    return max(0, (completed_ns - started_ns) // 1_000_000)


def _terminal_v2(
    analysis_input: AnalysisInputV2,
    *,
    elapsed_ms: int,
    outcome: str,
    reason_code: str,
    required_claims: int = 0,
    required_tokens: int = 0,
) -> AnalysisCandidateSetV2:
    fingerprint = canonical_sha256(
        {
            "analysis_input_ref": analysis_input.to_ref().model_dump(mode="json"),
            "outcome": outcome,
            "reason_code": reason_code,
            "required_claims": required_claims,
            "required_tokens": required_tokens,
        }
    )
    return AnalysisCandidateSetV2(
        candidate_set_id=f"analysis-candidates-{fingerprint[:24]}",
        analysis_input_ref=analysis_input.to_ref(),
        analysis_input_hash=analysis_input.content_hash,
        strategy_ref=_strategy_ref_v2(),
        outcome=outcome,
        budget_usage=AnalysisBudgetUsageV2(
            required_claims=required_claims,
            produced_claims=0,
            required_output_tokens=required_tokens,
            produced_output_tokens=0,
            # The measured duration already decided the terminal outcome and
            # must not make replay artifact identity nondeterministic.
            elapsed_ms=0,
        ),
        reason_codes=(reason_code,),
    )


def _candidate_dimension_values(
    content,
    requested_dimensions: set[str],
) -> tuple[tuple[str, ScalarValue, str | None], ...]:
    if isinstance(content, MetricObservationContent):
        if content.metric_id in requested_dimensions and content.value is not None:
            return ((content.metric_id, content.value, content.unit),)
        return ()
    if isinstance(content, BusinessRecordContent):
        return tuple(
            (dimension_id, content.values[dimension_id], None)
            for dimension_id in requested_dimensions
            if dimension_id in content.values and content.values[dimension_id] is not None
        )
    return ()


def _shared_available_dimensions(
    analysis_input: AnalysisInputV1,
) -> tuple[str, ...]:
    requested_subjects = set(analysis_input.directive.subject_refs)
    dimensions_by_subject: dict[str, set[str]] = {
        subject_ref: set() for subject_ref in analysis_input.directive.subject_refs
    }
    for item in analysis_input.evidence.items:
        candidate = item.candidate
        bound_subjects = tuple(
            subject_ref
            for subject_ref in candidate.subject_refs
            if subject_ref in requested_subjects
        )
        if len(bound_subjects) != 1:
            continue
        content = candidate.content
        available: set[str] = set()
        if isinstance(content, MetricObservationContent) and content.value is not None:
            available.add(content.metric_id)
        elif isinstance(content, BusinessRecordContent):
            available.update(
                column
                for column in content.columns
                if column in content.values and content.values[column] is not None
            )
        dimensions_by_subject[bound_subjects[0]].update(available)
    shared = set.intersection(*dimensions_by_subject.values())
    return tuple(sorted(shared))


def _scalar_claim(
    analysis_input: AnalysisInputV1,
    evidence_id: str,
    scope: ClaimScopeV2,
    metric_id: str,
    value: ScalarValue,
    unit: str | None,
) -> CandidateClaimV1:
    fingerprint = canonical_sha256(
        {
            "analysis_input_hash": analysis_input.analysis_input_hash,
            "evidence_id": evidence_id,
            "metric_id": metric_id,
            "value": value,
            "unit": unit,
        }
    )
    rendered_unit = f" {unit}" if unit else ""
    return CandidateClaimV1(
        claim_id=f"analysis-claim-{fingerprint[:24]}",
        statement_kind="fact",
        text=f"{metric_id} = {value}{rendered_unit}",
        scope=scope,
        evidence_ids=(evidence_id,),
        verification_mode="exact_scalar",
        metric_id=metric_id,
        asserted_value=value,
        unit=unit,
    )


def _analysis_input_ref(analysis_input: AnalysisInputV1) -> ArtifactRef:
    return ArtifactRef(
        artifact_id=analysis_input.analysis_input_id,
        revision=1,
        artifact_hash=analysis_input.analysis_input_hash,
    )
