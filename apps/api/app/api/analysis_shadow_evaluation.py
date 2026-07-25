"""Admin-only AN-06 deterministic evaluation and human review API."""

from __future__ import annotations

from time import monotonic

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.auth import require_admin
from app.application.analysis_shadow_evaluation_service import (
    AnalysisShadowEvaluationNotFound,
    AnalysisShadowEvaluationService,
    AnalysisShadowReviewConflict,
)
from app.application.container import Container, get_container
from app.core.flags import require_flag
from app.domain.agent_run.analysis import AnalysisKind
from app.domain.identity.models import IdentityPrincipal
from app.domain.observability.analysis_shadow_evaluation import (
    AnalysisEvaluationLayer,
    AnalysisShadowEvaluationPage,
    AnalysisShadowEvaluationSummary,
    AnalysisShadowEvaluationView,
    AnalysisShadowReview,
    AnalysisShadowReviewInput,
    HumanReviewJudgement,
    HumanReviewStatus,
)
from app.domain.observability.analysis_shadow import AnalysisShadowVerdict
from app.domain.observability.models import AuditRecord
from app.domain.observability.sink import ObservabilitySink

router = APIRouter(
    prefix="/api/admin/analysis-shadow-evaluations",
    tags=["analysis-shadow-evaluation"],
    dependencies=[
        Depends(require_flag("analysis_shadow_review_v1")),
        Depends(require_admin),
    ],
)


def get_analysis_shadow_evaluation_service(
    container: Container = Depends(get_container),
) -> AnalysisShadowEvaluationService:
    service = getattr(container, "analysis_shadow_evaluation_service", None)
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Analysis Shadow evaluation service unavailable",
        )
    return service


def get_analysis_shadow_review_audit_sink(
    container: Container = Depends(get_container),
) -> ObservabilitySink:
    return container.observability_sink


@router.get("/summary", response_model=AnalysisShadowEvaluationSummary)
def summary(
    service: AnalysisShadowEvaluationService = Depends(
        get_analysis_shadow_evaluation_service
    ),
) -> AnalysisShadowEvaluationSummary:
    return service.summary()


@router.get("", response_model=AnalysisShadowEvaluationPage)
def list_evaluations(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    review_status: HumanReviewStatus | None = None,
    judgement: HumanReviewJudgement | None = None,
    fault_layer: AnalysisEvaluationLayer | None = None,
    analysis_kind: AnalysisKind | None = None,
    capability_id: str | None = Query(default=None, min_length=1, max_length=128),
    shadow_verdict: AnalysisShadowVerdict | None = None,
    service: AnalysisShadowEvaluationService = Depends(
        get_analysis_shadow_evaluation_service
    ),
) -> AnalysisShadowEvaluationPage:
    return service.list_page(
        page=page,
        page_size=page_size,
        review_status=review_status,
        judgement=judgement,
        fault_layer=fault_layer,
        analysis_kind=analysis_kind,
        capability_id=capability_id,
        shadow_verdict=shadow_verdict,
    )


@router.get("/{comparison_id}", response_model=AnalysisShadowEvaluationView)
def detail(
    comparison_id: str,
    service: AnalysisShadowEvaluationService = Depends(
        get_analysis_shadow_evaluation_service
    ),
) -> AnalysisShadowEvaluationView:
    try:
        return service.detail(comparison_id)
    except AnalysisShadowEvaluationNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Analysis Shadow evaluation not found",
        ) from exc


@router.put("/{comparison_id}/review", response_model=AnalysisShadowReview)
def save_review(
    comparison_id: str,
    payload: AnalysisShadowReviewInput,
    principal: IdentityPrincipal = Depends(require_admin),
    service: AnalysisShadowEvaluationService = Depends(
        get_analysis_shadow_evaluation_service
    ),
    audit_sink: ObservabilitySink = Depends(get_analysis_shadow_review_audit_sink),
) -> AnalysisShadowReview:
    started = monotonic()
    try:
        view = service.detail(comparison_id)
    except AnalysisShadowEvaluationNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Analysis Shadow evaluation not found",
        ) from exc
    try:
        audit_sink.record_audit(
            AuditRecord(
                request_id=view.evaluation.request_id,
                workspace_trace_id=view.evaluation.request_id,
                db_slot="application_control",
                query_id="analysis_shadow_review_v1",
                query_type="admin_analysis_shadow_review",
                slot_keys=["judgement", "fault_layers", "expected_revision"],
                row_count=0,
                outcome="ok",
                reason="analysis_shadow_review_attempt",
                latency_ms=max(0, int((monotonic() - started) * 1000)),
            )
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Analysis Shadow review audit unavailable",
        ) from exc
    try:
        return service.save_review(
            comparison_id,
            payload,
            reviewer_actor_id=principal.user_id,
        )
    except AnalysisShadowReviewConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Analysis Shadow review revision conflict",
        ) from exc
