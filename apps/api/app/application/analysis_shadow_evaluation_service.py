"""Pure AN-06 evaluation plus admin review orchestration."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime

from app.domain.observability.analysis_shadow import (
    AnalysisShadowComparisonRecord,
    AnalysisShadowComparisonStore,
)
from app.domain.observability.analysis_shadow_evaluation import (
    AnalysisEvaluationLayer,
    AnalysisLayerAssessment,
    AnalysisLayerCount,
    AnalysisShadowEvaluation,
    AnalysisShadowEvaluationMetrics,
    AnalysisShadowEvaluationPage,
    AnalysisShadowEvaluationSummary,
    AnalysisShadowEvaluationView,
    AnalysisShadowReview,
    AnalysisShadowReviewInput,
    AnalysisShadowReviewStore,
    AnalysisShadowReviewVersionConflict,
    HumanReviewJudgement,
    HumanReviewStatus,
    coverage_fraction,
    matrix_cell_counts,
)
from app.domain.observability.models import sanitize_answer_preview
from app.domain.query_routing.hashing import canonical_sha256


class AnalysisShadowEvaluationNotFound(LookupError):
    pass


AnalysisShadowReviewConflict = AnalysisShadowReviewVersionConflict


class AnalysisShadowEvaluationEngine:
    """Evaluate only safe persisted projections; never access sources or models."""

    def evaluate(self, record: AnalysisShadowComparisonRecord) -> AnalysisShadowEvaluation:
        requested_subjects = set(record.directive.subject_refs)
        evidence_subjects = set(record.evidence.subject_refs)
        explicit_dimensions = set(record.directive.dimension_ids)
        evidence_dimensions = set(record.evidence.dimension_ids)
        subject_coverage = coverage_fraction(
            len(requested_subjects & evidence_subjects),
            len(requested_subjects),
        )
        dimension_coverage = coverage_fraction(
            len(explicit_dimensions & evidence_dimensions),
            len(explicit_dimensions),
        )
        supported, missing, conflicted = matrix_cell_counts(record)
        shared_dimension_count = _shared_dimension_count(record)
        claims_without_evidence = _claims_without_evidence(record)

        assessments = (
            _routing_assessment(
                record,
                subject_status=subject_coverage.status,
                dimension_status=dimension_coverage.status,
                shared_dimension_count=shared_dimension_count,
            ),
            _evidence_assessment(record),
            _analysis_assessment(
                record,
                missing_cell_count=missing,
                conflicted_cell_count=conflicted,
                claims_without_evidence=claims_without_evidence,
            ),
            AnalysisLayerAssessment(
                layer="delivery",
                status="not_evaluated",
                reason_codes=("ANALYSIS_DELIVERY_REQUIRES_HUMAN_REVIEW",),
            ),
        )
        failed = tuple(item.layer for item in assessments if item.status == "fail")
        if failed:
            outcome = "blocked"
        elif any(item.status == "limited" for item in assessments):
            outcome = "limited"
        else:
            outcome = "ready_for_review"
        reasons = tuple(dict.fromkeys(code for item in assessments for code in item.reason_codes))
        record_hash = record.record_hash
        fingerprint = canonical_sha256(
            {
                "comparison_id": record.comparison_id,
                "comparison_record_hash": record_hash,
                "assessments": [
                    item.model_dump(mode="json") for item in assessments
                ],
            }
        )
        return AnalysisShadowEvaluation(
            evaluation_id=f"analysis-evaluation-{fingerprint[:24]}",
            comparison_id=record.comparison_id,
            request_id=record.request_ref.request_id,
            analysis_kind=record.analysis_kind,
            capability_id=record.legacy.capability_id,
            shadow_verdict=record.verdict,
            created_at=record.created_at,
            automatic_outcome=outcome,
            automatic_fault_layers=failed,
            assessments=assessments,
            metrics=AnalysisShadowEvaluationMetrics(
                requested_subject_coverage=subject_coverage,
                explicit_dimension_coverage=dimension_coverage,
                shared_dimension_count=shared_dimension_count,
                evidence_item_count=record.evidence.evidence_item_count,
                covered_requirement_count=record.evidence.covered_requirement_count,
                limited_requirement_count=record.evidence.limited_requirement_count,
                missing_requirement_count=record.evidence.missing_requirement_count,
                conflict_count=record.evidence.conflict_count,
                verified_claim_count=record.shadow.verified_claim_count,
                rejected_claim_count=record.shadow.rejected_claim_count,
                verified_claims_without_evidence_count=claims_without_evidence,
                comparison_matrix_count=record.shadow.comparison_matrix_count,
                supported_cell_count=supported,
                missing_cell_count=missing,
                conflicted_cell_count=conflicted,
                limitation_count=record.shadow.limitation_count,
                total_analysis_duration_ms=sum(
                    item.duration_ms for item in record.stages
                ),
            ),
            reason_codes=reasons,
            comparison_record_hash=record_hash,
        )


class AnalysisShadowEvaluationService:
    def __init__(
        self,
        comparison_store: AnalysisShadowComparisonStore,
        review_store: AnalysisShadowReviewStore,
        *,
        engine: AnalysisShadowEvaluationEngine | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._comparisons = comparison_store
        self._reviews = review_store
        self._engine = engine or AnalysisShadowEvaluationEngine()
        self._clock = clock or (lambda: datetime.now(UTC))

    def detail(self, comparison_id: str) -> AnalysisShadowEvaluationView:
        record = self._comparisons.get(comparison_id)
        if record is None:
            raise AnalysisShadowEvaluationNotFound(comparison_id)
        return self._view(record)

    def list_page(
        self,
        *,
        page: int,
        page_size: int,
        review_status: HumanReviewStatus | None = None,
        judgement: HumanReviewJudgement | None = None,
        fault_layer: AnalysisEvaluationLayer | None = None,
        analysis_kind: str | None = None,
        capability_id: str | None = None,
        shadow_verdict: str | None = None,
    ) -> AnalysisShadowEvaluationPage:
        if page < 1 or not 1 <= page_size <= 200:
            raise ValueError("Analysis evaluation pagination is out of bounds")
        views = [
            self._view(record)
            for record in self._comparisons.list_records()
            if analysis_kind is None or record.analysis_kind == analysis_kind
            if capability_id is None or record.legacy.capability_id == capability_id
            if shadow_verdict is None or record.verdict == shadow_verdict
        ]
        views = [
            view
            for view in views
            if _matches_filters(
                view,
                review_status=review_status,
                judgement=judgement,
                fault_layer=fault_layer,
            )
        ]
        offset = (page - 1) * page_size
        return AnalysisShadowEvaluationPage(
            items=tuple(views[offset : offset + page_size]),
            page=page,
            page_size=page_size,
            total=len(views),
            pages=math.ceil(len(views) / page_size) if views else 0,
        )

    def summary(self) -> AnalysisShadowEvaluationSummary:
        records = self._comparisons.list_records()
        views = [self._view(record) for record in records]
        judgements = Counter(
            view.review.judgement for view in views if view.review is not None
        )
        automatic_layers = Counter(
            layer
            for view in views
            for layer in view.evaluation.automatic_fault_layers
        )
        human_layers = Counter(
            layer
            for view in views
            if view.review is not None
            for layer in view.review.fault_layers
        )
        layer_order: tuple[AnalysisEvaluationLayer, ...] = (
            "routing",
            "execution",
            "evidence",
            "analysis",
            "delivery",
            "ingestion",
        )
        return AnalysisShadowEvaluationSummary(
            total=len(views),
            pending_review=sum(item.review is None for item in views),
            reviewed=sum(item.review is not None for item in views),
            better=judgements["better"],
            equivalent=judgements["equivalent"],
            worse=judgements["worse"],
            not_judged=judgements["not_judged"],
            automatic_ready=sum(
                item.evaluation.automatic_outcome == "ready_for_review"
                for item in views
            ),
            automatic_limited=sum(
                item.evaluation.automatic_outcome == "limited" for item in views
            ),
            automatic_blocked=sum(
                item.evaluation.automatic_outcome == "blocked" for item in views
            ),
            layer_counts=tuple(
                AnalysisLayerCount(
                    layer=layer,
                    automatic_count=automatic_layers[layer],
                    human_count=human_layers[layer],
                )
                for layer in layer_order
            ),
            updated_at=max(
                (
                    view.review.updated_at
                    if view.review is not None
                    else record.created_at
                    for view, record in zip(views, records, strict=True)
                ),
                default=None,
            ),
        )

    def save_review(
        self,
        comparison_id: str,
        source: AnalysisShadowReviewInput,
        *,
        reviewer_actor_id: str,
    ) -> AnalysisShadowReview:
        comparison = self._comparisons.get(comparison_id)
        if comparison is None:
            raise AnalysisShadowEvaluationNotFound(comparison_id)
        current = self._reviews.get(comparison_id)
        if current is None and source.expected_revision is not None:
            raise AnalysisShadowReviewConflict(
                "new Analysis review cannot declare an existing revision"
            )
        if current is not None and source.expected_revision != current.revision:
            raise AnalysisShadowReviewConflict("Analysis review revision conflict")
        now = self._aware_now()
        review = AnalysisShadowReview(
            review_id=(
                current.review_id
                if current is not None
                else f"analysis-review-{canonical_sha256(comparison_id)[:24]}"
            ),
            comparison_id=comparison_id,
            revision=1 if current is None else current.revision + 1,
            judgement=source.judgement,
            fault_layers=source.fault_layers,
            note=sanitize_answer_preview(source.note, max_chars=1000),
            reviewer_actor_id=reviewer_actor_id,
            created_at=now if current is None else current.created_at,
            updated_at=now,
            expires_at=comparison.expires_at,
        )
        return self._reviews.save(
            review,
            expected_revision=source.expected_revision,
        )

    def _view(
        self,
        record: AnalysisShadowComparisonRecord,
    ) -> AnalysisShadowEvaluationView:
        review = self._reviews.get(record.comparison_id)
        return AnalysisShadowEvaluationView(
            evaluation=self._engine.evaluate(record),
            review_status="reviewed" if review is not None else "pending",
            review=review,
        )

    def _aware_now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Analysis review clock must be timezone-aware")
        return value.astimezone(UTC)


def _routing_assessment(
    record: AnalysisShadowComparisonRecord,
    *,
    subject_status: str,
    dimension_status: str,
    shared_dimension_count: int,
) -> AnalysisLayerAssessment:
    reasons: list[str] = []
    status = "pass"
    if record.directive.source == "unavailable":
        return AnalysisLayerAssessment(
            layer="routing",
            status="fail",
            reason_codes=("ANALYSIS_ROUTING_DIRECTIVE_UNAVAILABLE",),
        )
    if record.directive.source == "legacy_fallback":
        status = "limited"
        reasons.append("ANALYSIS_ROUTING_LEGACY_FALLBACK")
    if subject_status in {"missing", "partial"}:
        status = "fail"
        reasons.append("ANALYSIS_ROUTING_SUBJECT_COVERAGE_INCOMPLETE")
    if dimension_status in {"missing", "partial"}:
        status = "fail"
        reasons.append("ANALYSIS_ROUTING_EXPLICIT_DIMENSION_COVERAGE_INCOMPLETE")
    if (
        "shared_available" in record.directive.dimension_selectors
        and shared_dimension_count == 0
    ):
        status = "fail"
        reasons.append("ANALYSIS_ROUTING_SHARED_DIMENSIONS_UNAVAILABLE")
    if not reasons:
        reasons.append("ANALYSIS_ROUTING_INTENT_COVERED")
    return AnalysisLayerAssessment(
        layer="routing",
        status=status,
        reason_codes=tuple(reasons),
    )


def _evidence_assessment(
    record: AnalysisShadowComparisonRecord,
) -> AnalysisLayerAssessment:
    reasons: list[str] = []
    status = "pass"
    if record.evidence.sufficiency_outcome in {"refused", "delta_required"}:
        status = "fail"
        reasons.append("ANALYSIS_EVIDENCE_NOT_READY")
    if record.evidence.missing_requirement_count:
        status = "fail"
        reasons.append("ANALYSIS_EVIDENCE_REQUIREMENTS_MISSING")
    if record.evidence.conflict_count:
        status = "limited" if status == "pass" else status
        reasons.append("ANALYSIS_EVIDENCE_CONFLICTS_PRESENT")
    if record.evidence.limited_requirement_count:
        status = "limited" if status == "pass" else status
        reasons.append("ANALYSIS_EVIDENCE_LIMITATIONS_PRESENT")
    if not reasons:
        reasons.append("ANALYSIS_EVIDENCE_READY")
    return AnalysisLayerAssessment(
        layer="evidence",
        status=status,
        reason_codes=tuple(reasons),
    )


def _analysis_assessment(
    record: AnalysisShadowComparisonRecord,
    *,
    missing_cell_count: int,
    conflicted_cell_count: int,
    claims_without_evidence: int,
) -> AnalysisLayerAssessment:
    reasons: list[str] = []
    status = "pass"
    if record.shadow.outcome not in {"verified", "verified_with_limitations"}:
        status = "fail"
        reasons.append("ANALYSIS_VERIFIED_SNAPSHOT_UNAVAILABLE")
    if record.analysis_kind == "comparison" and record.shadow.comparison_matrix_count == 0:
        status = "fail"
        reasons.append("ANALYSIS_COMPARISON_MATRIX_MISSING")
    if claims_without_evidence:
        status = "fail"
        reasons.append("ANALYSIS_CLAIM_EVIDENCE_BINDING_MISSING")
    if record.shadow.rejected_claim_count:
        status = "limited" if status == "pass" else status
        reasons.append("ANALYSIS_REJECTED_CLAIMS_PRESENT")
    if missing_cell_count or conflicted_cell_count:
        status = "limited" if status == "pass" else status
        reasons.append("ANALYSIS_COMPARISON_MATRIX_INCOMPLETE")
    if record.shadow.limitation_count:
        status = "limited" if status == "pass" else status
        reasons.append("ANALYSIS_LIMITATIONS_PRESENT")
    if not reasons:
        reasons.append("ANALYSIS_VERIFICATION_COMPLETE")
    return AnalysisLayerAssessment(
        layer="analysis",
        status=status,
        reason_codes=tuple(reasons),
    )


def _shared_dimension_count(record: AnalysisShadowComparisonRecord) -> int:
    snapshot = record.shadow.snapshot
    if snapshot is None:
        return 0
    return len(
        {
            dimension
            for matrix in snapshot.comparison_matrices
            for dimension in matrix.dimension_ids
        }
    )


def _claims_without_evidence(record: AnalysisShadowComparisonRecord) -> int:
    snapshot = record.shadow.snapshot
    if snapshot is None:
        return 0
    known = {item.evidence_id for item in snapshot.evidence_refs}
    return sum(
        not claim.evidence_refs
        or any(item.evidence_id not in known for item in claim.evidence_refs)
        for claim in snapshot.verified_claims
    )


def _matches_filters(
    view: AnalysisShadowEvaluationView,
    *,
    review_status: HumanReviewStatus | None,
    judgement: HumanReviewJudgement | None,
    fault_layer: AnalysisEvaluationLayer | None,
) -> bool:
    if review_status is not None and view.review_status != review_status:
        return False
    if judgement is not None and (
        view.review is None or view.review.judgement != judgement
    ):
        return False
    if fault_layer is None:
        return True
    return (
        fault_layer in view.evaluation.automatic_fault_layers
        or (view.review is not None and fault_layer in view.review.fault_layers)
    )
