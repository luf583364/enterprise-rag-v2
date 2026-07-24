"""Admin-only read API for the passive Analysis Shadow."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.auth import require_admin
from app.application.analysis_shadow_comparison_service import (
    AnalysisShadowComparisonNotFound,
    AnalysisShadowComparisonService,
)
from app.application.container import Container, get_container
from app.core.flags import require_flag
from app.domain.agent_run.analysis import AnalysisKind
from app.domain.observability.analysis_shadow import (
    AnalysisShadowComparisonPage,
    AnalysisShadowComparisonRecord,
    AnalysisShadowComparisonSummary,
    AnalysisShadowVerdict,
)
from app.schemas.analysis_shadow_comparison import AnalysisShadowPurgeResponse

router = APIRouter(
    prefix="/api/admin/analysis-shadow-comparisons",
    tags=["analysis-shadow-comparison"],
    dependencies=[
        Depends(require_flag("analysis_shadow_v1")),
        Depends(require_admin),
    ],
)


def get_analysis_shadow_service(
    container: Container = Depends(get_container),
) -> AnalysisShadowComparisonService:
    service = getattr(container, "analysis_shadow_comparison_service", None)
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Analysis Shadow comparison store unavailable",
        )
    return service


@router.get("/summary", response_model=AnalysisShadowComparisonSummary)
def summary(
    service: AnalysisShadowComparisonService = Depends(get_analysis_shadow_service),
) -> AnalysisShadowComparisonSummary:
    return service.summary()


@router.get("", response_model=AnalysisShadowComparisonPage)
def list_comparisons(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    verdict: AnalysisShadowVerdict | None = None,
    analysis_kind: AnalysisKind | None = None,
    capability_id: str | None = Query(default=None, min_length=1, max_length=128),
    service: AnalysisShadowComparisonService = Depends(get_analysis_shadow_service),
) -> AnalysisShadowComparisonPage:
    return service.list_page(
        page=page,
        page_size=page_size,
        verdict=verdict,
        analysis_kind=analysis_kind,
        capability_id=capability_id,
    )


@router.get("/{comparison_id}", response_model=AnalysisShadowComparisonRecord)
def detail(
    comparison_id: str,
    service: AnalysisShadowComparisonService = Depends(get_analysis_shadow_service),
) -> AnalysisShadowComparisonRecord:
    try:
        return service.detail(comparison_id)
    except AnalysisShadowComparisonNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Analysis Shadow comparison not found",
        ) from exc


@router.post("/maintenance/purge-expired", response_model=AnalysisShadowPurgeResponse)
def purge_expired(
    limit: int = Query(default=1000, ge=1, le=10_000),
    service: AnalysisShadowComparisonService = Depends(get_analysis_shadow_service),
) -> AnalysisShadowPurgeResponse:
    return AnalysisShadowPurgeResponse(deleted=service.purge_expired(limit=limit))

