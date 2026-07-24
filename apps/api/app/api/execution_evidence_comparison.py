"""Admin-only, store-backed EE-11 comparison read API."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.auth import require_admin
from app.application.container import Container, get_container
from app.application.execution_evidence_comparison_service import (
    ComparisonGraphNotFound,
    ComparisonNotFound,
    ComparisonRestrictedViewUnavailable,
    ExecutionEvidenceComparisonService,
)
from app.core.flags import require_flag
from app.domain.identity.models import IdentityPrincipal
from app.domain.observability.execution_evidence_comparison import (
    ComparisonVerdict,
    ExecutionEvidenceComparisonPage,
    ExecutionEvidenceComparisonRecord,
    ExecutionEvidenceComparisonSummary,
)
from app.domain.observability.execution_evidence_trace import OrchestrationGraphView
from app.domain.observability.replay import (
    ReplayAccessDenied,
    ReplayAccessPurpose,
    ReplayAuditUnavailable,
    ReplayExpired,
    ReplayIntegrityError,
    ReplayKeyUnavailable,
    ReplayNotFound,
)
from app.schemas.execution_evidence_comparison import (
    ComparisonCoverageResponse,
    ComparisonCoverageStage,
    ComparisonPurgeResponse,
    ComparisonRestrictedViewResponse,
)
from app.domain.observability.models import QueryLogRecord

router = APIRouter(
    prefix="/api/admin/execution-evidence-comparisons",
    tags=["execution-evidence-comparison"],
    dependencies=[
        Depends(require_flag("execution_evidence_comparison")),
        Depends(require_admin),
    ],
)


def get_execution_evidence_comparison_service(
    container: Container = Depends(get_container),
) -> ExecutionEvidenceComparisonService:
    service = getattr(container, "execution_evidence_comparison_service", None)
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="execution evidence comparison store unavailable",
        )
    return service


@router.get("/summary", response_model=ExecutionEvidenceComparisonSummary)
def comparison_summary(
    service: ExecutionEvidenceComparisonService = Depends(
        get_execution_evidence_comparison_service
    ),
) -> ExecutionEvidenceComparisonSummary:
    return service.summary()


def get_comparison_query_records(
    container: Container = Depends(get_container),
) -> list[QueryLogRecord]:
    reader = getattr(container.observability_sink, "read_queries", None)
    if reader is None:
        return []
    return list(reader(limit=2000))


@router.get("/coverage", response_model=ComparisonCoverageResponse)
def comparison_coverage(
    records: list[QueryLogRecord] = Depends(get_comparison_query_records),
    service: ExecutionEvidenceComparisonService = Depends(
        get_execution_evidence_comparison_service
    ),
) -> ComparisonCoverageResponse:
    """Explain why only a subset of requests enters the comparison store."""

    request_ids = {record.request_id for record in records}
    compared_request_ids = _comparison_request_ids(service, limit=2000)
    dispositions = {"proceed": 0, "clarify": 0, "reject": 0}
    for record in records:
        dispositions[record.disposition] = dispositions.get(record.disposition, 0) + 1
    stages = (
        ComparisonCoverageStage(code="received", count=len(records)),
        ComparisonCoverageStage(
            code="routed",
            count=sum(record.terminal_stage != "routing" for record in records),
        ),
        ComparisonCoverageStage(
            code="authorized",
            count=sum(
                record.authorization_outcome in {"full", "partial"}
                for record in records
            ),
        ),
        ComparisonCoverageStage(
            code="executed",
            count=sum(record.execution_invoked for record in records),
        ),
        ComparisonCoverageStage(
            code="retrieved",
            count=sum(record.retrieval_invoked for record in records),
        ),
        ComparisonCoverageStage(
            code="compared",
            count=len(request_ids & compared_request_ids),
        ),
    )
    return ComparisonCoverageResponse(
        query_log_window=len(records),
        comparison_records_total=service.summary().total,
        stages=stages,
        terminal_dispositions=dispositions,
    )


@router.get("", response_model=ExecutionEvidenceComparisonPage)
def list_comparisons(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    verdict: ComparisonVerdict | None = None,
    capability_id: str | None = Query(default=None, min_length=1, max_length=128),
    service: ExecutionEvidenceComparisonService = Depends(
        get_execution_evidence_comparison_service
    ),
) -> ExecutionEvidenceComparisonPage:
    return service.list_page(
        page=page,
        page_size=page_size,
        verdict=verdict,
        capability_id=capability_id,
    )


@router.get("/{comparison_id}", response_model=ExecutionEvidenceComparisonRecord)
def comparison_detail(
    comparison_id: str,
    service: ExecutionEvidenceComparisonService = Depends(
        get_execution_evidence_comparison_service
    ),
) -> ExecutionEvidenceComparisonRecord:
    try:
        return service.detail(comparison_id)
    except ComparisonNotFound as exc:
        raise HTTPException(status_code=404, detail="comparison not found") from exc


@router.get("/{comparison_id}/graph", response_model=OrchestrationGraphView)
def comparison_graph(
    comparison_id: str,
    service: ExecutionEvidenceComparisonService = Depends(
        get_execution_evidence_comparison_service
    ),
) -> OrchestrationGraphView:
    try:
        return service.graph(comparison_id)
    except ComparisonNotFound as exc:
        raise HTTPException(status_code=404, detail="comparison not found") from exc
    except ComparisonGraphNotFound as exc:
        raise HTTPException(status_code=404, detail="comparison graph not found") from exc


@router.get(
    "/{comparison_id}/restricted-view",
    response_model=ComparisonRestrictedViewResponse,
)
def comparison_restricted_view(
    comparison_id: str,
    purpose: ReplayAccessPurpose,
    principal: IdentityPrincipal = Depends(require_admin),
    service: ExecutionEvidenceComparisonService = Depends(
        get_execution_evidence_comparison_service
    ),
) -> ComparisonRestrictedViewResponse:
    try:
        control = service.restricted_control(
            comparison_id,
            actor_id=principal.user_id,
            purpose=purpose,
        )
    except ComparisonNotFound as exc:
        raise HTTPException(status_code=404, detail="comparison not found") from exc
    except (ComparisonRestrictedViewUnavailable, ReplayNotFound) as exc:
        raise HTTPException(
            status_code=404,
            detail="restricted comparison view not found",
        ) from exc
    except ReplayExpired as exc:
        raise HTTPException(status_code=410, detail="restricted replay expired") from exc
    except ReplayAccessDenied as exc:
        raise HTTPException(status_code=403, detail="restricted replay denied") from exc
    except (ReplayIntegrityError, ReplayKeyUnavailable, ReplayAuditUnavailable) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="restricted replay unavailable",
        ) from exc
    return ComparisonRestrictedViewResponse(
        comparison_id=comparison_id,
        control=control,
    )


@router.post("/maintenance/purge-expired", response_model=ComparisonPurgeResponse)
def purge_expired_comparisons(
    limit: int = Query(default=1000, ge=1, le=10_000),
    service: ExecutionEvidenceComparisonService = Depends(
        get_execution_evidence_comparison_service
    ),
) -> ComparisonPurgeResponse:
    return ComparisonPurgeResponse(deleted=service.purge_expired(limit=limit))


def _comparison_request_ids(
    service: ExecutionEvidenceComparisonService,
    *,
    limit: int,
) -> set[str]:
    request_ids: set[str] = set()
    page = 1
    while len(request_ids) < limit:
        result = service.list_page(page=page, page_size=min(200, limit), verdict=None)
        request_ids.update(item.request_ref.request_id for item in result.items)
        if page >= result.pages or not result.items:
            break
        page += 1
    return request_ids
