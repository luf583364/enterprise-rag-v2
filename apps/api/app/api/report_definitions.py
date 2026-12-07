"""Capability-gated report-definition lifecycle endpoints."""

from fastapi import APIRouter, Depends, HTTPException

from app.api.auth import require_session_capability
from app.application.bootstrap.container import Container, get_container
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.reporting.report_definition_management import (
    ReportDefinitionAccessDenied,
    ReportDefinitionConflict,
    ReportDefinitionManagementService,
)
from app.domain.reporting.definition_v1 import StandardReportDefinitionV1
from app.schemas.report_definitions import (
    ReportDefinitionDraftRequest,
    ReportDefinitionListResponse,
    ReportDefinitionRevisionRequest,
    PublishedReportDefinitionListResponse,
)

router = APIRouter(prefix="/api/report-definitions", tags=["report-definitions"])
require_report_template_manage = require_session_capability("report.template.manage")
require_report_schedule_manage = require_session_capability("report.schedule.manage")


def get_report_definition_service(
    container: Container = Depends(get_container),
) -> ReportDefinitionManagementService:
    service = getattr(container, "report_definition_management_service", None)
    if service is None:
        raise HTTPException(status_code=503, detail="report definition service unavailable")
    return service


@router.get("", response_model=ReportDefinitionListResponse)
def list_report_definitions(
    actor: AuthorizationContext = Depends(require_report_template_manage),
    service: ReportDefinitionManagementService = Depends(get_report_definition_service),
) -> ReportDefinitionListResponse:
    return _call(service.list_definitions, actor=actor)


@router.get("/published", response_model=PublishedReportDefinitionListResponse)
def list_published_report_definitions(
    actor: AuthorizationContext = Depends(require_report_schedule_manage),
    service: ReportDefinitionManagementService = Depends(get_report_definition_service),
) -> PublishedReportDefinitionListResponse:
    return _call(service.list_published_for_scheduling, actor=actor)


@router.post("", response_model=StandardReportDefinitionV1)
def create_report_definition(
    request: ReportDefinitionDraftRequest,
    actor: AuthorizationContext = Depends(require_report_template_manage),
    service: ReportDefinitionManagementService = Depends(get_report_definition_service),
) -> StandardReportDefinitionV1:
    return _call(service.create_draft, request, actor=actor)


@router.post("/{definition_id}/publish", response_model=StandardReportDefinitionV1)
def publish_report_definition(
    definition_id: str,
    request: ReportDefinitionRevisionRequest,
    actor: AuthorizationContext = Depends(require_report_template_manage),
    service: ReportDefinitionManagementService = Depends(get_report_definition_service),
) -> StandardReportDefinitionV1:
    return _call(
        service.publish,
        definition_id,
        request.expected_revision,
        actor=actor,
    )


@router.post("/{definition_id}/retire", response_model=StandardReportDefinitionV1)
def retire_report_definition(
    definition_id: str,
    request: ReportDefinitionRevisionRequest,
    actor: AuthorizationContext = Depends(require_report_template_manage),
    service: ReportDefinitionManagementService = Depends(get_report_definition_service),
) -> StandardReportDefinitionV1:
    return _call(
        service.retire,
        definition_id,
        request.expected_revision,
        actor=actor,
    )


def _call(method, *args, **kwargs):
    try:
        return method(*args, **kwargs)
    except ReportDefinitionAccessDenied as exc:
        raise HTTPException(status_code=403, detail="report definition access denied") from exc
    except ReportDefinitionConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


__all__ = ["get_report_definition_service", "router"]
