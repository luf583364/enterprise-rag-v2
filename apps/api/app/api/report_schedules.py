"""Capability-gated schedule management endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.auth import require_session_capability
from app.application.bootstrap.container import Container, get_container
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.access.report_artifact_scope_authorizer import ReportArtifactScopeDenied
from app.application.reporting.report_schedule_management import (
    ReportScheduleAccessDenied,
    ReportScheduleConflict,
    ReportScheduleManagementService,
)
from app.schemas.report_schedules import (
    ReportRunHistoryResponse,
    ReportScheduleBackfillRequest,
    ReportScheduleBackfillResponse,
    ReportScheduleDraftRequest,
    ReportScheduleEditRequest,
    ReportScheduleListResponse,
    ReportSchedulePreviewRequest,
    ReportSchedulePreviewResponse,
    ReportScheduleProjection,
    ReportScheduleRecipientsRequest,
    ReportScheduleRevisionRequest,
    ReportScheduleTemplateUpgradeRequest,
)

router = APIRouter(prefix="/api/report-schedules", tags=["report-schedules"])
require_report_schedule_manage = require_session_capability("report.schedule.manage")


def get_report_schedule_service(
    container: Container = Depends(get_container),
) -> ReportScheduleManagementService:
    service = getattr(container, "report_schedule_management_service", None)
    if service is None:
        raise HTTPException(status_code=503, detail="report schedule service unavailable")
    return service


@router.get("", response_model=ReportScheduleListResponse)
def list_report_schedules(
    status: str | None = Query(default=None),
    actor: AuthorizationContext = Depends(require_report_schedule_manage),
    service: ReportScheduleManagementService = Depends(get_report_schedule_service),
) -> ReportScheduleListResponse:
    return _call(service.list_schedules, actor=actor, status=status)


@router.post("", response_model=ReportScheduleProjection)
def create_report_schedule(
    request: ReportScheduleDraftRequest,
    actor: AuthorizationContext = Depends(require_report_schedule_manage),
    service: ReportScheduleManagementService = Depends(get_report_schedule_service),
) -> ReportScheduleProjection:
    return _call(service.create_draft, request, actor=actor)


@router.get("/{schedule_id}", response_model=ReportScheduleProjection)
def get_report_schedule(
    schedule_id: str,
    actor: AuthorizationContext = Depends(require_report_schedule_manage),
    service: ReportScheduleManagementService = Depends(get_report_schedule_service),
) -> ReportScheduleProjection:
    return _call(service.get_schedule, schedule_id, actor=actor)


@router.post("/{schedule_id}/preview", response_model=ReportSchedulePreviewResponse)
def preview_report_schedule(
    schedule_id: str,
    request: ReportSchedulePreviewRequest,
    actor: AuthorizationContext = Depends(require_report_schedule_manage),
    service: ReportScheduleManagementService = Depends(get_report_schedule_service),
) -> ReportSchedulePreviewResponse:
    return _call(service.preview, schedule_id, request, actor=actor)


@router.post("/{schedule_id}/activate", response_model=ReportScheduleProjection)
def activate_report_schedule(
    schedule_id: str,
    request: ReportSchedulePreviewRequest,
    actor: AuthorizationContext = Depends(require_report_schedule_manage),
    service: ReportScheduleManagementService = Depends(get_report_schedule_service),
) -> ReportScheduleProjection:
    return _call(service.activate, schedule_id, request, actor=actor)


@router.post("/{schedule_id}/pause", response_model=ReportScheduleProjection)
def pause_report_schedule(
    schedule_id: str,
    request: ReportScheduleRevisionRequest,
    actor: AuthorizationContext = Depends(require_report_schedule_manage),
    service: ReportScheduleManagementService = Depends(get_report_schedule_service),
) -> ReportScheduleProjection:
    return _call(service.pause, schedule_id, request.expected_revision, actor=actor)


@router.post("/{schedule_id}/resume", response_model=ReportScheduleProjection)
def resume_report_schedule(
    schedule_id: str,
    request: ReportScheduleRevisionRequest,
    actor: AuthorizationContext = Depends(require_report_schedule_manage),
    service: ReportScheduleManagementService = Depends(get_report_schedule_service),
) -> ReportScheduleProjection:
    return _call(service.resume, schedule_id, request.expected_revision, actor=actor)


@router.post("/{schedule_id}/edit", response_model=ReportScheduleProjection)
def edit_report_schedule(
    schedule_id: str,
    request: ReportScheduleEditRequest,
    actor: AuthorizationContext = Depends(require_report_schedule_manage),
    service: ReportScheduleManagementService = Depends(get_report_schedule_service),
) -> ReportScheduleProjection:
    return _call(service.edit, schedule_id, request, actor=actor)


@router.post("/{schedule_id}/template-upgrade", response_model=ReportScheduleProjection)
def upgrade_report_schedule_template(
    schedule_id: str,
    request: ReportScheduleTemplateUpgradeRequest,
    actor: AuthorizationContext = Depends(require_report_schedule_manage),
    service: ReportScheduleManagementService = Depends(get_report_schedule_service),
) -> ReportScheduleProjection:
    return _call(service.upgrade_template, schedule_id, request, actor=actor)


@router.post("/{schedule_id}/recipients", response_model=ReportScheduleProjection)
def revise_report_schedule_recipients(
    schedule_id: str,
    request: ReportScheduleRecipientsRequest,
    actor: AuthorizationContext = Depends(require_report_schedule_manage),
    service: ReportScheduleManagementService = Depends(get_report_schedule_service),
) -> ReportScheduleProjection:
    return _call(service.revise_recipients, schedule_id, request, actor=actor)


@router.get("/{schedule_id}/runs", response_model=ReportRunHistoryResponse)
def list_report_schedule_runs(
    schedule_id: str,
    actor: AuthorizationContext = Depends(require_report_schedule_manage),
    service: ReportScheduleManagementService = Depends(get_report_schedule_service),
) -> ReportRunHistoryResponse:
    return _call(service.list_runs, schedule_id, actor=actor)


@router.post("/{schedule_id}/retry-latest-backfill", response_model=ReportScheduleBackfillResponse)
def retry_latest_report_schedule_period(
    schedule_id: str,
    request: ReportScheduleBackfillRequest,
    actor: AuthorizationContext = Depends(require_report_schedule_manage),
    service: ReportScheduleManagementService = Depends(get_report_schedule_service),
) -> ReportScheduleBackfillResponse:
    result = _call(service.retry_latest_backfill, schedule_id, request, actor=actor)
    return ReportScheduleBackfillResponse(
        status=result.status,
        reason_code=result.reason_code,
        run=result.run,
    )


@router.post("/{schedule_id}/archive", response_model=ReportScheduleProjection)
def archive_report_schedule(
    schedule_id: str,
    request: ReportScheduleRevisionRequest,
    actor: AuthorizationContext = Depends(require_report_schedule_manage),
    service: ReportScheduleManagementService = Depends(get_report_schedule_service),
) -> ReportScheduleProjection:
    return _call(service.archive, schedule_id, request.expected_revision, actor=actor)


def _call(method, *args, **kwargs):
    try:
        return method(*args, **kwargs)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="report schedule not found") from exc
    except (ReportScheduleAccessDenied, ReportArtifactScopeDenied) as exc:
        raise HTTPException(status_code=403, detail="report schedule access denied") from exc
    except ReportScheduleConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


__all__ = [
    "get_report_schedule_service",
    "require_report_schedule_manage",
    "router",
]
